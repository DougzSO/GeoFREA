"""Region correspondence of the platform (V3-04): M2 regions (GADM level 1) against Natural Earth admin 1, by exact code only.

Reads `GEOFREA_DATA_DIR` (outputs of M2, GADM, Natural Earth) and writes one CSV to the folder given as `--out`, which must be outside the
repository: GADM region names and identifiers are restricted data (docs/PUBLICATION.md, rule 6). Run:
`python scripts/platform/build_region_correspondence.py --data-dir <dir> --out <dir>`. Nothing is written under the data directory.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

from geofrea_platform.regions import match_regions

COUNTRIES = ("BRA", "PRT", "IND")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    ne_all = gpd.read_file(
        args.data_dir / "raw" / "natural_earth" / "_global" / "ne_10m_admin_1_states_provinces.shp"
    )
    frames = []
    for iso in COUNTRIES:
        m2 = pd.read_parquet(
            args.data_dir
            / "outputs"
            / iso
            / "supply_gap"
            / "data"
            / f"supply_gap_regions_{iso}.parquet",
            columns=["region", "region_gid"],
        )
        gadm = pd.DataFrame(
            gpd.read_file(
                args.data_dir / "raw" / "gadm" / iso / f"gadm41_{iso}_1_mainland.shp"
            ).drop(columns="geometry")
        )
        ne = pd.DataFrame(
            ne_all.loc[ne_all["adm0_a3"] == iso, ["adm1_code", "code_hasc", "iso_3166_2"]]
        )
        out = match_regions(m2, gadm, ne)
        out.insert(0, "iso3", iso)
        frames.append(out)
        print(iso, len(out), out["status"].value_counts().to_dict())
    args.out.mkdir(parents=True, exist_ok=True)
    table = pd.concat(frames, ignore_index=True)
    table.to_csv(args.out / "region_correspondence.csv", index=False)
    print(
        table.loc[
            table["status"] != "matched", ["iso3", "region_gid", "region", "status"]
        ].to_string(index=False)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
