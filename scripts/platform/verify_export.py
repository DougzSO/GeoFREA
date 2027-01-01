"""V3-05 check: every exported table cell equals its source cell, and the world metric equals its source rows (no value is printed).

    python scripts/platform/verify_export.py --data-dir <GEOFREA_DATA_DIR> --bundle <folder> [--report <file>]

The report holds counts only. Read only on both sides.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from geofrea_platform.tables import SPECS


def same(a: object, b: object) -> bool:
    if a is None or (isinstance(b, float) and math.isnan(b)):
        return a is None and (b is None or (isinstance(b, float) and math.isnan(b)))
    if hasattr(b, "item"):
        b = b.item()  # type: ignore[union-attr]
    return a == b


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    lines: list[str] = []
    cells = diffs = 0
    for path in sorted(args.bundle.glob("country_tables_*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        iso = doc["country"]
        for table in doc["tables"]:
            spec = next(s for s in SPECS if s.id == table["id"])
            frame = pd.read_parquet(args.data_dir / "outputs" / table["source_file"])
            for column, value in spec.where:
                frame = frame[frame[column] == value]
            frame = frame[[c["name"] for c in table["columns"]]].reset_index(drop=True)
            bad = len(table["rows"]) != len(frame)
            n = d = 0
            if not bad:
                for exported, original in zip(
                    table["rows"], frame.itertuples(index=False, name=None), strict=True
                ):
                    for x, y in zip(exported, original, strict=True):
                        n += 1
                        d += 0 if same(x, y) else 1
            cells += n
            diffs += d + (1 if bad else 0)
            lines.append(
                f"{iso} {table['id']}: rows {len(table['rows'])} of {len(frame)}, cells {n}, differences {d}{' ROW COUNT' if bad else ''}"
            )
    world = json.loads((args.bundle / "world_metric.json").read_text(encoding="utf-8"))
    for iso, rows in world["countries"].items():
        members = pd.read_parquet(
            args.data_dir
            / "outputs"
            / iso
            / "supply_gap"
            / "data"
            / f"supply_gap_members_{iso}.parquet"
        )
        for selection, row in rows.items():
            src = members[
                (members.scenario == "F0")
                & (members.row_kind == "ensemble")
                & (members.technology == selection)
            ]
            if row["status"] != "value":
                lines.append(f"{iso} metric {selection}: not evaluable")
                continue
            r = src.iloc[0]
            ok = (
                row["value"] == float(r["delta_e_relative"])
                and row["share_negative"] == float(r["share_negative"])
                and row["share_positive"] == float(r["share_positive"])
                and row["n_members_found"] == int(r["n_members_found"])
            )
            cells += 4
            diffs += 0 if ok else 1
            lines.append(
                f"{iso} metric {selection}: {'equal' if ok else 'DIFFERENT'} to its source row"
            )
    lines.append(f"TOTAL cells compared {cells}, differences {diffs}")
    text = "\n".join(lines) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8", newline="\n")
    print(lines[-1])
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
