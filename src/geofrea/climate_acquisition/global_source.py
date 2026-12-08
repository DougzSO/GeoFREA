"""Acquisition through the GLOBAL ISIMIP source files: each distinct global file is downloaded once and cut locally for every country.

Why. The plan of a water acquisition lists one output per (model, GCM, variable, country), but the outputs of the three countries
share one global source. The server cut-out (`download.Downloader._fetch_cutout`) queues one job per output, and the ISIMIP queue
can hold a job for hours. Downloading the global source once (resumable, verified against the catalogue SHA-512) and cutting it
here with `download.crop_netcdf` gives, for the same bounding box, the same cells and the same values as the server `cutout_bbox`
(proved on h08 / gfdl-esm4 / ssp126 / dis for BRA, IND and PRT: identical dimensions, coordinates, values and attributes).

The files written, their validation and their manifest entries are those of `Downloader._register` (origin `isimip_server_global_crop`),
so the contract with the phases that read `raw/isimip3b/` does not change. The plan is the one `climate_acquisition plan` writes; no
second list of sources exists. One process, one global download at a time (no worker pool).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Self

import psutil

from ..core.resumable_download import DownloadError as TransferError
from ..core.resumable_download import download_resumable
from .config import Requirement
from .download import Downloader, DownloadError, crop_netcdf
from .manifest import Manifest
from .plan import DOWNLOAD
from .progress import ProgressMonitor


class InstanceLockError(RuntimeError):
    pass


class InstanceLock:
    """One acquisition at a time: a lock file holding the PID; a lock of a dead process is taken over."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    pid = int(self.path.read_text(encoding="utf-8").strip())
                except ValueError:
                    pid = -1
                if pid > 0 and psutil.pid_exists(pid):
                    raise InstanceLockError(
                        f"another acquisition (PID {pid}) holds {self.path}"
                    ) from None
                self.path.unlink(missing_ok=True)
                continue
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return self
        raise InstanceLockError(f"could not take {self.path}")

    def __exit__(self, *exc) -> None:
        self.path.unlink(missing_ok=True)


def sources_of(plan: dict, countries: list[str] | None = None) -> dict[str, list[dict]]:
    """The planned `download` items grouped by the canonical path of their global source (order of the plan)."""
    out: dict[str, list[dict]] = {}
    for it in plan["items"]:
        if it["status"] == DOWNLOAD and (not countries or it["country"] in countries):
            out.setdefault(it["global_path"], []).append(it)
    return out


def summarize(
    plan: dict,
    manifest: Manifest,
    layout: dict,
    free_bytes: int,
    margin_gb: float,
    assumed_mbps: float,
    countries: list[str] | None = None,
) -> dict:
    """What a run would do, from the plan and the manifest only (no network, no write)."""
    groups = sources_of(plan, countries)
    pending = {
        p: [i for i in its if not manifest.is_intact(i["rel_path"])] for p, its in groups.items()
    }
    todo = {p: its for p, its in pending.items() if its}
    gbytes = sum(groups[p][0]["global_bytes"] for p in todo)
    return {
        "sources_distinct": len(groups),
        "outputs_planned": sum(len(v) for v in groups.values()),
        "sources_to_fetch": len(todo),
        "outputs_pending": sum(len(v) for v in todo.values()),
        "bytes_to_transfer": gbytes,
        "projected_hours_at_assumed_mbps": round(gbytes / (assumed_mbps * 1e6) / 3600, 2),
        "assumed_mbps": assumed_mbps,
        "free_bytes": free_bytes,
        "fits": gbytes + margin_gb * 1024**3 < free_bytes,
        "per_country": {
            c: sum(1 for v in todo.values() for i in v if i["country"] == c)
            for c in sorted({i["country"] for v in groups.values() for i in v})
        },
    }


def _sha(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def acquire(
    cfg: dict,
    plan: dict,
    root: Path,
    manifest: Manifest,
    staging: Path,
    monitor: ProgressMonitor,
    *,
    validator: Callable | None,
    limit_sources: int | None = None,
    countries: list[str] | None = None,
    keep_global: bool = False,
    download: Callable = download_resumable,
    crop: Callable = crop_netcdf,
    sleep: Callable = time.sleep,
    retries: int = 3,
) -> dict:
    """Bring every pending output of the plan to `root`, one global source at a time. Returns `{"done", "failed", "skipped"}` (relative paths)."""
    groups = sources_of(plan, countries)
    todo = [
        (p, [i for i in its if not manifest.is_intact(i["rel_path"])]) for p, its in groups.items()
    ]
    todo = [(p, its) for p, its in todo if its][:limit_sources]
    res: dict[str, list[str]] = {"done": [], "failed": [], "skipped": []}
    res["skipped"] = [
        i["rel_path"] for its in groups.values() for i in its if manifest.is_intact(i["rel_path"])
    ]
    dl = Downloader(cfg, None, root, manifest, staging / "jobs.json", staging, validator=validator)
    gdir = staging / "global"
    monitor.total_files = sum(len(its) for _, its in todo)
    monitor.total_bytes = sum(groups[p][0]["global_bytes"] for p, _ in todo)
    monitor.event(
        "INVENTORY_COMPLETED",
        sources=len(todo),
        outputs=monitor.total_files,
        bytes=monitor.total_bytes,
    )
    for path, its in todo:
        first = its[0]
        name = path.rsplit("/", 1)[-1]
        target = gdir / name
        algo, want = first["global_checksum_type"], first["global_checksum"]
        try:
            _fetch_global(cfg, first, target, algo, want, download, monitor, sleep, retries)
            for it in its:
                req = Requirement.from_dict({k: it[k] for k in Requirement.__dataclass_fields__})
                out = staging / (req.name + ".part")
                monitor.event("MASK_STARTED", file=it["rel_path"])
                crop(target, out, req.bbox)
                monitor.event("MASK_COMPLETED", file=it["rel_path"])
                try:
                    dl._register(
                        req,
                        it["rel_path"],
                        out,
                        f"{cfg['files_base']}/{path}",
                        "local crop of the global file",
                        path,
                        "global_crop",
                    )
                except DownloadError as exc:
                    res["failed"].append(it["rel_path"])
                    monitor.failed += 1
                    monitor.event("ERROR", file=it["rel_path"], error=str(exc))
                    continue
                res["done"].append(it["rel_path"])
                monitor.done += 1
                monitor.event("FILE_VALIDATED", file=it["rel_path"])
                monitor.event("PROMOTION_COMPLETED", file=it["rel_path"])
            if not keep_global and not any(
                r in res["failed"] for r in (i["rel_path"] for i in its)
            ):
                target.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001 - a failed source is reported and the next one goes on
            for it in its:
                if it["rel_path"] not in res["failed"]:
                    res["failed"].append(it["rel_path"])
                    monitor.failed += 1
            monitor.event("ERROR", file=path, error=str(exc))
    return res


def _fetch_global(
    cfg,
    first: dict,
    target: Path,
    algo: str,
    want: str,
    download: Callable,
    monitor: ProgressMonitor,
    sleep: Callable,
    retries: int,
) -> None:
    """Download one global source with resume, verify it against the catalogue checksum and keep it only if it matches."""
    name = target.name
    if (
        target.is_file()
        and target.stat().st_size == first["global_bytes"]
        and _sha(target, algo) == want
    ):
        monitor.add_bytes(first["global_bytes"])
        monitor.event("FILE_VALIDATED", file=name, note="global source already complete")
        return
    target.unlink(missing_ok=True)
    url = f"{cfg['files_base']}/{first['global_path']}"

    def verify(part: Path) -> None:
        if _sha(part, algo) != want:
            raise ValueError(f"{algo} differs from the catalogue")

    monitor.event("DOWNLOAD_STARTED", file=name, expected=first["global_bytes"])
    part = target.with_suffix(".part")
    monitor.probe = lambda: part.stat().st_size if part.exists() else 0
    try:
        for attempt in range(1, retries + 1):
            try:
                download(url, target, verify=verify)
                break
            except TransferError as exc:
                monitor.event("RETRY", file=name, attempt=attempt, error=str(exc))
                if attempt == retries:
                    raise
                sleep(min(300, 15 * 2 ** (attempt - 1)))
    finally:
        monitor.probe = None
    monitor.add_bytes(first["global_bytes"])
    monitor.event("DOWNLOAD_COMPLETED", file=name, bytes=first["global_bytes"])


def write_report(path: Path, res: dict, summary: dict) -> None:
    path.write_text(json.dumps({"summary": summary, "result": res}, indent=1), encoding="utf-8")


__all__ = ["InstanceLock", "InstanceLockError", "acquire", "sources_of", "summarize"]
