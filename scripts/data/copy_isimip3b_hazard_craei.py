"""Copy the ISIMIP3b hazard-channel crops (`tasmax`, `pr`) of selected GCMs from the CRAEI archive into the project registry.

Same mechanism and layout as the first copy (OQ-036 route b, METHODOLOGY A-11): source `CRAEI_RAW_CLIMATE_DIR/isimip3b/<gcm>/<scenario>/<var>/
<gcm>_<scenario>_<var>_<ISO>.nc` (read only), destination `GEOFREA_DATA_DIR/raw/isimip3b/<ISO>/<same name>`, entry in
`raw/isimip3b/isimip3b_registry.json`. Only the missing files are copied. Nothing is downloaded, simulated or modified in the source.

Per file: the source is opened and checked (variable, unit, calendar span of the scenario window, grid equal to the one of the files already registered for the
country), copied under a `.part` name, hashed on both sides (SHA-256), renamed, and registered. A file that fails a check is left out and reported; nothing is
registered for it. Writes a CSV log (default: next to the registry log of the evidence folder) when `--log` is given.

Usage (PowerShell, from the repository root):
    python scripts/data/copy_isimip3b_hazard_craei.py --gcms mpi-esm1-2-hr ukesm1-0-ll --dry-run
    python scripts/data/copy_isimip3b_hazard_craei.py --gcms mpi-esm1-2-hr ukesm1-0-ll --log <csv>
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import xarray as xr

from geofrea.data_acquisition.isimip3b_registry import Isimip3bRegistry, Isimip3bRegistryEntry

COUNTRIES = ("BRA", "IND", "PRT")
SCENARIOS = ("historical", "ssp126", "ssp370", "ssp585")
VARIABLES = ("tasmax", "pr")
SPAN = {"historical": ("1984-01-01", "2014-12-31"), "ssp126": ("2041-01-01", "2070-12-31"), "ssp370": ("2041-01-01", "2070-12-31"), "ssp585": ("2041-01-01", "2070-12-31")}
UNIT = {"tasmax": "K", "pr": "kg m-2 s-1"}
# plausible daily range of the raw bias-adjusted fields (sanity only, nothing is clipped): K and kg m-2 s-1
RANGE = {"tasmax": (200.0, 340.0), "pr": (0.0, 0.05)}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def check_source(path: Path, variable: str, scenario: str, ref_grid: tuple[np.ndarray, np.ndarray] | None) -> list[str]:
    """Problems of one source file, empty when it passes."""
    problems: list[str] = []
    with xr.open_dataset(path) as ds:
        if variable not in ds:
            return [f"variable {variable} missing"]
        da = ds[variable]
        if da.attrs.get("units") != UNIT[variable]:
            problems.append(f"unit {da.attrs.get('units')!r}, expected {UNIT[variable]!r}")
        t = ds.indexes["time"]
        first, last = (str(t[0])[:10], str(t[-1])[:10])
        if (first, last) != SPAN[scenario]:
            problems.append(f"period {first}..{last}, expected {SPAN[scenario][0]}..{SPAN[scenario][1]}")
        if t.has_duplicates or not t.is_monotonic_increasing:
            problems.append("time not strictly increasing")
        years = t.year.value_counts()
        expected_years = int(SPAN[scenario][1][:4]) - int(SPAN[scenario][0][:4]) + 1
        if len(years) != expected_years or (years < 365).any() or (years > 366).any():
            problems.append("a year has fewer than 365 or more than 366 days")
        if ref_grid is not None and not (
            ds["lat"].shape == ref_grid[0].shape and ds["lon"].shape == ref_grid[1].shape
            and np.allclose(ds["lat"], ref_grid[0]) and np.allclose(ds["lon"], ref_grid[1])
        ):
            problems.append("grid differs from the registered files of the country")
        sample = da.isel(time=slice(0, None, 400)).values  # sparse sample of days, whole grid
        lo, hi = RANGE[variable]
        if not np.isfinite(sample).all():
            problems.append("non-finite values in the sample")
        elif sample.min() < lo or sample.max() > hi:
            problems.append(f"values outside [{lo}, {hi}] in the sample: {sample.min()}..{sample.max()}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gcms", nargs="+", required=True)
    ap.add_argument("--dry-run", action="store_true", help="check the sources and list what would be copied; write nothing")
    ap.add_argument("--log", type=Path, help="CSV log to write")
    args = ap.parse_args()

    data = Path(os.environ["GEOFREA_DATA_DIR"])
    craei = Path(os.environ.get("CRAEI_RAW_CLIMATE_DIR") or "D:/Douglas/OUTROS/CRAEI_raw_data/raw/climate") / "isimip3b"
    reg_path = data / "raw" / "isimip3b" / "isimip3b_registry.json"
    registry = Isimip3bRegistry.load(reg_path)

    rows: list[dict] = []
    failed = 0
    for iso in COUNTRIES:
        # grid of the files already registered for the country (any GCM): the new files must share it
        known = next((e for e in registry.entries.values() if e.country_code == iso and Path(e.path).is_file()), None)
        ref_grid = None
        if known is not None:
            with xr.open_dataset(known.path) as ds:
                ref_grid = (ds["lat"].values.copy(), ds["lon"].values.copy())
        for gcm in args.gcms:
            for scenario in SCENARIOS:
                for variable in VARIABLES:
                    key = f"isimip3b/{gcm}/{scenario}/{variable}/{iso}"
                    name = f"{gcm}_{scenario}_{variable}_{iso}.nc"
                    src, dst = craei / gcm / scenario / variable / name, data / "raw" / "isimip3b" / iso / name
                    row = {"key": key, "source": str(src), "destination": str(dst), "size_bytes": "", "sha256_source": "", "sha256_destination": "", "status": ""}
                    rows.append(row)
                    if key in registry.entries and registry.is_complete(key):
                        row["status"] = "already_registered"
                        continue
                    if not src.is_file():
                        row["status"] = "SOURCE_MISSING"
                        failed += 1
                        continue
                    problems = check_source(src, variable, scenario, ref_grid)
                    if problems:
                        row["status"] = "INVALID: " + "; ".join(problems)
                        failed += 1
                        continue
                    row["size_bytes"] = src.stat().st_size
                    if args.dry_run:
                        row["status"] = "would_copy"
                        continue
                    if dst.exists():
                        row["status"] = "DESTINATION_EXISTS_UNREGISTERED"  # never overwritten
                        failed += 1
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    part = dst.with_suffix(".nc.part")
                    shutil.copyfile(src, part)
                    h_src, h_dst = sha256(src), sha256(part)
                    row["sha256_source"], row["sha256_destination"] = h_src, h_dst
                    if h_src != h_dst or part.stat().st_size != row["size_bytes"]:
                        part.unlink(missing_ok=True)
                        row["status"] = "HASH_MISMATCH"
                        failed += 1
                        continue
                    os.replace(part, dst)
                    registry.entries[key] = Isimip3bRegistryEntry(
                        gcm=gcm, scenario=scenario, variable=variable, country_code=iso, path=str(dst),
                        source_sha256=h_dst, size_bytes=dst.stat().st_size, copied_from=str(src),
                    )
                    registry.save(reg_path)  # after each file: a stop leaves the registry consistent with the disk
                    row["status"] = "copied"
                    print(row["status"], key, flush=True)
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        with open(args.log, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    by = {}
    for r in rows:
        k = r["status"].split(":")[0]
        by[k] = by.get(k, 0) + 1
    print(by)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
