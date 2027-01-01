"""Outlines of the world map from Natural Earth 50 m countries (V3-07, decision D5: de facto lines).

Rings of longitude and latitude, rounded to two decimals, largest country first (a small country is drawn over the large one that surrounds it).
Holes are not drawn. Antarctica is left out of the map. No name is compared: a country is its `ADM0_A3` code.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from geofrea_platform.contract import Boundaries, BoundaryCountry, RegionOutline, RegionOutlines
from geofrea_platform.regions import match_regions

SIMPLIFY_DEG = 0.02
DECIMALS = 2
LEFT_OUT = {"ATA"}


def _rings(geometry) -> list[list[tuple[float, float]]]:
    parts = list(geometry.geoms) if geometry.geom_type == "MultiPolygon" else [geometry]
    rings: list[list[tuple[float, float]]] = []
    for part in sorted(parts, key=lambda p: -p.area):
        points: list[tuple[float, float]] = []
        for lon, lat in part.exterior.coords:
            point = (round(lon, DECIMALS), round(lat, DECIMALS))
            if not points or points[-1] != point:
                points.append(point)
        if points and points[0] != points[-1]:
            points.append(points[0])
        if len(points) >= 4:
            rings.append(points)
    return rings


def world_outlines(shapefile: Path) -> Boundaries:
    frame = gpd.read_file(shapefile)
    frame = frame[~frame["ADM0_A3"].isin(LEFT_OUT)].copy()
    frame["_area"] = frame.geometry.apply(
        lambda g: g.area
    )  # degrees squared: only an order of drawing
    frame = frame.sort_values(["_area", "ADM0_A3"], ascending=[False, True])
    countries: list[BoundaryCountry] = []
    seen: set[str] = set()
    for _, row in frame.iterrows():
        iso = str(row["ADM0_A3"])
        geometry = row.geometry.simplify(SIMPLIFY_DEG, preserve_topology=True)
        rings = _rings(geometry) if not geometry.is_empty else []
        if not rings or iso in seen:
            continue
        seen.add(iso)
        en = str(row["NAME_EN"] or row["NAME"])
        pt = row.get("NAME_PT")
        countries.append(
            BoundaryCountry(
                iso3=iso,
                names={"en": en, "pt-br": str(pt) if isinstance(pt, str) and pt else en},
                rings=rings,
            )
        )
    return Boundaries(
        note="Natural Earth 50 m countries, de facto lines, simplified (public domain).",
        countries=countries,
    )


# ---- regions of a country (V3-11): Natural Earth admin 1 outlines of the M2 regions matched by an exact code -----------------------------

REGION_SIMPLIFY_DEG = 0.02


def region_outlines(
    iso: str, m2: pd.DataFrame, gadm_attributes: pd.DataFrame, ne_admin1: gpd.GeoDataFrame
) -> RegionOutlines:
    """One entry per M2 region. A region matches by an exact code only (`match_regions`); the others keep their row, with no rings."""
    ne = ne_admin1[ne_admin1["adm0_a3"] == iso]
    match = match_regions(
        m2[["region_gid", "region"]],
        gadm_attributes,
        pd.DataFrame(ne[["adm1_code", "code_hasc", "iso_3166_2"]]),
    )
    geometry = dict(zip(ne["adm1_code"], ne.geometry, strict=True))
    regions = []
    for row in match.itertuples(index=False):
        rings: list[list[tuple[float, float]]] = []
        if row.status == "matched":
            shape = geometry[row.ne_adm1_code].simplify(REGION_SIMPLIFY_DEG, preserve_topology=True)
            rings = _rings(shape) if not shape.is_empty else []
        regions.append(
            RegionOutline(
                region_gid=str(row.region_gid),
                name=str(row.region),
                status=row.status if rings or row.status != "matched" else "unmatched",
                rings=rings,
            )
        )
    return RegionOutlines(country=iso, regions=regions)
