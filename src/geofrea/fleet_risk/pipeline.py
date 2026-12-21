"""M1 (`fleet_risk`) for one country: three components, hydro, solar and wind, evaluated separately (M-M1-01 to M-M1-08, M-F7-14; DEC-121 to DEC-125).

Inputs: the canonical GEM table (`gem_canonical_v2`), the GADM level-1 polygons, and per component its own sensitivity input: `delta_dis` of `hydrology_forcing`
with HydroRIVERS and HydroBASINS (hydro), `delta_rsds` and `dT` of the F4 forcing (solar), the F5 wind kernel at the pixel of each plant with `dT` and
`delta_wind` of the F4 forcing (wind). Output: Parquet tables with a `technology` column and one JSON of the H1 and H2 statistics under
`outputs/<ISO>/fleet_risk/data/`. `S_i` is a sensitivity of its own component and `exposure_capacity_mw` is the capacity under a negative signal; nothing here is
a generation in MW or MWh, no generation is read and no table, indicator or decision combines two components. The main population is the units with
status `operating` and exact coordinates; every other unit is counted, set aside or inventoried, never estimated.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.core import paths as core_paths
from geofrea.core.tables import write_table

from .association import APPROXIMATE, EXACT, RELIABLE, UNASSOCIATED, classify
from .atmospheric import WindPixelInputs
from .contracts import (
    ALL_TYPES,
    COMPONENT_EVALUABLE,
    COMPONENT_NOT_EVALUABLE,
    INDICATORS,
    NOT_APPLICABLE,
    PHASE,
    SCHEMA_VERSION,
    TABLE_COMPONENTS,
    TABLE_COUNTRY,
    TABLE_COVERAGE,
    TABLE_EXCLUDED,
    TABLE_INTERVAL,
    TABLE_MEMBERS,
    TABLE_NON_OPERATING,
    TABLE_PLANTS,
    TABLE_REGIONS,
    TECH_HYDRO,
    TECH_SOLAR,
    TECH_WIND,
    TECHNOLOGIES,
    ComponentRow,
    CountryRow,
    CoverageRow,
    ExcludedUnitRow,
    IntervalRow,
    NonOperatingRow,
    PlantMemberRow,
    PlantRow,
    RegionRow,
)
from .hydro_metrics import (
    cancellation_index,
    exposure,
    exposure_interval,
    sensitivity,
    weighted_index,
)
from .hypotheses import H1Rule, H2Rule, evaluate_h1, evaluate_h2
from .plants import UnitsLoad, split_units
from .regions import assign_regions
from .sampling import KEY, assign_cells, atmospheric_members, plant_cell_ids, plant_members
from .spatial import BASIN_ID, CRS_M, association_inputs

UNKNOWN_REGION = "unknown"
ELIGIBLE = "eligible"
# eligibility reasons (the coverage classes); `no_coordinates` is counted from the load, it has no plant row
NO_COORDINATES = "no_coordinates"
NOT_EXACT = "coordinates_not_exact"
NO_SENSITIVITY = "no_defined_sensitivity"
NO_LIMIT = "no_registered_association_limit"
NO_PLANTS = "no_operating_plants"
NO_ELIGIBLE = "no_eligible_plants"
NO_HYDROLOGY = "no_hydrology_forcing"
NO_ATMOSPHERE = "no_atmospheric_forcing"
NO_PARAMETER = "no_parameter_for_the_component"
CLASSES = {
    TECH_HYDRO: (
        ELIGIBLE,
        "association_approximate",
        "association_unassociated",
        NO_SENSITIVITY,
        NO_LIMIT,
        NO_HYDROLOGY,
        NO_COORDINATES,
    ),
    TECH_SOLAR: (ELIGIBLE, NOT_EXACT, NO_SENSITIVITY, NO_ATMOSPHERE, NO_PARAMETER, NO_COORDINATES),
    TECH_WIND: (ELIGIBLE, NOT_EXACT, NO_SENSITIVITY, NO_ATMOSPHERE, NO_PARAMETER, NO_COORDINATES),
}


class FleetRiskError(ValueError):
    """The inputs cannot give the tables (nothing is filled or estimated)."""


@dataclass(frozen=True)
class AtmosphereInputs:
    """Inputs of the solar and wind components: the F4 `forcing.parquet` of the country, `gamma` (M-F5-02) and the wind pixel inputs; each is optional and
    a component whose input is missing is `not_evaluable` with the reason."""

    forcing: pd.DataFrame
    gamma: float | None = None
    wind: WindPixelInputs | None = None


class ComponentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    technology: str
    status: str
    reason: str | None
    n_operating: int
    n_eligible: int
    capacity_eligible_share: float
    h1_decision: str
    h2_decision: str


class FleetRiskSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    components: list[ComponentSummary]
    fleet_risk: Path


def data_dir(iso: str, root: Path | None = None) -> Path:
    return core_paths.output_dir(iso, PHASE, "data", outputs=root or core_paths.outputs_dir())


def _ids(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype("Int64")


def classify_plants(
    plants: pd.DataFrame,
    reaches: gpd.GeoDataFrame,
    basins: gpd.GeoDataFrame,
    *,
    max_distance_m: float,
    candidate_radius_m: float | None,
) -> pd.DataFrame:
    """`plants` with the spatial columns and the association class."""
    sp = association_inputs(
        plants,
        reaches,
        basins,
        max_distance_m=max_distance_m,
        candidate_radius_m=candidate_radius_m,
    )
    out = plants.merge(
        sp[
            [
                "gem_unit_id",
                "dist_nearest_m",
                "n_basins_within_limit",
                "n_basins_candidate",
                "basin_id",
            ]
        ],
        on="gem_unit_id",
        how="left",
    )
    out["association"] = classify(out, max_distance_m).to_numpy()
    out["basin_id"] = _ids(out["basin_id"])
    return out


def candidate_basin(
    plants: pd.DataFrame, basins: gpd.GeoDataFrame, candidate_radius_m: float | None
) -> pd.Series:
    """Basin id of the candidate area of a plant when the area falls in exactly one basin (NaN otherwise)."""
    res = pd.Series(pd.NA, index=plants["gem_unit_id"], dtype="Int64")
    if candidate_radius_m is None or plants.empty:
        return res
    pts = gpd.GeoDataFrame(
        plants[["gem_unit_id"]], geometry=gpd.points_from_xy(plants["lon"], plants["lat"]), crs=4326
    ).to_crs(CRS_M)
    pts["geometry"] = pts.buffer(candidate_radius_m)
    hit = gpd.sjoin(
        pts, basins.to_crs(CRS_M)[[BASIN_ID, "geometry"]], how="inner", predicate="intersects"
    )
    g = hit.groupby("gem_unit_id")[BASIN_ID].agg(["nunique", "min"])
    one = g[g["nunique"] == 1]["min"]
    res.loc[one.index] = one.astype("int64").to_numpy()
    return res


def member_values(plants: pd.DataFrame, members: pd.DataFrame, technology: str) -> pd.DataFrame:
    """Long plant x member table with `s` and `exposure_capacity_mw`. Hydro: `s = delta_dis - 1` where the cell is ok; solar and wind arrive with `s`."""
    m = members.merge(plants[["gem_unit_id", "capacity_mw"]], on="gem_unit_id", how="left")
    if technology == TECH_HYDRO:
        m["s"] = np.nan
        ok = m["delta_dis"].notna()
        m.loc[ok, "s"] = sensitivity(m.loc[ok, "delta_dis"].to_numpy())
    ok = m["s"].notna()
    m["exposure_capacity_mw"] = np.where(
        ok, exposure(m["capacity_mw"].to_numpy(), m["s"].to_numpy()), np.nan
    )
    for c in PlantMemberRow.model_fields:
        if c not in m.columns:
            m[c] = np.nan
    m["technology"] = technology
    return m.drop(columns="capacity_mw")[list(PlantMemberRow.model_fields)]


def aggregate_regions(
    iso: str, technology: str, plants: pd.DataFrame, mv: pd.DataFrame
) -> pd.DataFrame:
    """Region x member x typology (and `all`) over the eligible plants with a defined S."""
    rel = plants[plants["eligible"]]
    j = mv.merge(
        rel[["gem_unit_id", "region", "hydro_typology", "capacity_mw"]],
        on="gem_unit_id",
        how="inner",
    )
    j = j[j["s"].notna()]
    j["region"] = j["region"].fillna(UNKNOWN_REGION)
    j["hydro_typology"] = j["hydro_typology"].fillna(ALL_TYPES)
    allrows = j.assign(hydro_typology=ALL_TYPES)
    j = pd.concat([j, allrows], ignore_index=True) if technology == TECH_HYDRO else allrows
    rows = []
    for (region, typ, ghm, gcm, ssp), g in j.groupby(["region", "hydro_typology", *KEY]):
        rows.append(
            {
                "country": iso,
                "technology": technology,
                "region": region,
                "ghm": ghm,
                "gcm": gcm,
                "ssp": ssp,
                "hydro_typology": typ,
                "n_plants": len(g),
                "capacity_mw": float(g["capacity_mw"].sum()),
                "s_region": weighted_index(g["capacity_mw"].to_numpy(), g["s"].to_numpy()),
                "exposure_capacity_mw": float(g["exposure_capacity_mw"].sum()),
            }
        )
    return pd.DataFrame(rows, columns=list(RegionRow.model_fields))


def aggregate_country(
    iso: str, technology: str, plants: pd.DataFrame, mv: pd.DataFrame
) -> pd.DataFrame:
    rel = plants[plants["eligible"]]
    j = mv.merge(rel[["gem_unit_id", "region", "capacity_mw"]], on="gem_unit_id", how="inner")
    j = j[j["s"].notna()]
    j["region"] = j["region"].fillna(UNKNOWN_REGION)
    rows = []
    for (ghm, gcm, ssp), g in j.groupby(KEY):
        p, s, r = g["capacity_mw"].to_numpy(), g["s"].to_numpy(), g["region"].to_numpy()
        rows.append(
            {
                "country": iso,
                "technology": technology,
                "ghm": ghm,
                "gcm": gcm,
                "ssp": ssp,
                "n_plants": len(g),
                "capacity_mw": float(p.sum()),
                "s_country": weighted_index(p, s),
                "capacity_negative_mw": float(p[s < 0].sum()),
                "exposure_capacity_mw": float(g["exposure_capacity_mw"].sum()),
                "n_regions": int(pd.Series(r).nunique()),
                "cancellation_index": cancellation_index(p, s, r),
            }
        )
    return pd.DataFrame(rows, columns=list(CountryRow.model_fields))


def approximate_interval(
    iso: str,
    plants: pd.DataFrame,
    hydrology: pd.DataFrame,
    basins: gpd.GeoDataFrame,
) -> pd.DataFrame:
    """Interval of the exposure of the `approximate` plants whose candidate area is one basin: each takes the lowest and highest S of the valid cells inside it."""
    ap = plants[plants["association"].eq(APPROXIMATE) & plants["candidate_basin_id"].notna()]
    rows = []
    if ap.empty:
        return pd.DataFrame(rows, columns=list(IntervalRow.model_fields))
    cells = hydrology[["lat", "lon"]].drop_duplicates()
    cg = gpd.GeoDataFrame(
        cells, geometry=gpd.points_from_xy(cells["lon"], cells["lat"]), crs=4326
    ).to_crs(CRS_M)
    need = basins.to_crs(CRS_M)
    need = need[need[BASIN_ID].isin(ap["candidate_basin_id"].dropna().astype("int64"))][
        [BASIN_ID, "geometry"]
    ]
    inb = gpd.sjoin(cg, need, how="inner", predicate="intersects")[["lat", "lon", BASIN_ID]]
    h = hydrology[hydrology["flag"].eq("ok")][[*KEY, "lat", "lon", "delta_dis"]].merge(
        inb, on=["lat", "lon"]
    )
    h["s"] = sensitivity(h["delta_dis"].to_numpy())
    rng = h.groupby([*KEY, BASIN_ID])["s"].agg(s_low="min", s_high="max").reset_index()
    pl = ap[["gem_unit_id", "capacity_mw", "candidate_basin_id"]].copy()
    pl["candidate_basin_id"] = pl["candidate_basin_id"].astype("int64")
    j = pl.merge(rng, left_on="candidate_basin_id", right_on=BASIN_ID)
    for (ghm, gcm, ssp), g in j.groupby(KEY):
        lo, hi = exposure_interval(
            g["capacity_mw"].to_numpy(), g["s_low"].to_numpy(), g["s_high"].to_numpy()
        )
        rows.append(
            {
                "country": iso,
                "ghm": ghm,
                "gcm": gcm,
                "ssp": ssp,
                "n_plants": len(g),
                "capacity_mw": float(g["capacity_mw"].sum()),
                "exposure_low_capacity_mw": lo,
                "exposure_high_capacity_mw": hi,
            }
        )
    return pd.DataFrame(rows, columns=list(IntervalRow.model_fields))


def hypotheses(
    plants: pd.DataFrame, mv: pd.DataFrame, h1: H1Rule | None, h2: H2Rule | None
) -> dict:
    """H1 and H2 on the eligible plants of one component, over the combinations (rows) and plants (columns). The prevalence of the robustly negative plants among
    the eligible ones is reported as a descriptive statistic and takes no part in any decision (DEC-123)."""
    rel = plants[plants["eligible"]]
    wide = mv[mv["gem_unit_id"].isin(rel["gem_unit_id"])].pivot(
        index=KEY, columns="gem_unit_id", values="s"
    )
    keep = rel.set_index("gem_unit_id").reindex(wide.columns)
    s = wide.to_numpy()
    p = keep["capacity_mw"].to_numpy()
    has_region = (
        keep["region"].notna().to_numpy()
    )  # H1 uses only plants with a region: an unassigned plant is not a region
    region = keep["region"].fillna(UNKNOWN_REGION).to_numpy()
    if s.size == 0:
        return {
            "h1": {"decision": COMPONENT_NOT_EVALUABLE, "reason": NO_ELIGIBLE},
            "h2": {"decision": COMPONENT_NOT_EVALUABLE, "reason": NO_ELIGIBLE},
        }

    def clean(d: dict) -> dict:
        out = {}
        for k, v in d.items():
            if isinstance(v, np.ndarray):
                out[k] = v.tolist()
            elif isinstance(v, dict):
                out[k] = {str(a): b for a, b in v.items()}
            else:
                out[k] = v
        return out

    h2_out = clean(evaluate_h2(p, s, region, h2))
    h2_out["n_eligible"] = len(p)
    h2_out["prevalence_robust_negative"] = float(h2_out["n_robust_negative"] / len(p))
    return {
        "combinations": [list(map(str, i)) for i in wide.index],
        "h1": {
            **(
                clean(
                    evaluate_h1(
                        p[has_region],
                        s[:, has_region],
                        region[has_region],
                        h1,
                        total_capacity=float(p.sum()),
                    )
                )
                if has_region.any()
                else {"decision": COMPONENT_NOT_EVALUABLE, "reason": "no plant with a region"}
            ),
            "n_eligible_without_region": int((~has_region).sum()),
            "capacity_share_without_region": float(p[~has_region].sum() / p.sum()),
        },
        "h2": h2_out,
    }


def _coverage(iso: str, technology: str, plants: pd.DataFrame, load: UnitsLoad) -> pd.DataFrame:
    """Operating units by coverage class, by number and by capacity; every class of the component is a row, empty ones included."""
    by = (
        plants.groupby("eligibility").agg(
            n=("capacity_mw", "size"), capacity_mw=("capacity_mw", "sum")
        )
        if len(plants)
        else pd.DataFrame(columns=["n", "capacity_mw"])
    )
    rows = []
    n_total, cap_total = load.n_operating, load.capacity_operating_mw
    for cls in CLASSES[technology]:
        if cls == NO_COORDINATES:
            n, cap = load.dropped_no_coordinates, load.capacity_no_coordinates_mw
        else:
            n, cap = (
                (int(by.loc[cls, "n"]), float(by.loc[cls, "capacity_mw"]))
                if cls in by.index
                else (0, 0.0)
            )
        rows.append(
            {
                "country": iso,
                "technology": technology,
                "coverage_class": cls,
                "n": n,
                "capacity_mw": cap,
                "n_total": n_total,
                "capacity_total_mw": cap_total,
                "share_n": n / n_total if n_total else 0.0,
                "share_capacity": cap / cap_total if cap_total else 0.0,
            }
        )
    return pd.DataFrame(rows, columns=list(CoverageRow.model_fields))


@dataclass
class _Component:
    technology: str
    plants: pd.DataFrame
    members: pd.DataFrame
    regions: pd.DataFrame
    country: pd.DataFrame
    interval: pd.DataFrame
    coverage: pd.DataFrame
    excluded: pd.DataFrame
    non_operating: pd.DataFrame
    status: str
    reason: str | None
    load: UnitsLoad
    hyp: dict
    extra: dict


def _with_regions(
    plants: pd.DataFrame, region_polygons: gpd.GeoDataFrame | None, synthetic: bool
) -> pd.DataFrame:
    if plants.empty:
        return plants.assign(region_gid=None, region_status=None, region_gem=None)
    if region_polygons is not None:
        return assign_regions(plants, region_polygons)
    # Test and synthetic worlds only, never reached by `run_country`: the GEM label stands in for the region, and the status says so.
    out = plants.copy()
    out["region_gem"], out["region_gid"], out["region_status"] = out["region"], None, "gem_label"
    return out


def _finish(
    iso: str,
    technology: str,
    plants: pd.DataFrame,
    members: pd.DataFrame,
    split,
    h1: H1Rule | None,
    h2: H2Rule | None,
    status_reason: str | None,
    extra: dict,
    interval: pd.DataFrame | None = None,
) -> _Component:
    """Common tail of a component: the eligibility of every plant, the aggregates, the coverage and H1 / H2."""
    plants = plants.copy()
    if len(plants) == 0:
        plants["eligible"], plants["eligibility"] = pd.Series(dtype=bool), pd.Series(dtype=object)
    mv = (
        member_values(plants, members, technology)
        if len(members)
        else pd.DataFrame(columns=list(PlantMemberRow.model_fields))
    )
    has_s = set(mv.loc[mv["s"].notna(), "gem_unit_id"]) if len(mv) else set()
    if status_reason is None:
        base_ok = plants["eligibility"].eq(ELIGIBLE)
        plants.loc[base_ok & ~plants["gem_unit_id"].isin(has_s), "eligibility"] = NO_SENSITIVITY
    plants["eligible"] = plants["eligibility"].eq(ELIGIBLE)
    reason = status_reason
    if reason is None and not plants["eligible"].any():
        reason = NO_ELIGIBLE
    regions = (
        aggregate_regions(iso, technology, plants, mv)
        if len(mv) and status_reason is None
        else pd.DataFrame(columns=list(RegionRow.model_fields))
    )
    country = (
        aggregate_country(iso, technology, plants, mv)
        if len(mv) and status_reason is None
        else pd.DataFrame(columns=list(CountryRow.model_fields))
    )
    hyp = (
        hypotheses(plants, mv, h1, h2)
        if reason is None
        else {
            "h1": {"decision": COMPONENT_NOT_EVALUABLE, "reason": reason},
            "h2": {"decision": COMPONENT_NOT_EVALUABLE, "reason": reason},
        }
    )
    return _Component(
        technology=technology,
        plants=plants,
        members=mv,
        regions=regions,
        country=country,
        interval=interval
        if interval is not None
        else pd.DataFrame(columns=list(IntervalRow.model_fields)),
        coverage=_coverage(iso, technology, plants, split.load),
        excluded=split.excluded,
        non_operating=split.non_operating,
        status=COMPONENT_NOT_EVALUABLE if reason else COMPONENT_EVALUABLE,
        reason=reason,
        load=split.load,
        hyp=hyp,
        extra=extra,
    )


def _plant_columns(plants: pd.DataFrame) -> pd.DataFrame:
    out = plants.copy()
    for c in PlantRow.model_fields:
        if c not in out.columns:
            out[c] = None
    return out


def _hydro_component(
    iso,
    units,
    country_name,
    hydrology,
    reaches,
    basins,
    max_distance_m,
    candidate_radius_m,
    h1,
    h2,
    region_polygons,
    synthetic,
) -> _Component:
    split = split_units(units, iso, country_name, TECH_HYDRO)
    extra = {"max_distance_m": max_distance_m, "candidate_radius_m": candidate_radius_m}
    plants = _with_regions(split.plants, region_polygons, synthetic)
    plants["technology"] = TECH_HYDRO
    if plants.empty:
        return _finish(
            iso,
            TECH_HYDRO,
            plants,
            pd.DataFrame(columns=list(PlantMemberRow.model_fields)),
            split,
            h1,
            h2,
            NO_PLANTS,
            extra,
        )
    missing = [
        n
        for n, v in (("hydrology", hydrology), ("reaches", reaches), ("basins", basins))
        if v is None
    ]
    if max_distance_m is None or missing:
        plants["association"], plants["eligibility"] = "not_assessed", NO_LIMIT
        reason = NO_LIMIT if max_distance_m is None else NO_HYDROLOGY
        if reason != NO_LIMIT:
            plants["eligibility"] = reason
        return _finish(
            iso,
            TECH_HYDRO,
            plants,
            pd.DataFrame(columns=list(PlantMemberRow.model_fields)),
            split,
            h1,
            h2,
            reason,
            extra,
        )
    plants = classify_plants(
        plants,
        reaches,
        basins,
        max_distance_m=max_distance_m,
        candidate_radius_m=candidate_radius_m,
    )
    cb = candidate_basin(plants[plants["association"].eq(APPROXIMATE)], basins, candidate_radius_m)
    plants["candidate_basin_id"] = plants["gem_unit_id"].map(cb).astype("Int64")
    plants["eligibility"] = plants["association"].map(
        {
            RELIABLE: ELIGIBLE,
            APPROXIMATE: "association_approximate",
            UNASSOCIATED: "association_unassociated",
        }
    )
    plants = assign_cells(plants, hydrology)
    members = plant_members(plants, hydrology)
    interval = approximate_interval(iso, plants, hydrology, basins)
    return _finish(iso, TECH_HYDRO, plants, members, split, h1, h2, None, extra, interval)


def _atmospheric_component(
    iso, technology, units, country_name, atmosphere, h1, h2, region_polygons, synthetic
) -> _Component:
    split = split_units(units, iso, country_name, technology)
    plants = _with_regions(split.plants, region_polygons, synthetic)
    plants["technology"] = technology
    plants["association"] = NOT_APPLICABLE
    extra: dict = {}
    empty = pd.DataFrame(columns=list(PlantMemberRow.model_fields))
    if plants.empty:
        return _finish(iso, technology, plants, empty, split, h1, h2, NO_PLANTS, extra)
    exact = plants["location_accuracy"].eq(EXACT)
    plants["eligibility"] = np.where(exact, ELIGIBLE, NOT_EXACT)
    plants["cell_id"] = pd.array(
        plant_cell_ids(plants["lat"].to_numpy(), plants["lon"].to_numpy()), dtype="Int64"
    )
    plants.loc[plants["cell_id"].eq(-1), "cell_id"] = pd.NA
    reason = None
    if atmosphere is None or atmosphere.forcing is None:
        reason = NO_ATMOSPHERE
    elif (
        technology == TECH_SOLAR
        and atmosphere.gamma is None
        or technology == TECH_WIND
        and atmosphere.wind is None
    ):
        reason = NO_PARAMETER
    if reason is not None:
        plants["eligibility"] = np.where(exact, reason, NOT_EXACT)
        return _finish(iso, technology, plants, empty, split, h1, h2, reason, extra)
    base = plants[exact].assign(cell_id=lambda d: d["cell_id"].fillna(-1).astype("int64"))
    members = (
        atmospheric_members(
            base, atmosphere.forcing, technology, gamma=atmosphere.gamma, wind=atmosphere.wind
        )
        if len(base)
        else empty
    )
    return _finish(iso, technology, plants, members, split, h1, h2, None, extra)


def build_fleet_risk(
    iso: str,
    *,
    units: pd.DataFrame,
    country_name: str,
    hydrology: pd.DataFrame | None = None,
    reaches: gpd.GeoDataFrame | None = None,
    basins: gpd.GeoDataFrame | None = None,
    max_distance_m: float | None = None,
    candidate_radius_m: float | None = None,
    h1_rule: H1Rule | None = None,
    h2_rule: H2Rule | None = None,
    root: Path | None = None,
    region_polygons: gpd.GeoDataFrame | None = None,
    synthetic_gem_label_regions: bool = False,
    atmosphere: AtmosphereInputs | None = None,
    technologies: tuple[str, ...] = TECHNOLOGIES,
) -> FleetRiskSummary:
    """Write the tables of one country, component by component. `max_distance_m` and the rules come from the pre-registered configuration; none has a default.
    Implements: M-M1-02, M-M1-06, M-M1-08, M-M1-09.
    A component whose input is absent (no association limit for the country, no atmospheric forcing, no plant, no eligible plant) is `not_evaluable` with its
    reason and keeps its data; it never stops another component. The region of a plant is the GADM unit (`region_polygons`, DEC-117);
    `synthetic_gem_label_regions` is an explicit test mode for fixtures built on GEM labels."""
    if synthetic_gem_label_regions and region_polygons is not None:
        raise FleetRiskError(
            "synthetic_gem_label_regions and region_polygons are mutually exclusive"
        )
    if region_polygons is None and not synthetic_gem_label_regions:
        raise FleetRiskError(
            f"{iso}: no GADM region polygons (DEC-117); the GEM label is never an operational region source"
        )
    comps: list[_Component] = []
    for tech in technologies:
        if tech == TECH_HYDRO:
            comps.append(
                _hydro_component(
                    iso,
                    units,
                    country_name,
                    hydrology,
                    reaches,
                    basins,
                    max_distance_m,
                    candidate_radius_m,
                    h1_rule,
                    h2_rule,
                    region_polygons,
                    synthetic_gem_label_regions,
                )
            )
        else:
            comps.append(
                _atmospheric_component(
                    iso,
                    tech,
                    units,
                    country_name,
                    atmosphere,
                    h1_rule,
                    h2_rule,
                    region_polygons,
                    synthetic_gem_label_regions,
                )
            )
    out_dir = data_dir(iso, root)

    def cat(attr: str, columns: list[str]) -> pd.DataFrame:
        frames = [getattr(c, attr) for c in comps if len(getattr(c, attr))]
        return (
            pd.concat(frames, ignore_index=True)[columns]
            if frames
            else pd.DataFrame(columns=columns)
        )

    component_rows = pd.DataFrame(
        [
            {
                "country": iso,
                "technology": c.technology,
                "status": c.status,
                "reason": c.reason,
                "n_operating": c.load.n_operating,
                "capacity_operating_mw": c.load.capacity_operating_mw,
                "n_eligible": int(c.plants["eligible"].sum()) if len(c.plants) else 0,
                "capacity_eligible_mw": float(
                    c.plants.loc[c.plants["eligible"], "capacity_mw"].sum()
                )
                if len(c.plants)
                else 0.0,
                "h1_decision": str(c.hyp["h1"]["decision"]),
                "h2_decision": str(c.hyp["h2"]["decision"]),
            }
            for c in comps
        ],
        columns=list(ComponentRow.model_fields),
    )
    plants_all = (
        pd.concat([_plant_columns(c.plants) for c in comps if len(c.plants)], ignore_index=True)
        if any(len(c.plants) for c in comps)
        else pd.DataFrame(columns=list(PlantRow.model_fields))
    )
    non_operating = cat("non_operating", list(NonOperatingRow.model_fields))
    excluded = cat("excluded", list(ExcludedUnitRow.model_fields))
    for stem, df, model in (
        (TABLE_PLANTS, plants_all[list(PlantRow.model_fields)], PlantRow),
        (TABLE_MEMBERS, cat("members", list(PlantMemberRow.model_fields)), PlantMemberRow),
        (TABLE_REGIONS, cat("regions", list(RegionRow.model_fields)), RegionRow),
        (TABLE_COUNTRY, cat("country", list(CountryRow.model_fields)), CountryRow),
        (TABLE_COVERAGE, cat("coverage", list(CoverageRow.model_fields)), CoverageRow),
        (TABLE_INTERVAL, cat("interval", list(IntervalRow.model_fields)), IntervalRow),
        (TABLE_COMPONENTS, component_rows, ComponentRow),
        (TABLE_EXCLUDED, excluded, ExcludedUnitRow),
        (TABLE_NON_OPERATING, non_operating, NonOperatingRow),
    ):
        write_table(
            df, out_dir / f"{stem}_{iso}.parquet", schema_version=SCHEMA_VERSION, row_model=model
        )
    (out_dir / f"fleet_risk_hypotheses_{iso}.json").write_text(
        json.dumps(
            {
                "country": iso,
                "schema_version": SCHEMA_VERSION,
                "components": {
                    c.technology: {
                        "indicator": INDICATORS[c.technology],
                        "status": c.status,
                        "reason": c.reason,
                        "units_load": c.load.model_dump(),
                        **c.extra,
                        **c.hyp,
                    }
                    for c in comps
                },
            },
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    summaries = []
    for c in comps:
        n_el = int(c.plants["eligible"].sum()) if len(c.plants) else 0
        cap_el = (
            float(c.plants.loc[c.plants["eligible"], "capacity_mw"].sum()) if len(c.plants) else 0.0
        )
        summaries.append(
            ComponentSummary(
                technology=c.technology,
                status=c.status,
                reason=c.reason,
                n_operating=c.load.n_operating,
                n_eligible=n_el,
                capacity_eligible_share=cap_el / c.load.capacity_operating_mw
                if c.load.capacity_operating_mw
                else 0.0,
                h1_decision=str(c.hyp["h1"]["decision"]),
                h2_decision=str(c.hyp["h2"]["decision"]),
            )
        )
    return FleetRiskSummary(
        country_code=iso,
        components=summaries,
        fleet_risk=out_dir / f"{TABLE_COUNTRY}_{iso}.parquet",
    )
