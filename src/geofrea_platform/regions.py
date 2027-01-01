"""Correspondence between the regions of M2 (GADM level 1) and the outline regions of the web (Natural Earth admin 1), V3-04.

A region matches only by an exact code: the HASC code of GADM (`HASC_1`) against `code_hasc` of Natural Earth, else the ISO 3166-2 code
(`ISO_1` against `iso_3166_2`). A name is never compared. A region with no exact match is reported as `unmatched` for the owner's
verdict; a code that points to two Natural Earth units is `ambiguous`. Two M2 regions on one outline unit are reported as `shared`.
"""

from __future__ import annotations

import pandas as pd

COLUMNS = ["region_gid", "region", "ne_adm1_code", "method", "status"]


def match_regions(m2: pd.DataFrame, gadm: pd.DataFrame, ne: pd.DataFrame) -> pd.DataFrame:
    """One row per M2 region. `m2`: region_gid, region. `gadm`: GID_1, HASC_1, ISO_1. `ne`: adm1_code, code_hasc, iso_3166_2."""
    g = gadm.set_index("GID_1")
    rows = []
    for region_gid, region in (
        m2[["region_gid", "region"]].drop_duplicates().itertuples(index=False)
    ):
        hasc = g["HASC_1"].get(region_gid) if region_gid in g.index else None
        iso = g["ISO_1"].get(region_gid) if region_gid in g.index else None
        found: list[str] = []
        method = "none"
        if isinstance(hasc, str) and hasc not in ("NA", ""):
            found = ne.loc[ne["code_hasc"] == hasc, "adm1_code"].tolist()
            method = "hasc" if found else "none"
        if not found and isinstance(iso, str) and iso not in ("NA", ""):
            found = ne.loc[ne["iso_3166_2"] == iso, "adm1_code"].tolist()
            method = "iso_3166_2" if found else "none"
        if len(found) == 1:
            rows.append((region_gid, region, found[0], method, "matched"))
        elif len(found) > 1:
            rows.append((region_gid, region, None, method, "ambiguous"))
        else:
            rows.append((region_gid, region, None, "none", "unmatched"))
    out = pd.DataFrame(rows, columns=COLUMNS)
    counts = out.loc[out["status"] == "matched", "ne_adm1_code"].value_counts()
    shared = counts[counts > 1].index
    out.loc[out["ne_adm1_code"].isin(shared), "status"] = "shared"
    return out
