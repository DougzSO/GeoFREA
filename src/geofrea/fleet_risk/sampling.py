"""Value of `delta_dis` at the cell of each plant, for every member (M-M1-02).

A plant takes the value of the cell that contains it (native 0.5 degrees, no interpolation, no search of neighbouring cells). A plant outside every
cell of the table, or in a cell without a valid `delta_dis`, has no sensitivity for that member: the value stays missing and its flag says why.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .contracts import PlantMemberRow  # noqa: F401  (documented output of `plant_members`)

FLAG_NO_CELL = "no_cell"  # the plant is outside every cell of the hydrology table
KEY = ["ghm", "gcm", "ssp"]


class SamplingError(ValueError):
    pass


def cell_of(
    lat: np.ndarray, lon: np.ndarray, centres_lat: np.ndarray, centres_lon: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Centre of the grid cell that contains each point (NaN when the cell is not in the grid). The cell size is read from the centres."""
    cl = np.unique(np.round(np.asarray(centres_lat, dtype="float64"), 6))
    co = np.unique(np.round(np.asarray(centres_lon, dtype="float64"), 6))
    if cl.size < 2 or co.size < 2:
        raise SamplingError("the grid needs at least two latitudes and two longitudes")
    res_lat, res_lon = float(np.min(np.diff(cl))), float(np.min(np.diff(co)))
    la, lo = np.asarray(lat, dtype="float64"), np.asarray(lon, dtype="float64")
    out_lat = cl[np.abs(cl[None, :] - la[:, None]).argmin(axis=1)]
    out_lon = co[np.abs(co[None, :] - lo[:, None]).argmin(axis=1)]
    inside = (np.abs(out_lat - la) <= res_lat / 2 + 1e-9) & (
        np.abs(out_lon - lo) <= res_lon / 2 + 1e-9
    )
    return np.where(inside, out_lat, np.nan), np.where(inside, out_lon, np.nan)


def assign_cells(plants: pd.DataFrame, hydrology: pd.DataFrame) -> pd.DataFrame:
    """`plants` with `cell_lat` and `cell_lon` (NaN when the plant is outside the grid) and, further, only cells present in the table."""
    cells = hydrology[["lat", "lon"]].drop_duplicates()
    clat, clon = cell_of(
        plants["lat"].to_numpy(),
        plants["lon"].to_numpy(),
        cells["lat"].to_numpy(),
        cells["lon"].to_numpy(),
    )
    out = plants.copy()
    out["cell_lat"], out["cell_lon"] = clat, clon
    present = pd.MultiIndex.from_frame(cells.round(6))
    idx = pd.MultiIndex.from_arrays([np.round(clat, 6), np.round(clon, 6)])
    gone = ~idx.isin(present)
    out.loc[gone, ["cell_lat", "cell_lon"]] = np.nan
    return out


def plant_members(plants: pd.DataFrame, hydrology: pd.DataFrame) -> pd.DataFrame:
    """Long table plant x member with `delta_dis` and `flag`. Needs `plants` with `cell_lat`, `cell_lon`, `gem_unit_id`, `country`, `association`."""
    need = {"country", "ghm", "gcm", "ssp", "lat", "lon", "delta_dis", "flag"}
    if need - set(hydrology.columns):
        raise SamplingError(f"hydrology table without {sorted(need - set(hydrology.columns))}")
    members = hydrology[KEY].drop_duplicates().reset_index(drop=True)
    base = plants[["country", "gem_unit_id", "association", "cell_lat", "cell_lon"]].merge(
        members, how="cross"
    )
    h = hydrology[[*KEY, "lat", "lon", "delta_dis", "flag"]].copy()
    h["_k"] = list(zip(h["lat"].round(6), h["lon"].round(6), strict=True))
    base["_k"] = list(zip(base["cell_lat"].round(6), base["cell_lon"].round(6), strict=True))
    out = base.merge(h.drop(columns=["lat", "lon"]), on=[*KEY, "_k"], how="left").drop(columns="_k")
    out.loc[out["cell_lat"].isna(), "flag"] = FLAG_NO_CELL
    out["delta_dis"] = out["delta_dis"].where(
        out["flag"].eq("ok")
    )  # a value is used only when its cell is `ok`
    return out.drop(columns=["cell_lat", "cell_lon"])
