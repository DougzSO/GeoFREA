"""Spatial inputs of the association classes (M-M1-06): nearest river reach, basins reached within the limit, candidate basins of an approximate point.

Distances are metres in the world equidistant cylindrical projection (EPSG:4087), the same for plants, reaches and basins. Reaches are HydroRIVERS
(`HYRIV_ID`, `MAIN_RIV`), basins are HydroBASINS (`HYBAS_ID`, one level). A basin of a reach is the basin that holds the point of that reach closest to
the plant; a reach that runs along a boundary does not count twice.
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

CRS_M = "EPSG:4087"
REACH_ID, REACH_MAIN, BASIN_ID = "HYRIV_ID", "MAIN_RIV", "HYBAS_ID"


class SpatialError(ValueError):
    pass


def _points(plants: pd.DataFrame) -> gpd.GeoDataFrame:
    g = gpd.GeoDataFrame(
        plants[["gem_unit_id"]].copy(),
        geometry=gpd.points_from_xy(plants["lon"], plants["lat"]),
        crs=4326,
    )
    return g.to_crs(CRS_M)


def association_inputs(
    plants: pd.DataFrame,
    reaches: gpd.GeoDataFrame,
    basins: gpd.GeoDataFrame,
    *,
    max_distance_m: float,
    candidate_radius_m: float | None,
) -> pd.DataFrame:
    """Per plant: `dist_nearest_m`, `nearest_reach_id`, `main_riv`, `basin_id` (of the nearest reach point), `n_basins_within_limit`, `n_basins_candidate`.

    `candidate_radius_m` is the positional tolerance of a coordinate that is not exact. It has no default: when it is None no candidate area is
    defined and `n_basins_candidate` is missing (such plants stay unassociated).
    """
    for name, gdf, col in (("reaches", reaches, REACH_ID), ("basins", basins, BASIN_ID)):
        if col not in gdf.columns:
            raise SpatialError(f"{name} without column {col}")
    if max_distance_m <= 0:
        raise SpatialError("the distance limit must be positive")
    pts = _points(plants)
    rch = reaches.to_crs(CRS_M).reset_index(drop=True)
    bas = basins.to_crs(CRS_M).reset_index(drop=True)
    out = pd.DataFrame({"gem_unit_id": pts["gem_unit_id"].to_numpy()})
    near = gpd.sjoin_nearest(
        pts, rch[[REACH_ID, REACH_MAIN, "geometry"]], how="left", distance_col="d"
    )
    near = near.sort_values(["gem_unit_id", "d", REACH_ID]).drop_duplicates("gem_unit_id")
    out = out.merge(
        near[["gem_unit_id", "d", REACH_ID, REACH_MAIN]].rename(
            columns={"d": "dist_nearest_m", REACH_ID: "nearest_reach_id", REACH_MAIN: "main_riv"}
        ),
        on="gem_unit_id",
        how="left",
    )
    out["basin_id"] = _basin_of_points(pts, near, rch, bas)

    # basins reached by the reaches within the limit: the basin of the closest point of each such reach
    ball = pts.copy()
    ball["geometry"] = pts.buffer(max_distance_m)
    pairs = gpd.sjoin(ball, rch[[REACH_ID, "geometry"]], how="inner", predicate="intersects")
    pairs = pairs.reset_index().rename(columns={"index": "p"})
    n_within = pd.Series(0, index=out["gem_unit_id"], dtype="int64")
    if len(pairs):
        pp = pts.geometry.to_numpy()[pairs["p"].to_numpy()]
        rg = rch.geometry.to_numpy()[pairs["index_right"].to_numpy()]
        close = shapely.line_interpolate_point(rg, shapely.line_locate_point(rg, pp))
        cp = gpd.GeoDataFrame(
            {"gem_unit_id": pairs["gem_unit_id"].to_numpy()}, geometry=close, crs=CRS_M
        )
        hit = gpd.sjoin(cp, bas[[BASIN_ID, "geometry"]], how="inner", predicate="intersects")
        n_within = (
            hit.groupby("gem_unit_id")[BASIN_ID]
            .nunique()
            .reindex(n_within.index)
            .fillna(0)
            .astype("int64")
        )
    out["n_basins_within_limit"] = out["gem_unit_id"].map(n_within).fillna(0).astype("int64")

    if candidate_radius_m is None:
        out["n_basins_candidate"] = np.nan
    else:
        cb = pts.copy()
        cb["geometry"] = pts.buffer(candidate_radius_m)
        hit = gpd.sjoin(cb, bas[[BASIN_ID, "geometry"]], how="inner", predicate="intersects")
        n_cand = hit.groupby("gem_unit_id")[BASIN_ID].nunique()
        out["n_basins_candidate"] = out["gem_unit_id"].map(n_cand).fillna(0).astype("int64")
    return out


def _basin_of_points(
    pts: gpd.GeoDataFrame, near: pd.DataFrame, rch: gpd.GeoDataFrame, bas: gpd.GeoDataFrame
) -> list:
    """Basin id holding the closest point of the nearest reach (NaN without a reach)."""
    ids = []
    geom = rch.set_index(REACH_ID).geometry
    for uid, rid in zip(
        pts["gem_unit_id"],
        pts["gem_unit_id"].map(near.set_index("gem_unit_id")[REACH_ID]),
        strict=True,
    ):
        ids.append((uid, rid))
    if not ids:
        return []
    rows = pd.DataFrame(ids, columns=["gem_unit_id", "rid"]).dropna()
    if rows.empty:
        return [np.nan] * len(pts)
    p = pts.set_index("gem_unit_id").geometry.reindex(rows["gem_unit_id"]).to_numpy()
    r = geom.reindex(rows["rid"]).to_numpy()
    q = shapely.line_interpolate_point(r, shapely.line_locate_point(r, p))
    g = gpd.GeoDataFrame({"gem_unit_id": rows["gem_unit_id"].to_numpy()}, geometry=q, crs=CRS_M)
    h = gpd.sjoin(g, bas[[BASIN_ID, "geometry"]], how="left", predicate="intersects")
    h = h.sort_values(["gem_unit_id", BASIN_ID]).drop_duplicates("gem_unit_id")
    mapped = h.set_index("gem_unit_id")[BASIN_ID]
    return pts["gem_unit_id"].map(mapped).tolist()
