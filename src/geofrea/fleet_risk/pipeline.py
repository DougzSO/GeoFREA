"""M1 (`fleet_risk`) for one country: hydro plants x `delta_dis` members -> dimensionless, capacity-based indicators (M-M1-01 to M-M1-07, M-F7-14).

Inputs: the canonical GEM table, the `hydrology_forcing` table of the country, HydroRIVERS reaches and HydroBASINS basins. Output: five Parquet tables and a
JSON of the H1 and H2 statistics under `outputs/<ISO>/fleet_risk/data/`. `S_i = delta_dis_i - 1` is a hydrological sensitivity; `exposure_capacity_mw` is the
capacity under a discharge reduction. Nothing here is a generation in MW or MWh, and no generation is read. The main result uses the plants with a
`reliable` association only; the others are counted and, for the `approximate` ones, reported as an interval (M-M1-07).
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.core import paths as core_paths
from geofrea.core.tables import write_table

from .association import APPROXIMATE, RELIABLE, UNASSOCIATED, classify, coverage
from .contracts import (
    ALL_TYPES,
    PHASE,
    SCHEMA_VERSION,
    TABLE_COUNTRY,
    TABLE_COVERAGE,
    TABLE_INTERVAL,
    TABLE_MEMBERS,
    TABLE_PLANTS,
    TABLE_REGIONS,
    CountryRow,
    CoverageRow,
    IntervalRow,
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
from .plants import load_hydro_plants
from .regions import assign_regions
from .sampling import KEY, assign_cells, plant_members
from .spatial import BASIN_ID, CRS_M, association_inputs

UNKNOWN_REGION = "unknown"


class FleetRiskError(ValueError):
    """The inputs cannot give the tables (nothing is filled or estimated)."""


class FleetRiskSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_plants: int
    n_reliable: int
    n_approximate: int
    n_unassociated: int
    capacity_reliable_share: float
    max_distance_m: float
    h1_decision: str
    h2_decision: str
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


def member_values(plants: pd.DataFrame, members: pd.DataFrame) -> pd.DataFrame:
    """Long plant x member table with `s` and `exposure_capacity_mw` (`delta_dis` only where its cell is ok)."""
    m = members.merge(plants[["gem_unit_id", "capacity_mw"]], on="gem_unit_id", how="left")
    m["s"] = np.nan
    ok = m["delta_dis"].notna()
    m.loc[ok, "s"] = sensitivity(m.loc[ok, "delta_dis"].to_numpy())
    m["exposure_capacity_mw"] = np.where(
        ok, exposure(m["capacity_mw"].to_numpy(), m["s"].to_numpy()), np.nan
    )
    return m.drop(columns="capacity_mw")


def aggregate_regions(plants: pd.DataFrame, mv: pd.DataFrame) -> pd.DataFrame:
    """Region x member x typology (and `all`) over the `reliable` plants with a defined S."""
    rel = plants[plants["association"].eq(RELIABLE)]
    j = mv.merge(
        rel[["gem_unit_id", "region", "hydro_typology", "capacity_mw"]],
        on="gem_unit_id",
        how="inner",
    )
    j = j[j["s"].notna()]
    j["region"] = j["region"].fillna(UNKNOWN_REGION)
    allrows = j.assign(hydro_typology=ALL_TYPES)
    j = pd.concat([j, allrows], ignore_index=True)
    rows = []
    for (country, region, typ, ghm, gcm, ssp), g in j.groupby(
        ["country", "region", "hydro_typology", *KEY]
    ):
        rows.append(
            {
                "country": country,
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
    cols = list(RegionRow.model_fields)
    return pd.DataFrame(rows, columns=cols)


def aggregate_country(iso: str, plants: pd.DataFrame, mv: pd.DataFrame) -> pd.DataFrame:
    rel = plants[plants["association"].eq(RELIABLE)]
    j = mv.merge(rel[["gem_unit_id", "region", "capacity_mw"]], on="gem_unit_id", how="inner")
    j = j[j["s"].notna()]
    j["region"] = j["region"].fillna(UNKNOWN_REGION)
    rows = []
    for (ghm, gcm, ssp), g in j.groupby(KEY):
        p, s, r = g["capacity_mw"].to_numpy(), g["s"].to_numpy(), g["region"].to_numpy()
        rows.append(
            {
                "country": iso,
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
    """H1 and H2 on the reliable plants of a country, over the combinations (rows) and plants (columns); a plant needs a defined S in every combination."""
    rel = plants[plants["association"].eq(RELIABLE)]
    wide = mv[mv["gem_unit_id"].isin(rel["gem_unit_id"])].pivot(
        index=KEY, columns="gem_unit_id", values="s"
    )
    keep = rel.set_index("gem_unit_id").reindex(wide.columns)
    s = wide.to_numpy()
    p = keep["capacity_mw"].to_numpy()
    has_region = keep["region"].notna().to_numpy()  # H1 uses only plants with a region: an unassigned plant is not a region
    region = keep["region"].fillna(UNKNOWN_REGION).to_numpy()
    if s.size == 0:
        return {
            "h1": {"decision": "not_supported", "reason": "no reliable plant"},
            "h2": {"decision": "not_supported", "reason": "no reliable plant"},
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
                else {"decision": "not_evaluable", "reason": "no plant with a region"}
            ),
            "n_reliable_without_region": int((~has_region).sum()),
            "capacity_share_without_region": float(p[~has_region].sum() / p.sum()),
        },
        "h2": clean(evaluate_h2(p, s, region, h2)),
    }


def build_fleet_risk(
    iso: str,
    *,
    units: pd.DataFrame,
    country_name: str,
    hydrology: pd.DataFrame,
    reaches: gpd.GeoDataFrame,
    basins: gpd.GeoDataFrame,
    max_distance_m: float,
    candidate_radius_m: float | None,
    h1_rule: H1Rule | None = None,
    h2_rule: H2Rule | None = None,
    root: Path | None = None,
    region_polygons: gpd.GeoDataFrame | None = None,
    synthetic_gem_label_regions: bool = False,
) -> FleetRiskSummary:
    """Write the tables of one country. `max_distance_m` and the rules come from the pre-registered configuration; none has a default value.
    The region of a plant is the GADM unit (`region_polygons`, DEC-117). `synthetic_gem_label_regions` is an explicit test mode for fixtures built on GEM labels."""
    plants, load = load_hydro_plants(units, iso, country_name)
    if plants.empty:
        raise FleetRiskError(f"{iso}: no hydro plant after the filters ({load.model_dump()})")
    if synthetic_gem_label_regions and region_polygons is not None:
        raise FleetRiskError("synthetic_gem_label_regions and region_polygons are mutually exclusive")
    if region_polygons is not None:
        plants = assign_regions(plants, region_polygons)
    elif synthetic_gem_label_regions:
        # Test and synthetic worlds only, never reached by `run_country`: the GEM label stands in for the region, and the status says so.
        plants["region_gem"], plants["region_gid"] = plants["region"], None
        plants["region_status"] = "gem_label"
    else:
        raise FleetRiskError(
            f"{iso}: no GADM region polygons (DEC-117); the GEM label is never an operational region source"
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
    plants = assign_cells(plants, hydrology)
    members = plant_members(plants, hydrology)
    mv = member_values(plants, members)
    regions = aggregate_regions(plants, mv)
    country = aggregate_country(iso, plants, mv)
    interval = approximate_interval(iso, plants, hydrology, basins)
    cov = coverage(plants, plants["association"], by="country").rename(
        columns={"_class": "association"}
    )
    cov = cov.rename(columns={"country": "country"})
    out_dir = data_dir(iso, root)
    for stem, df, model in (
        (TABLE_PLANTS, plants[list(PlantRow.model_fields)], PlantRow),
        (TABLE_MEMBERS, mv[list(PlantMemberRow.model_fields)], PlantMemberRow),
        (TABLE_REGIONS, regions, RegionRow),
        (TABLE_COUNTRY, country, CountryRow),
        (
            TABLE_COVERAGE,
            cov.rename(columns={"n": "n", "capacity_mw": "capacity_mw", "n_total": "n_total"})[
                list(CoverageRow.model_fields)
            ],
            CoverageRow,
        ),
        (TABLE_INTERVAL, interval, IntervalRow),
    ):
        write_table(
            df, out_dir / f"{stem}_{iso}.parquet", schema_version=SCHEMA_VERSION, row_model=model
        )
    hyp = hypotheses(plants, mv, h1_rule, h2_rule)
    (out_dir / f"fleet_risk_hypotheses_{iso}.json").write_text(
        json.dumps(
            {
                "country": iso,
                "max_distance_m": max_distance_m,
                "candidate_radius_m": candidate_radius_m,
                "plants_load": load.model_dump(),
                **hyp,
            },
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    n = plants["association"].value_counts()
    rel_cap = (
        plants.loc[plants["association"].eq(RELIABLE), "capacity_mw"].sum()
        / plants["capacity_mw"].sum()
    )
    return FleetRiskSummary(
        country_code=iso,
        n_plants=len(plants),
        n_reliable=int(n.get(RELIABLE, 0)),
        n_approximate=int(n.get(APPROXIMATE, 0)),
        n_unassociated=int(n.get(UNASSOCIATED, 0)),
        capacity_reliable_share=float(rel_cap),
        max_distance_m=max_distance_m,
        h1_decision=str(hyp["h1"]["decision"]),
        h2_decision=str(hyp["h2"]["decision"]),
        fleet_risk=out_dir / f"{TABLE_COUNTRY}_{iso}.parquet",
    )
