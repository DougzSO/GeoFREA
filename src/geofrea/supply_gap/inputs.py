"""Adapters of M2: reference capacity factor `CF_m0` at a unit, planned units prepared with the formulas of M1, and the entry point that reads the files.

Nothing in M1, F5 or F6 is changed: M2 imports their functions. Solar: `CF_m0 = pvout_kwh_kwp_day / 24` (M-F5-02, the layer of F2b at the pixel of the unit).
Wind: the F5 kernel `wind_cf_member` at the member `m0` (dT = 0, delta_wind = 1) on the Weibull resources of the pixel, with `eta_loss`, as M-F5-03 defines it.
A planned unit enters only with exact coordinates, a region and a defined input; it is never added to the operating population of M1 and no probability of
realisation is attached to it (DEC-126). The units of M1 are read as M1 wrote them (`fleet_risk_plants`, `fleet_risk_plant_members`).
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from geofrea.fleet_risk import contracts as m1c
from geofrea.fleet_risk.atmospheric import (
    WindPixelInputs,
    plant_resources,
    sample_layers,
)
from geofrea.fleet_risk.pipeline import data_dir as m1_data_dir
from geofrea.fleet_risk.regions import assign_regions
from geofrea.fleet_risk.sampling import atmospheric_members, plant_cell_ids
from geofrea.technical_potential.cf_table import cf_integral
from geofrea.technical_potential.weibull_cf import wind_cf_member

from .config import SupplyGapConfig
from .contracts import TECH_HYDRO, TECH_SOLAR, TECH_WIND
from .pipeline import SupplyGapError, SupplyGapSummary, build_supply_gap

LOG = logging.getLogger(__name__)
HOURS_PER_DAY = 24.0  # M-F5-02
PLANNED_HYDRO_REASON = "planned_hydro_not_evaluated"  # no association of a planned unit with a river (M-M1-06 covers operating units only)


def solar_cf_reference(pvout_kwh_kwp_day: np.ndarray) -> np.ndarray:
    """`CF_m0 = PVOUT / 24` (M-F5-02). A negative or missing PVOUT gives NaN. The value is per kWp DC (M-F6-12): see L-285 for the capacity basis."""
    v = np.asarray(pvout_kwh_kwp_day, dtype="float64")
    return np.where(np.isfinite(v) & (v >= 0.0), v / HOURS_PER_DAY, np.nan)


def wind_cf_reference(a_h: np.ndarray, k_h: np.ndarray, rho_h: np.ndarray, settings) -> np.ndarray:
    """`CF_m0` of the F5 wind kernel (`wind_cf_member` at `dT = 0`, `delta_wind = 1`), `eta_loss` included; NaN where a resource is missing or not positive."""
    a_h, k_h, rho_h = (np.asarray(x, dtype="float64") for x in (a_h, k_h, rho_h))
    if settings.curve is None:
        raise SupplyGapError("the wind reference needs the reference turbine curve")
    valid = np.isfinite(a_h) & np.isfinite(k_h) & np.isfinite(rho_h) & (a_h > 0) & (k_h > 0)
    out = np.full(a_h.shape, np.nan)
    if not valid.any():
        return out
    curve = settings.curve
    rho0 = (
        settings.rho0
        if curve.reference_density_kg_m3 is None
        else float(curve.reference_density_kg_m3)
    )
    integral = (
        None
        if settings.wind_cf_integral == "exact"
        else cf_integral(curve, settings.wind_cf_integral)
    )
    n = int(valid.sum())
    out[valid] = wind_cf_member(
        a_h[valid],
        k_h[valid],
        rho_h[valid],
        np.zeros(n),
        np.ones(n),
        curve,
        float(settings.parameters["eta_loss"]),
        rho0,
        settings.t_star_k,
        integral,
    )
    return out


def reference_cf(
    units: pd.DataFrame, *, pvout_path: Path | None, wind: WindPixelInputs | None
) -> pd.DataFrame:
    """`cf_ref` (`gem_unit_id`, `cf_m0`) of the solar and wind units that have coordinates; every other unit is absent (and so has no reference energy)."""
    parts = []
    for tech in (TECH_SOLAR, TECH_WIND):
        u = units[units["technology"].eq(tech) & units["lat"].notna() & units["lon"].notna()]
        if u.empty:
            continue
        lon, lat = u["lon"].to_numpy(dtype="float64"), u["lat"].to_numpy(dtype="float64")
        if tech == TECH_SOLAR:
            if pvout_path is None:
                continue
            cf = solar_cf_reference(sample_layers({"pvout": pvout_path}, lon, lat)["pvout"])
        else:
            if wind is None:
                continue
            a_h, k_h, rho_h, _ = plant_resources(wind, lon, lat)
            cf = wind_cf_reference(a_h, k_h, rho_h, wind.settings)
        parts.append(pd.DataFrame({"gem_unit_id": u["gem_unit_id"].to_numpy(), "cf_m0": cf}))
    return (
        pd.concat(parts, ignore_index=True)
        if parts
        else pd.DataFrame(columns=["gem_unit_id", "cf_m0"])
    )


def operating_units(
    plants: pd.DataFrame, members: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The units and members of M1 in the shape of M2 (the `fleet_risk_plants` and `fleet_risk_plant_members` tables as M1 wrote them)."""
    need = {
        "country",
        "technology",
        "gem_unit_id",
        "status",
        "capacity_mw",
        "region",
        "region_gid",
        "eligible",
        "eligibility",
        "lat",
        "lon",
    }
    if need - set(plants.columns):
        raise SupplyGapError(f"fleet_risk_plants without {sorted(need - set(plants.columns))}")
    u = plants[[*sorted(need), "location_accuracy"]].copy()
    m = members[["gem_unit_id", "ghm", "gcm", "ssp", "s"]].copy()
    return u, m


def planned_units(
    non_operating: pd.DataFrame,
    polygons: gpd.GeoDataFrame,
    forcing: pd.DataFrame,
    *,
    gamma: float | None,
    wind: WindPixelInputs | None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Units that are not operating, prepared with the same formulas as M1 (`atmospheric_members`): exact coordinates, a GADM region and a valid input.

    A unit that fails keeps the reason in `eligibility` (`no_coordinates`, `coordinates_not_exact`, `no_region`, `planned_hydro_not_evaluated`) and stays in the
    coverage. The sensitivity of a unit with all inputs is the one of M1; it is never computed for a unit with approximate coordinates. Returns `(units, members)`.
    """
    if non_operating.empty:
        return pd.DataFrame(columns=list(_unit_cols())), pd.DataFrame(
            columns=["gem_unit_id", "ghm", "gcm", "ssp", "s"]
        )
    df = non_operating.copy()
    df["region"] = None
    exact = (
        df["location_accuracy"].astype(str).str.lower().eq("exact")
        & df["lat"].notna()
        & df["lon"].notna()
    )
    placed = assign_regions(
        df.assign(location_accuracy=np.where(exact, "exact", "other")), polygons
    )
    df["region"], df["region_gid"], df["region_status"] = (
        placed["region"],
        placed["region_gid"],
        placed["region_status"],
    )
    reason = pd.Series("eligible", index=df.index, dtype="object")
    reason[df["lat"].isna() | df["lon"].isna()] = "no_coordinates"
    reason[reason.eq("eligible") & ~exact] = "coordinates_not_exact"
    reason[reason.eq("eligible") & df["region_status"].ne("assigned")] = "no_region"
    reason[df["technology"].eq(TECH_HYDRO)] = PLANNED_HYDRO_REASON
    reason[reason.eq("eligible") & df["technology"].eq(TECH_SOLAR) & (gamma is None)] = (
        "no_parameter_for_the_component"
    )
    reason[reason.eq("eligible") & df["technology"].eq(TECH_WIND) & (wind is None)] = (
        "no_parameter_for_the_component"
    )
    df["eligibility"] = reason
    df["eligible"] = reason.eq("eligible")
    members = []
    for tech in (TECH_SOLAR, TECH_WIND):
        p = df[df["eligible"] & df["technology"].eq(tech)].copy()
        if p.empty:
            continue
        p["cell_id"] = plant_cell_ids(p["lat"].to_numpy(), p["lon"].to_numpy())
        p["association"] = m1c.NOT_APPLICABLE
        members.append(
            atmospheric_members(p, forcing, tech, gamma=gamma, wind=wind)[
                ["gem_unit_id", "ghm", "gcm", "ssp", "s"]
            ]
        )
    units = df[list(_unit_cols())]
    m = (
        pd.concat(members, ignore_index=True)
        if members
        else pd.DataFrame(columns=["gem_unit_id", "ghm", "gcm", "ssp", "s"])
    )
    return units, m


def _unit_cols() -> tuple[str, ...]:
    return (
        "country",
        "technology",
        "gem_unit_id",
        "status",
        "capacity_mw",
        "region",
        "region_gid",
        "eligible",
        "eligibility",
        "lat",
        "lon",
        "location_accuracy",
    )


def read_m1(iso: str, root: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The M1 plants and plant-member tables of a country as written by the phase (nothing is recomputed)."""
    d = m1_data_dir(iso, root)
    p, m = d / f"{m1c.TABLE_PLANTS}_{iso}.parquet", d / f"{m1c.TABLE_MEMBERS}_{iso}.parquet"
    for f in (p, m):
        if not f.is_file():
            raise SupplyGapError(f"{iso}: the M1 table is missing, fleet_risk must have run: {f}")
    return pd.read_parquet(p), pd.read_parquet(m)


def read_non_operating(iso: str, root: Path | None = None) -> pd.DataFrame:
    """The inventory of units that are not operating, as M1 wrote it (`fleet_risk_non_operating`)."""
    f = m1_data_dir(iso, root) / f"{m1c.TABLE_NON_OPERATING}_{iso}.parquet"
    if not f.is_file():
        raise SupplyGapError(
            f"{iso}: the M1 inventory of non-operating units is missing, fleet_risk must have run: {f}"
        )
    return pd.read_parquet(f)


def run_country(
    iso: str,
    *,
    cfg: SupplyGapConfig,
    polygons: gpd.GeoDataFrame,
    forcing: pd.DataFrame,
    gamma: float | None,
    wind: WindPixelInputs | None,
    pvout_path: Path | None,
    root: Path | None = None,
    potential: pd.DataFrame | None = None,
    hydro_reference: pd.DataFrame | None = None,
    official_demand: pd.DataFrame | None = None,
) -> SupplyGapSummary:
    """M2 for one country from the tables of M1 and the inputs of the planned units. No acquisition, no network, no write outside `outputs/<ISO>/supply_gap/`.
    The regional potential of F5, the hydro conversion source and the official demand are optional: absent, the coverage of the gap, the hydro energy and the
    national context are reported as not available (DEC-127), never filled."""
    plants, pm = read_m1(iso, root)
    op_units, op_members = operating_units(plants, pm)
    pl_units, pl_members = planned_units(
        read_non_operating(iso, root), polygons, forcing, gamma=gamma, wind=wind
    )
    units = pd.concat([op_units, pl_units], ignore_index=True)
    members = pd.concat([op_members, pl_members], ignore_index=True)
    cf = reference_cf(units[units["eligible"].astype(bool)], pvout_path=pvout_path, wind=wind)
    return build_supply_gap(
        iso,
        units=units,
        members=members,
        cf_ref=cf,
        cfg=cfg,
        potential=potential,
        hydro_reference=hydro_reference,
        official_demand=official_demand,
        root=root,
        provenance={"pvout_layer": None if pvout_path is None else Path(pvout_path).name},
    )
