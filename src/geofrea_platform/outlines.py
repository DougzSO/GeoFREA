"""Outlines of the world map from Natural Earth 50 m countries (V3-07, decision D5: de facto lines).

Rings of longitude and latitude, rounded to two decimals, largest country first (a small country is drawn over the large one that surrounds it).
Holes are not drawn. Antarctica is left out of the map. No name is compared: a country is its `ADM0_A3` code.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from geofrea_platform.contract import Boundaries, BoundaryCountry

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
