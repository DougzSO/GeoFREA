"""Value of `delta_dis` at the cell of each plant, for every member (M-M1-02).

A plant takes the value of the cell that contains it (native 0.5 degrees, no interpolation, no search of neighbouring cells). A plant outside every
cell of the table, or in a cell without a valid `delta_dis`, has no sensitivity for that member: the value stays missing and its flag says why.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from geofrea.climate_forcing.members import REFERENCE_MEMBER_ID
from geofrea.land_eligibility.cells import cell_id, cell_row_col

from .atmospheric import (
    FLAG_NO_PIXEL,
    FLAG_NO_REFERENCE_CF,
    WindPixelInputs,
    plant_resources,
    solar_sensitivity,
    wind_cf_ratio,
)
from .contracts import TECH_SOLAR, TECH_WIND, PlantMemberRow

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
    base = plants[
        ["country", "technology", "gem_unit_id", "association", "cell_lat", "cell_lon"]
    ].merge(members, how="cross")
    h = hydrology[[*KEY, "lat", "lon", "delta_dis", "flag"]].copy()
    h["_k"] = list(zip(h["lat"].round(6), h["lon"].round(6), strict=True))
    base["_k"] = list(zip(base["cell_lat"].round(6), base["cell_lon"].round(6), strict=True))
    out = base.merge(h.drop(columns=["lat", "lon"]), on=[*KEY, "_k"], how="left").drop(columns="_k")
    out.loc[out["cell_lat"].isna(), "flag"] = FLAG_NO_CELL
    out["delta_dis"] = out["delta_dis"].where(
        out["flag"].eq("ok")
    )  # a value is used only when its cell is `ok`
    return out.drop(columns=["cell_lat", "cell_lon"])


# ---- solar and wind: members of the F4 forcing (DEC-121) ---------------------------------------------------------------------------------

FLAG_NO_ROW = "no_row"  # the cell of the plant has rows for other members but none for this one
FLAG_NO_WIND = "no_wind_channel"  # the member has no `delta_wind` in the cell of the plant
FLAG_NO_INPUT = "no_input"  # `delta_rsds` or `dT` missing
NOT_APPLICABLE_GHM = "not_applicable"
_V2_ID = re.compile(r"^v2_(?P<model>[a-z0-9-]+)_(?P<ens>r\d+i\d+p\d+f\d+)_(?P<ssp>ssp\d{3})_\d{4}_\d{4}$")  # the member id of F4 v2 (read here by form, not by import)
_V1_ID = re.compile(r"^m_(?P<gcm>.+)_(?P<ssp>ssp\d+)_\d{4}_\d{4}$")


def parse_member(member: str) -> tuple[str, str]:
    """`(gcm, ssp)` of an F4 member id (v2 `v2_<model>_<ensemble>_<ssp>_<start>_<end>`, or the v1 form); anything else raises."""
    v2 = _V2_ID.match(member)
    if v2 is not None:
        return f"{v2['model']}_{v2['ens']}", v2["ssp"]
    m = _V1_ID.match(member)
    if m is None:
        raise SamplingError(f"member {member!r} is neither a v2 nor a v1 member id")
    return m["gcm"], m["ssp"]


def plant_cell_ids(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Id of the F4 cell (active lattice) of each point, `-1` for a point outside the lattice."""
    lat, lon = np.asarray(lat, dtype="float64"), np.asarray(lon, dtype="float64")
    try:
        return np.asarray(cell_id(*cell_row_col(lat, lon)), dtype="int64")
    except ValueError:
        out = np.full(lat.shape, -1, dtype="int64")
        for i in range(lat.size):
            try:
                out[i] = int(cell_id(*cell_row_col(lat[i], lon[i])))
            except ValueError:
                pass
        return out


def atmospheric_members(
    plants: pd.DataFrame,
    forcing: pd.DataFrame,
    technology: str,
    *,
    gamma: float | None = None,
    wind: WindPixelInputs | None = None,
) -> pd.DataFrame:
    """Long table plant x member of a solar or wind component with the F4 inputs, the flag and `s` (`PlantMemberRow` without the exposure).

    Needs `plants` with `country`, `gem_unit_id`, `association`, `lat`, `lon` and `cell_id`. The members are those of `forcing` except `m0`; a plant takes the
    row of its own cell and member, with no neighbour and no interpolation. A value is used only where its flag is `ok`.
    """
    need = {"cell_id", "member", "delta_rsds", "dT", "delta_wind"}
    if need - set(forcing.columns):
        raise SamplingError(f"forcing table without {sorted(need - set(forcing.columns))}")
    if technology not in (TECH_SOLAR, TECH_WIND):
        raise SamplingError(f"{technology!r} is not an atmospheric component")
    if technology == TECH_SOLAR and gamma is None:
        raise SamplingError("the solar sensitivity needs gamma (M-F5-02)")
    if technology == TECH_WIND and wind is None:
        raise SamplingError("the wind sensitivity needs the F5 settings and the resource rasters")
    f = forcing[forcing["member"].ne(REFERENCE_MEMBER_ID)]
    ids = sorted(f["member"].unique())
    parsed = (
        pd.DataFrame(
            {
                "member": ids,
                "ghm": NOT_APPLICABLE_GHM,
                **dict(zip(("gcm", "ssp"), zip(*map(parse_member, ids), strict=True), strict=True)),
            }
        )
        if ids
        else pd.DataFrame(columns=["member", "ghm", "gcm", "ssp"])
    )
    base = plants[
        ["country", "technology", "gem_unit_id", "association", "cell_id", "lon", "lat"]
    ].merge(parsed, how="cross")
    base["_plant"] = base.groupby("gem_unit_id", sort=False).ngroup()
    cols = ["cell_id", "member", "delta_rsds", "dT", "delta_wind"]
    out = base.merge(
        f[cols].drop_duplicates(["cell_id", "member"]),
        on=["cell_id", "member"],
        how="left",
        indicator=True,
    )
    out = out.rename(columns={"dT": "dt_k"})
    cells_present = set(f["cell_id"].unique())
    flag = np.where(
        out["_merge"].eq("both"),
        "ok",
        np.where(out["cell_id"].isin(cells_present), FLAG_NO_ROW, FLAG_NO_CELL),
    )
    out["flag"] = flag
    ok = out["flag"].eq("ok")
    out.loc[ok & out["dt_k"].isna(), "flag"] = FLAG_NO_INPUT
    if technology == TECH_SOLAR:
        out.loc[ok & out["delta_rsds"].isna(), "flag"] = FLAG_NO_INPUT
        ok = out["flag"].eq("ok")
        out["s"] = np.nan
        out.loc[ok, "s"] = solar_sensitivity(
            out.loc[ok, "delta_rsds"].to_numpy(), out.loc[ok, "dt_k"].to_numpy(), float(gamma)
        )
        out["cf_ratio"] = np.nan
        out["delta_wind"] = np.nan
    else:
        out.loc[ok & out["delta_wind"].isna(), "flag"] = FLAG_NO_WIND
        a_h, k_h, rho_h, px = plant_resources(
            wind,
            base.drop_duplicates("gem_unit_id")["lon"].to_numpy(),
            base.drop_duplicates("gem_unit_id")["lat"].to_numpy(),
        )
        per_plant = pd.DataFrame(
            {"_plant": np.arange(len(a_h)), "a_h": a_h, "k_h": k_h, "rho_h": rho_h, "px": px}
        )
        out = out.merge(per_plant, on="_plant", how="left")
        ok = out["flag"].eq("ok")
        out.loc[ok & ~out["px"].astype(bool), "flag"] = FLAG_NO_PIXEL
        ok = out["flag"].eq("ok")
        out["cf_ratio"] = np.nan
        r = wind_cf_ratio(
            out.loc[ok, "a_h"],
            out.loc[ok, "k_h"],
            out.loc[ok, "rho_h"],
            out.loc[ok, "dt_k"],
            out.loc[ok, "delta_wind"],
            wind.settings,
        )
        out.loc[ok, "cf_ratio"] = r
        out.loc[ok & out["cf_ratio"].isna(), "flag"] = FLAG_NO_REFERENCE_CF
        out["s"] = out["cf_ratio"] - 1.0
        out["delta_rsds"] = np.nan
    for c in ("delta_dis",):
        out[c] = np.nan
    keep = [*PlantMemberRow.model_fields]
    keep = [c for c in keep if c not in ("exposure_capacity_mw",)]
    return out[keep]
