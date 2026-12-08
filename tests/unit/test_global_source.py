"""Tests of the acquisition through global ISIMIP sources (`climate_acquisition.global_source`) against a simulated transfer: no network, tiny files."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from geofrea.climate_acquisition.config import Requirement
from geofrea.climate_acquisition.download import crop_netcdf
from geofrea.climate_acquisition.global_source import (
    InstanceLock,
    InstanceLockError,
    _fetch_global,
    acquire,
    sources_of,
    summarize,
)
from geofrea.climate_acquisition.manifest import Manifest
from geofrea.climate_acquisition.progress import ProgressMonitor
from geofrea.core.resumable_download import DownloadError as TransferError

LAYOUT = {"water": "water/{country}/{ghm}/{gcm}/{scenario}/{variable}"}
CFG = {
    "files_base": "https://files.example.org",
    "download": {"retries": 1, "poll_interval_s": 1, "job_timeout_s": 1},
    "layout": LAYOUT,
}
BOXES = {"AAA": (2.0, 4.0, 1.0, 3.0), "BBB": (6.0, 8.0, 5.0, 7.0), "CCC": (0.0, 1.0, 8.0, 9.5)}
GPATH = "ISIMIP3b/OutputData/water_global/H08/gcm1/historical/h08_gcm1_w5e5_historical_2015soc_default_dis_global_monthly_1850_2014.nc"


def _global_nc(path: Path, scale: float = 1.0) -> None:
    lat, lon = np.arange(0.25, 10.0, 0.5), np.arange(0.25, 10.0, 0.5)
    rng = np.random.default_rng(1)
    vals = (rng.random((3, lat.size, lon.size)) * scale).astype("float32")
    xr.Dataset(
        {"dis": (("time", "lat", "lon"), vals)}, coords={"time": [0, 1, 2], "lat": lat, "lon": lon}
    ).to_netcdf(path)


def _plan(
    src: Path, countries=("AAA", "BBB", "CCC"), path=GPATH, sha_override: str | None = None
) -> dict:
    sha = sha_override or hashlib.sha512(src.read_bytes()).hexdigest()
    items = []
    for c in countries:
        req = Requirement(
            "water",
            "dis",
            "gcm1",
            "h08",
            "historical",
            c,
            BOXES[c],
            path,
            src.stat().st_size,
            sha,
            "sha512",
            "monthly",
            1850,
            2014,
            "2015soc",
        )
        items.append({**req.as_dict(), "rel_path": req.rel_path(LAYOUT), "status": "download"})
    return {"items": items}


class FakeNet:
    """Replaces `download_resumable`: copies the source, can fail the first calls, can leave a partial file, counts the calls."""

    def __init__(self, src: Path, fail_first: int = 0, partial_on_fail: bool = False):
        self.src, self.fail_first, self.partial, self.calls = src, fail_first, partial_on_fail, 0

    def __call__(self, url, target, *, verify=None, **_kw):
        self.calls += 1
        part = Path(target).with_suffix(".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        if self.calls <= self.fail_first:
            if self.partial:
                part.write_bytes(self.src.read_bytes()[:50])
            raise TransferError("Connection aborted")
        part.write_bytes(self.src.read_bytes())
        if verify is not None:
            try:
                verify(part)
            except Exception as exc:
                part.unlink(missing_ok=True)
                raise TransferError(f"refused ({exc})") from exc
        os.replace(part, target)
        return {"bytes": Path(target).stat().st_size}


@pytest.fixture
def world(tmp_path):
    src = tmp_path / "remote" / GPATH.rsplit("/", 1)[-1]
    src.parent.mkdir()
    _global_nc(src)
    root = tmp_path / "raw" / "isimip3b"
    root.mkdir(parents=True)
    staging = root / "_staging"
    staging.mkdir()
    manifest = Manifest(root / "m.json", root)
    mon = ProgressMonitor(
        tmp_path / "run", "global_crop", 0, 0, beat_s=3600, console=lambda *_: None
    )
    yield {
        "src": src,
        "root": root,
        "staging": staging,
        "manifest": manifest,
        "mon": mon,
        "tmp": tmp_path,
    }
    mon.close()


def _run(w, plan, net, validator=lambda r, s: [], **kw):
    return acquire(
        CFG,
        plan,
        w["root"],
        w["manifest"],
        w["staging"],
        w["mon"],
        validator=validator,
        download=net,
        sleep=lambda s: None,
        **kw,
    )


def test_the_three_countries_share_one_global_source_and_one_transfer(world):
    plan = _plan(world["src"])
    assert len(sources_of(plan)) == 1 and len(next(iter(sources_of(plan).values()))) == 3
    net = FakeNet(world["src"])
    res = _run(world, plan, net)
    assert net.calls == 1 and len(res["done"]) == 3 and not res["failed"]
    assert all((world["root"] / r).is_file() for r in res["done"])
    assert not (
        world["staging"] / "global" / world["src"].name
    ).exists()  # removed after its cuts are registered


def test_a_cut_equals_the_local_crop_of_the_same_box_and_the_manifest_records_its_origin(world):
    plan = _plan(world["src"])
    res = _run(world, plan, FakeNet(world["src"]))
    rel = next(r for r in res["done"] if "/AAA/" in r)
    expect = world["tmp"] / "expect.nc"
    crop_netcdf(world["src"], expect, BOXES["AAA"])
    a, b = xr.open_dataset(world["root"] / rel), xr.open_dataset(expect)
    assert (
        np.array_equal(a["dis"].values, b["dis"].values)
        and np.array_equal(a["lat"], b["lat"])
        and np.array_equal(a["lon"], b["lon"])
    )
    entry = world["manifest"].entries[rel]
    assert (
        entry["origin"] == "isimip_server_global_crop"
        and entry["isimip_file"] == GPATH
        and entry["soc"] == "2015soc"
    )
    assert world["manifest"].verify() == {"missing": [], "size": [], "sha256": []}


def test_a_connection_failure_is_retried_and_the_run_completes(world):
    net = FakeNet(world["src"], fail_first=1)
    res = _run(world, _plan(world["src"]), net)
    assert net.calls == 2 and len(res["done"]) == 3
    assert "RETRY" in (world["tmp"] / "run" / "events.jsonl").read_text()
    assert (world["tmp"] / "run" / "errors.log").exists()


def test_a_partial_file_never_reaches_the_raw_tree_when_the_transfer_keeps_failing(world):
    net = FakeNet(world["src"], fail_first=99, partial_on_fail=True)
    res = _run(world, _plan(world["src"]), net, retries=2)
    assert len(res["failed"]) == 3 and not res["done"]
    assert (
        not list((world["root"] / "water").rglob("*.nc"))
        if (world["root"] / "water").exists()
        else True
    )
    assert (
        world["staging"]
        / "global"
        / "h08_gcm1_w5e5_historical_2015soc_default_dis_global_monthly_1850_2014.part"
    ).exists()  # kept for resume


def test_an_invalid_checksum_is_refused_and_nothing_is_registered(world):
    plan = _plan(world["src"], sha_override="0" * 128)
    res = _run(world, plan, FakeNet(world["src"]), retries=2)
    assert len(res["failed"]) == 3 and world["manifest"].entries == {}


def test_an_invalid_netcdf_cut_goes_to_quarantine_not_to_raw(world):
    res = _run(
        world,
        _plan(world["src"], countries=("AAA",)),
        FakeNet(world["src"]),
        validator=lambda r, s: ["dimensions are wrong"],
    )
    assert res["failed"] and not res["done"] and world["manifest"].entries == {}
    assert list((world["staging"] / "invalid").glob("*.invalid"))


def test_a_rerun_after_an_interruption_does_not_repeat_the_registered_outputs_or_the_transfer(
    world,
):
    plan = _plan(world["src"])
    calls = {"n": 0}

    def crash_on_second_crop(src, dst, bbox):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        crop_netcdf(src, dst, bbox)

    with pytest.raises(KeyboardInterrupt):
        _run(world, plan, FakeNet(world["src"]), crop=crash_on_second_crop)
    assert len(world["manifest"].entries) == 1
    kept = world["staging"] / "global" / world["src"].name
    assert kept.is_file()  # the complete global file stays for the resume
    net = FakeNet(world["src"])
    res = _run(world, plan, net)
    assert (
        net.calls == 0 and len(res["done"]) == 2 and len(res["skipped"]) == 1
    )  # no new transfer: the global file was complete and valid


def test_a_second_run_with_everything_registered_downloads_nothing(world):
    plan = _plan(world["src"])
    _run(world, plan, FakeNet(world["src"]))
    net = FakeNet(world["src"])
    res = _run(world, plan, net)
    assert net.calls == 0 and not res["done"] and len(res["skipped"]) == 3


def test_two_plan_entries_of_the_same_output_are_one_source_and_the_limit_counts_sources(world):
    plan = _plan(world["src"])
    other = tmp = world["tmp"] / "remote" / "other.nc"
    _global_nc(other, 2.0)
    plan["items"] += _plan(tmp, path=GPATH.replace("_dis_", "_qtot_"))["items"]
    assert len(sources_of(plan)) == 2
    res = _run(world, plan, FakeNet(world["src"]), limit_sources=1)
    assert len(res["done"]) == 3
    assert other.exists()


def test_the_plan_summary_projects_time_bytes_and_space(world):
    s = summarize(
        _plan(world["src"]),
        world["manifest"],
        LAYOUT,
        free_bytes=10**12,
        margin_gb=1,
        assumed_mbps=1.0,
    )
    assert (
        s["sources_distinct"] == 1
        and s["outputs_pending"] == 3
        and s["fits"]
        and s["per_country"] == {"AAA": 1, "BBB": 1, "CCC": 1}
    )
    assert not summarize(
        _plan(world["src"]), world["manifest"], LAYOUT, free_bytes=10, margin_gb=1, assumed_mbps=1.0
    )["fits"]


def test_a_second_instance_is_refused_and_a_dead_lock_is_taken_over(tmp_path):
    lock = tmp_path / "x.lock"
    with InstanceLock(lock), pytest.raises(InstanceLockError):
        InstanceLock(lock).__enter__()
    assert not lock.exists()
    lock.write_text("999999999")  # a PID that does not exist
    with InstanceLock(lock):
        assert lock.read_text() == str(os.getpid())


def test_the_monitor_writes_its_files_and_prints_nd_for_what_it_does_not_know(tmp_path):
    lines = []
    m = ProgressMonitor(tmp_path / "r", "global_crop", 1, None, beat_s=0.05, console=lines.append)
    m.event("FILE_STARTED", file="a.nc")
    m.event("ERROR", file="a.nc", error="boom")
    import time

    time.sleep(0.2)
    m.close()
    ev = [json.loads(x) for x in (tmp_path / "r" / "events.jsonl").read_text().splitlines()]
    assert [e["event"] for e in ev] == ["FILE_STARTED", "ERROR"] and "ts" in ev[0]
    assert (
        (tmp_path / "r" / "progress.json").exists()
        and (tmp_path / "r" / "summary.md").exists()
        and (tmp_path / "r" / "errors.log").exists()
    )
    assert lines and "N/D" in lines[0]


# ---- bytes of a transfer in flight: the `.part` file is read live, never counted twice, never kept after a failure ----------------------------------
TOTAL = 4096
CONTENT = bytes(range(256)) * (TOTAL // 256)


def _flight(tmp_path, content: bytes = CONTENT, total: int | None = None):
    """A monitor with no beat thread, the plan entry of one global source and the target path in a staging folder."""
    mon = ProgressMonitor(
        tmp_path / "run",
        "global_crop",
        1,
        total or len(content),
        beat_s=3600,
        console=lambda *_: None,
    )
    first = {
        "global_path": GPATH,
        "global_bytes": len(content),
        "global_checksum_type": "sha512",
        "global_checksum": hashlib.sha512(content).hexdigest(),
    }
    target = tmp_path / "staging" / "global" / GPATH.rsplit("/", 1)[-1]
    target.parent.mkdir(parents=True)
    return mon, first, target


def _fetch(mon, first, target, download):
    _fetch_global(
        CFG, first, target, "sha512", first["global_checksum"], download, mon, lambda s: None, 1
    )


def _promote(target: Path, part: Path) -> None:
    os.replace(part, target)


def _observe(mon):
    snap = mon.snapshot()
    return mon.total_bytes_done(), snap["bytes_done"], snap["percent"]


def test_a_part_file_in_flight_is_counted_by_its_exact_size_and_the_progress_is_not_zero(tmp_path):
    mon, first, target = _flight(tmp_path)
    seen = {}

    def download(url, tgt, *, verify=None):
        part = Path(tgt).with_suffix(".part")
        part.write_bytes(CONTENT[:1000])
        seen["obs"] = _observe(mon)
        part.write_bytes(CONTENT)
        verify(part)
        _promote(Path(tgt), part)

    _fetch(mon, first, target, download)
    done, snap_bytes, percent = seen["obs"]
    assert done == snap_bytes == 1000
    assert percent == pytest.approx(100 * 1000 / TOTAL) and percent > 0
    mon.close()


def test_the_counter_follows_the_growth_of_the_part_file_without_a_stale_size(tmp_path):
    mon, first, target = _flight(tmp_path)
    seen = []

    def download(url, tgt, *, verify=None):
        part = Path(tgt).with_suffix(".part")
        part.write_bytes(CONTENT[:1000])
        seen.append(mon.total_bytes_done())
        with open(part, "ab") as fh:
            fh.write(CONTENT[1000:1500])
        seen.append(mon.total_bytes_done())
        with open(part, "ab") as fh:
            fh.write(CONTENT[1500:])
        seen.append(mon.total_bytes_done())
        verify(part)
        _promote(Path(tgt), part)

    _fetch(mon, first, target, download)
    assert seen == [1000, 1500, TOTAL]  # each read grows by exactly the bytes appended
    mon.close()


def test_the_promotion_of_the_part_file_counts_the_file_once_and_not_twice(tmp_path):
    mon, first, target = _flight(tmp_path)
    seen = {}

    def download(url, tgt, *, verify=None):
        part = Path(tgt).with_suffix(".part")
        part.write_bytes(CONTENT)
        seen["before"] = mon.total_bytes_done()
        verify(part)
        _promote(Path(tgt), part)
        seen["after_promotion"] = (
            mon.total_bytes_done()
        )  # the final file exists, the .part does not, the monitor has not added it yet

    _fetch(mon, first, target, download)
    assert seen == {"before": TOTAL, "after_promotion": 0}  # never TOTAL (part) + TOTAL (final)
    assert mon.probe is None and mon.bytes == TOTAL and mon.total_bytes_done() == TOTAL
    assert target.stat().st_size == TOTAL and not target.with_suffix(".part").exists()
    assert mon.snapshot()["percent"] == pytest.approx(100.0)
    mon.close()


def test_a_complete_global_file_without_a_part_is_counted_once_and_not_downloaded_again(tmp_path):
    mon, first, target = _flight(tmp_path)
    target.write_bytes(CONTENT)

    def download(*_a, **_k):
        raise AssertionError("a complete and valid global file must not be downloaded again")

    _fetch(mon, first, target, download)
    assert mon.total_bytes_done() == TOTAL and mon.probe is None
    mon.close()


def test_without_part_and_without_final_file_the_counter_is_zero_and_keeps_nothing_from_an_earlier_read(
    tmp_path,
):
    mon, _first, target = _flight(tmp_path)
    part = target.with_suffix(".part")
    assert mon.total_bytes_done() == 0  # no transfer in flight: no probe, no error
    mon.probe = lambda: (
        part.stat().st_size if part.exists() else 0
    )  # the probe `_fetch_global` installs
    assert mon.total_bytes_done() == 0 and mon.snapshot()["percent"] == 0.0  # neither file exists
    part.write_bytes(CONTENT[:777])
    assert mon.total_bytes_done() == 777
    part.unlink()  # removed between two reads
    assert (
        mon.total_bytes_done() == 0 and mon.snapshot()["bytes_done"] == 0
    )  # no residue of the 777 read
    mon.close()


def test_an_empty_part_file_counts_zero_bytes(tmp_path):
    mon, first, target = _flight(tmp_path)
    seen = {}

    def download(url, tgt, *, verify=None):
        part = Path(tgt).with_suffix(".part")
        part.write_bytes(b"")
        seen["obs"] = _observe(mon)
        part.write_bytes(CONTENT)
        verify(part)
        _promote(Path(tgt), part)

    _fetch(mon, first, target, download)
    assert seen["obs"] == (0, 0, 0.0)
    mon.close()


def test_a_failed_transfer_leaves_the_part_on_disk_but_not_in_the_bytes_done(tmp_path):
    mon, first, target = _flight(tmp_path)
    part = target.with_suffix(".part")

    def download(url, tgt, *, verify=None):
        part.write_bytes(CONTENT[:2000])
        assert mon.total_bytes_done() == 2000
        raise TransferError("Connection aborted")

    with pytest.raises(TransferError):
        _fetch(mon, first, target, download)
    assert part.stat().st_size == 2000  # kept for the resume
    assert (
        mon.probe is None and mon.bytes == 0 and mon.total_bytes_done() == 0
    )  # not counted as done, probe released
    mon.close()


def test_only_the_part_of_the_source_in_flight_is_counted_not_a_similarly_named_one(tmp_path):
    mon, first, target = _flight(tmp_path)
    twin = target.with_name(target.name.replace("_dis_", "_qtot_")).with_suffix(
        ".part"
    )  # another source of the same run
    twin.write_bytes(b"x" * 777)
    seen = {}

    def download(url, tgt, *, verify=None):
        part = Path(tgt).with_suffix(".part")
        part.write_bytes(CONTENT[:1000])
        seen["obs"] = mon.total_bytes_done()
        part.write_bytes(CONTENT)
        verify(part)
        _promote(Path(tgt), part)

    _fetch(mon, first, target, download)
    assert (
        seen["obs"] == 1000 and twin.stat().st_size == 777
    )  # the twin is neither counted nor touched
    mon.close()


def test_the_resumed_part_file_counts_the_bytes_already_on_disk(tmp_path):
    mon, first, target = _flight(tmp_path)
    target.with_suffix(".part").write_bytes(CONTENT[:1500])  # left by an interrupted run
    seen = {}

    def download(url, tgt, *, verify=None):
        part = Path(tgt).with_suffix(".part")
        seen["start"] = mon.total_bytes_done()  # the transfer resumes from 1500
        with open(part, "ab") as fh:
            fh.write(CONTENT[1500:])
        verify(part)
        _promote(Path(tgt), part)

    _fetch(mon, first, target, download)
    assert seen["start"] == 1500 and mon.bytes == TOTAL
    mon.close()
