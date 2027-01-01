"""V3-07 checks on the real bundle: 15 values traced to the source, the size report and the lock file.

    python scripts/platform/trace_values.py --data-dir <GEOFREA_DATA_DIR> --round <id> --bundle <folder>
        --report <file outside the repository> [--lock web/bundle.lock.json]

Five values per country (world value, worst case, cell count, capacity factor of one cell, distance of one
cell) are read again from the source tables and compared with the bundle. The report holds counts, names
and comparisons only; the lock file holds the bundle version and the SHA-256 of each file, never a value.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from geofrea_platform.layers import grid_of
from geofrea_platform.source import RoundSource


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def trace_country(
    source: RoundSource, iso: str, bundle: Path, world: dict, lines: list[str]
) -> int:
    bad = 0

    def record(label: str, ok: bool) -> None:
        nonlocal bad
        bad += 0 if ok else 1
        lines.append(f"{iso} {label}: {'equal' if ok else 'DIFFERENT'}")

    members = source.table(iso, "supply_gap", f"supply_gap_members_{iso}.parquet")
    row = members[
        (members.scenario == "F0")
        & (members.row_kind == "ensemble")
        & (members.technology == "solar_wind")
    ].iloc[0]
    metric = world["countries"][iso]["solar_wind"]
    record("world value solar_wind", metric["value"] == float(row["delta_e_relative"]))
    record(
        "world worst case solar_wind",
        metric["worst_case"] == float(row["delta_e_worst_mwh_yr"]) / float(row["e_ref_mwh_yr"]),
    )
    doc = json.loads((bundle / f"cell_layers_{iso}_solar.json").read_text(encoding="utf-8"))
    cand = source.table(
        iso,
        "land_eligibility",
        "candidates_solar__central__0p05.parquet",
        columns=["cell_id", "row", "col", "lat_c", "lon_c", "dist_sub_km", "pvcz_zone"],
    )
    pot = source.table(
        iso,
        "technical_potential",
        "potential_solar__central__0p05.parquet",
        columns=["cell_id", "member", "CF"],
    )
    pot["member"] = pot["member"].astype(str)
    index = np.fromfile(bundle / doc["index_file"], dtype="<i4")
    files = {layer["name"]: layer["file"] for layer in doc["layers"]}
    cf = np.fromfile(bundle / files["cf_median"], dtype="<f4")
    dist = np.fromfile(bundle / files["dist_sub_km"], dtype="<f4")
    cand = cand[cand["pvcz_zone"] > 0]
    _, _, _, _, flat = grid_of(cand)
    by_flat = cand.assign(flat=flat).set_index("flat")
    k = len(index) // 2
    src = by_flat.loc[int(index[k])]
    record("cell count solar", len(index) == doc["n_cells"] and doc["n_cells"] <= len(cand))
    cf_members = pot[(pot["cell_id"] == src["cell_id"]) & (pot["member"] != "m0")]["CF"].to_numpy()
    record(
        "capacity factor median of one solar cell",
        len(cf_members) > 0 and abs(float(np.median(cf_members)) - float(cf[k])) <= 1e-6,
    )
    record(
        "substation distance of one solar cell",
        abs(float(src["dist_sub_km"]) - float(dist[k]))
        <= 1e-3 * max(1.0, float(src["dist_sub_km"])),
    )
    return bad


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--round", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--lock", type=Path)
    args = parser.parse_args()
    source = RoundSource(args.data_dir, args.round)
    world = json.loads((args.bundle / "world_metric.json").read_text(encoding="utf-8"))
    lines: list[str] = []
    bad = 0
    for iso in world["countries"]:
        bad += trace_country(source, iso, args.bundle, world, lines)
    files = sorted(p for p in args.bundle.iterdir() if p.is_file())
    total = sum(p.stat().st_size for p in files)
    lines.append(f"TRACED {len(lines)} values, differences {bad}")
    lines.append(f"SIZE total {total} bytes in {len(files)} files (limit 62914560)")
    by_kind: dict[str, int] = {}
    for p in files:
        kind = p.name.split("_")[0] + "_" + p.suffix
        by_kind[kind] = by_kind.get(kind, 0) + p.stat().st_size
    lines += [f"  {k}: {v}" for k, v in sorted(by_kind.items(), key=lambda kv: -kv[1])]
    lines += [
        f"  file {p.name}: {p.stat().st_size}"
        for p in sorted(files, key=lambda p: -p.stat().st_size)[:12]
    ]
    if total > 60 * 1024 * 1024:
        bad += 1
    text = "\n".join(lines) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8", newline="\n")
    if args.lock and not bad:
        manifest = json.loads((args.bundle / "manifest.json").read_text(encoding="utf-8"))
        lock = {
            "bundle_version": manifest["bundle_version"],
            "files": {p.name: sha256(p) for p in files},
        }
        args.lock.write_text(
            json.dumps(lock, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    print(next(x for x in lines if x.startswith("TRACED")))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
