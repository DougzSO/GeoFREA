"""Value verification of the historical 2015soc `dis` products against their global ISIMIP sources (OQ-125, DEC-111, L-270).

The 45 local products (3 hydrological models x 5 GCMs x 3 countries, `dis`, historical 2015soc, 1850-2014) were cut locally from 15 global
files. This script downloads each global file once into `GEOFREA_DATA_DIR/_verification/2015soc_dis/` (never into `raw/`), checks it
against the catalogue sha512, compares it with its three local products and deletes it after a clean comparison. A cut only selects cells,
so the decoded values must be EQUAL (NaN positions included). It never writes to `raw/` and never touches the local products. On the first
divergence it stops, keeps the global file for inspection and reports. `qtot` is not verified (it does not enter the main computation of M1).

Compared per product: time axis (raw numbers, units, calendar), coordinates (exact, contiguous in the global grid), dimension order, dtype,
units attribute, fill-value attributes, NaN mask and every value (all 1,980 months).

Usage (repository root, `.venv`):
    python scripts/data/verify_2015soc_values.py --config config/climate_acquisition_2015soc.yaml --plan   (default; no network, no write)
    python scripts/data/verify_2015soc_values.py --config config/climate_acquisition_2015soc.yaml --run
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

CHUNK = 120  # months compared at once (bounded memory)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def _epoch(units: str | None) -> tuple[str, str] | None:
    """('days', ISO epoch) of a CF time unit, so that '1601-1-1 00:00:00' and '1601-01-01' are the same epoch while another epoch or unit is not."""
    if not units or " since " not in units:
        return None if not units else (units, "")
    unit, since = units.split(" since ", 1)
    import pandas as pd

    return unit.strip(), pd.Timestamp(since.strip()).isoformat()


def compare(global_path: Path, local_path: Path, variable: str = "dis") -> dict:
    """Compare one local cut with its global source. `ok` only when every check passes; `problems` lists what differs."""
    import xarray as xr

    problems: list[str] = []
    out: dict = {
        "n_time": None,
        "n_cells": None,
        "n_values": 0,
        "n_mismatch": 0,
        "max_abs_diff": 0.0,
    }
    with (
        xr.open_dataset(global_path, decode_times=False) as g,
        xr.open_dataset(local_path, decode_times=False) as loc,
    ):
        gv, lv = g[variable], loc[variable]
        if gv.dims != lv.dims:
            problems.append(f"dims {gv.dims} != {lv.dims}")
        if gv.dtype != lv.dtype:
            problems.append(f"dtype {gv.dtype} != {lv.dtype}")
        for attr in ("units",):
            if gv.attrs.get(attr) != lv.attrs.get(attr):
                problems.append(f"attr {attr}: {gv.attrs.get(attr)!r} != {lv.attrs.get(attr)!r}")
        for key in ("_FillValue", "missing_value"):
            a, b = gv.encoding.get(key, gv.attrs.get(key)), lv.encoding.get(key, lv.attrs.get(key))
            if not (
                a == b or (a is not None and b is not None and np.isclose(a, b, rtol=0, atol=0))
            ):
                problems.append(f"{key}: {a!r} != {b!r}")
        gt, lt = g["time"], loc["time"]
        out["n_time"] = int(lt.size)
        if gt.size != lt.size or not np.array_equal(gt.values, lt.values):
            problems.append("time axis (raw numbers) differs")
        if _epoch(gt.attrs.get("units")) != _epoch(lt.attrs.get("units")):
            problems.append(f"time units: {gt.attrs.get('units')!r} != {lt.attrs.get('units')!r}")
        if gt.attrs.get("calendar") != lt.attrs.get("calendar"):
            problems.append(
                f"time calendar: {gt.attrs.get('calendar')!r} != {lt.attrs.get('calendar')!r}"
            )
        gl, ll = g["lat"].values, loc["lat"].values
        gn, ln = g["lon"].values, loc["lon"].values
        ilat = np.flatnonzero(np.isin(gl, ll))
        ilon = np.flatnonzero(np.isin(gn, ln))
        if (
            len(ilat) != len(ll)
            or len(ilon) != len(ln)
            or not np.array_equal(gl[ilat], ll)
            or not np.array_equal(gn[ilon], ln)
        ):
            problems.append("local coordinates are not an exact, ordered subset of the global grid")
        out["n_cells"] = int(len(ll) * len(ln))
        if not problems:
            for start in range(0, int(lt.size), CHUNK):
                sl = slice(start, min(start + CHUNK, int(lt.size)))
                a = (
                    g[variable].isel(time=sl, lat=ilat, lon=ilon).values
                )  # decoded: fill values become NaN
                b = loc[variable].isel(time=sl).values
                same = (a == b) | (np.isnan(a) & np.isnan(b))
                out["n_values"] += int(a.size)
                out["n_mismatch"] += int((~same).sum())
                both = np.isfinite(a) & np.isfinite(b)
                if both.any():
                    out["max_abs_diff"] = max(
                        out["max_abs_diff"],
                        float(np.abs(a[both].astype("f8") - b[both].astype("f8")).max()),
                    )
            if out["n_mismatch"]:
                problems.append(f"{out['n_mismatch']} of {out['n_values']} values differ")
    out["problems"] = problems
    out["ok"] = not problems
    return out


def groups_of(plan: dict, variable: str = "dis") -> dict[str, dict]:
    """Global source -> {bytes, checksum, algo, locals}. Local products of the plan only, `dis` only."""
    g: dict[str, dict] = {}
    for it in plan["items"]:
        if it["variable"] != variable or it["scenario"] != "historical":
            continue
        e = g.setdefault(
            it["global_path"],
            {
                "bytes": it["global_bytes"],
                "checksum": it["global_checksum"],
                "algo": it["global_checksum_type"],
                "locals": [],
            },
        )
        e["locals"].append(it)
    return g


def main(argv: list[str] | None = None) -> int:
    from geofrea.climate_acquisition.config import load_config
    from geofrea.climate_acquisition.global_source import (
        InstanceLock,
        InstanceLockError,
        _fetch_global,
    )
    from geofrea.climate_acquisition.manifest import Manifest
    from geofrea.climate_acquisition.progress import ProgressMonitor
    from geofrea.core.resumable_download import download_resumable

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--data-dir")
    ap.add_argument("--limit-sources", type=int)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    data = Path(args.data_dir or os.environ["GEOFREA_DATA_DIR"])
    root = data / "raw" / "isimip3b"
    plan = json.loads((root / cfg["plan_file"]).read_text(encoding="utf-8"))
    manifest = Manifest(root / cfg["manifest_file"], root)
    groups = groups_of(plan)
    todo = list(groups.items())[: args.limit_sources]
    work = data / "_verification" / "2015soc_dis"
    total = sum(v["bytes"] for _, v in todo)
    biggest = max((v["bytes"] for _, v in todo), default=0)
    free = shutil.disk_usage(data).free
    missing = [
        i["rel_path"] for _, v in todo for i in v["locals"] if not (root / i["rel_path"]).is_file()
    ]
    unreg = [
        i["rel_path"] for _, v in todo for i in v["locals"] if i["rel_path"] not in manifest.entries
    ]
    lock = data / "logs" / "climate_acquisition" / "acquire_global.lock"
    info = {
        "sources": len(todo),
        "local_products": sum(len(v["locals"]) for _, v in todo),
        "total_download_gb": round(total / 1e9, 3),
        "peak_disk_gb": round(biggest / 1e9, 3),
        "free_gb": round(free / 1e9, 1),
        "fits": free - biggest > 50e9,
        "local_missing": len(missing),
        "local_not_in_manifest": len(unreg),
        "lock_present": lock.exists(),
        "work_dir": str(work),
        "sources_list": [
            {"file": p.rsplit("/", 1)[-1], "bytes": v["bytes"], "locals": len(v["locals"])}
            for p, v in todo
        ],
    }
    print(json.dumps(info, indent=1))
    if not args.run:
        print("--plan: nothing downloaded, nothing written")
        return 0
    if missing or unreg or not info["fits"] or info["lock_present"]:
        print(
            "stop: pre-checks failed (missing local product, unregistered product, space, or a lock)",
            file=sys.stderr,
        )
        return 2

    run_dir = (
        data / "logs" / "climate_acquisition" / f"value_verification_{datetime.now():%Y%m%dT%H%M%S}"
    )
    work.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    try:
        with InstanceLock(lock):
            monitor = ProgressMonitor(
                run_dir, "value_verification", sum(len(v["locals"]) for _, v in todo), total
            )
            monitor.state = "RUNNING"
            for path, v in todo:
                name = path.rsplit("/", 1)[-1]
                target = work / name
                first = v["locals"][0]
                _fetch_global(
                    cfg,
                    first,
                    target,
                    v["algo"],
                    v["checksum"],
                    download_resumable,
                    monitor,
                    time.sleep,
                    3,
                )
                gsha = _sha256(target)
                clean = True
                for it in v["locals"]:
                    lp = root / it["rel_path"]
                    res = compare(target, lp)
                    row = {
                        "ghm": it["ghm"],
                        "gcm": it["gcm"],
                        "country": it["country"],
                        "variable": it["variable"],
                        "global_file": name,
                        "global_sha512_catalogue": v["checksum"],
                        "global_sha256": gsha,
                        "local_sha256": _sha256(lp),
                        "local_sha256_manifest": manifest.entries[it["rel_path"]]["sha256"],
                        "n_time": res["n_time"],
                        "n_cells": res["n_cells"],
                        "n_values": res["n_values"],
                        "n_mismatch": res["n_mismatch"],
                        "max_abs_diff": res["max_abs_diff"],
                        "result": "EQUAL"
                        if res["ok"]
                        else "DIVERGENT: " + "; ".join(res["problems"]),
                    }
                    rows.append(row)
                    monitor.event("COMPARED", file=it["rel_path"], result=row["result"])
                    monitor.done += 1
                    clean &= res["ok"]
                    if row["local_sha256"] != row["local_sha256_manifest"]:
                        clean = False
                        row["result"] += " | local sha256 differs from the manifest"
                if not clean:
                    monitor.event("ERROR", file=name, error="divergence; stopped, global file kept")
                    break
                target.unlink(missing_ok=True)
            monitor.state = "FAILED" if any(r["result"] != "EQUAL" for r in rows) else "FINISHED"
            monitor.close()
    except InstanceLockError as exc:
        print(f"stop: {exc}", file=sys.stderr)
        return 3
    finally:
        if rows:
            run_dir.mkdir(parents=True, exist_ok=True)
            with open(run_dir / "report.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
    bad = [r for r in rows if r["result"] != "EQUAL"]
    print(
        json.dumps(
            {"compared": len(rows), "divergent": len(bad), "report": str(run_dir / "report.csv")},
            indent=1,
        )
    )
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
