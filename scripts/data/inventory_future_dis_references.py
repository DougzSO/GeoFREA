"""Inventory of the global ISIMIP3b source files needed to verify by value the future 2015soc `dis` products (gate before `prereg-v2`).

Read-only: it reads the acquisition plan and the manifest in `GEOFREA_DATA_DIR/raw/isimip3b`, downloads nothing and writes only the CSV given with
`--out`. The 135 local future products (3 hydrological models x 5 GCMs x 3 SSPs x 3 countries) are cuts of 45 global files; each row is one global file
with the catalogue sha512 and size from the plan, and the three local products it must reproduce, with their manifest sha256.

    python scripts/data/inventory_future_dis_references.py --data-dir <GEOFREA_DATA_DIR> --out docs/evidence/2015soc_acquisition/future_dis_references.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

_FIELDS = (
    "ghm", "gcm", "scenario", "global_path", "global_bytes", "catalogue_checksum_type", "catalogue_checksum",
    "local_products", "local_sha256_BRA", "local_sha256_IND", "local_sha256_PRT", "origin_of_local_products",
)
EXPECTED_GLOBAL_FILES = 45
EXPECTED_LOCAL_PRODUCTS = 135


def build_rows(plan: dict, manifest: dict) -> list[dict]:
    """One row per global file of `dis`, 2015soc, future scenario, in sorted order. Raises when the counts are not 45 and 135."""
    groups: dict[str, dict] = {}
    for it in plan["items"]:
        if it["variable"] != "dis" or it["soc"] != "2015soc" or it["scenario"] == "historical":
            continue
        g = groups.setdefault(it["global_path"], {"item": it, "local": {}})
        entry = manifest["entries"][it["rel_path"]]
        g["local"][it["country"]] = (it["rel_path"], entry["sha256"], entry.get("origin", ""))
    rows = []
    for path in sorted(groups):
        it, local = groups[path]["item"], groups[path]["local"]
        rows.append({
            "ghm": it["ghm"], "gcm": it["gcm"], "scenario": it["scenario"], "global_path": path,
            "global_bytes": it["global_bytes"], "catalogue_checksum_type": it["global_checksum_type"],
            "catalogue_checksum": it["global_checksum"], "local_products": len(local),
            **{f"local_sha256_{c}": local[c][1] if c in local else "" for c in ("BRA", "IND", "PRT")},
            "origin_of_local_products": ";".join(sorted({v[2] for v in local.values()})),
        })
    if len(rows) != EXPECTED_GLOBAL_FILES or sum(r["local_products"] for r in rows) != EXPECTED_LOCAL_PRODUCTS:
        raise ValueError(f"expected {EXPECTED_GLOBAL_FILES} global files and {EXPECTED_LOCAL_PRODUCTS} products, got {len(rows)} and "
                         f"{sum(r['local_products'] for r in rows)}")
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    root = args.data_dir / "raw" / "isimip3b"
    plan = json.loads((root / "isimip3b_v2_plan.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / "isimip3b_v2_manifest.json").read_text(encoding="utf-8"))
    rows = build_rows(plan, manifest)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} global files, {sum(r['local_products'] for r in rows)} local products, {sum(int(r['global_bytes']) for r in rows)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
