"""Adapters of M3: read the tables of F5, F6, M1 and M2 and prepare the candidate atoms, the regional assignment, the climate support and the fleet overlap.

Nothing in F3 to F6, M1 or M2 is changed: M3 imports their functions and reads their outputs (DEC-131). The GEM tables are never read directly: the units come
from the contractual outputs of M1 (`fleet_risk_plants`, `fleet_risk_non_operating`). Cells are assigned to a GADM level 1 region by the centre of the 0.05 degree
cell (point in polygon, the policy of M1); a cell that falls in no polygon or in polygons of different names is not assigned (D4).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name
from geofrea.fleet_risk import contracts as m1c
from geofrea.fleet_risk.pipeline import data_dir as m1_data_dir
from geofrea.fleet_risk.regions import assign_regions
from geofrea.fleet_risk.sampling import plant_cell_ids
from geofrea.land_eligibility.cells import cell_center, row_col_from_id
from geofrea.supply_gap import contracts as m2c
from geofrea.supply_gap.config import SupplyGapConfig
from geofrea.supply_gap.kernels import dedupe_units, in_scenario
from geofrea.supply_gap.pipeline import data_dir as m2_data_dir

from . import kernels as k
from .config import AdaptiveExpansionConfig
from .contracts import FLEET_SCENARIOS, LAND_CENTRAL, TECHNOLOGIES
from .pipeline import AdaptiveExpansionError, AdaptiveExpansionSummary, build_adaptive_expansion

LOG = logging.getLogger(__name__)


def _outputs(root: Path | None) -> Path:
    return root or core_paths.outputs_dir()


def read_potential(iso: str, technology: str, land: str, root: Path | None = None) -> pd.DataFrame:
    """`potential_<tech>__<land>.parquet` of F5 (`cell_id`, `member`, `P_MW`, `CF`, `E_MWh`), the gross technical potential."""
    d = core_paths.output_dir(iso, "technical_potential", "data", outputs=_outputs(root))
    f = d / scaled_name("technical_potential", f"potential_{technology}__{land}.parquet")
    if not f.is_file():
        raise AdaptiveExpansionError(
            f"{iso}: the F5 potential table is missing, technical_potential must have run: {f}"
        )
    return pd.read_parquet(f, columns=["cell_id", "member", "P_MW", "E_MWh"])


def read_lcoe(iso: str, technology: str, land: str, root: Path | None = None) -> pd.DataFrame:
    """LCOE per (cell, member): S00, and S15/S16 for the central land scenario only (F6 writes the envelope for it only)."""
    d = core_paths.output_dir(iso, "lcoe_modeling", "data", outputs=_outputs(root))
    if land == LAND_CENTRAL:
        f = d / scaled_name("lcoe_modeling", f"lcoe_summary_{technology}.parquet")
        cols = ["cell_id", "member", "lcoe_nominal", "lcoe_envelope_low", "lcoe_envelope_high"]
    else:
        f = d / scaled_name("lcoe_modeling", f"lcoe_nominal_{technology}__{land}.parquet")
        cols = ["cell_id", "member", "lcoe_nominal"]
    if not f.is_file():
        raise AdaptiveExpansionError(
            f"{iso}: the F6 LCOE table is missing, lcoe_modeling must have run: {f}"
        )
    df = pd.read_parquet(f, columns=cols)
    out = df.rename(
        columns={
            "lcoe_nominal": "lcoe_S00",
            "lcoe_envelope_low": "lcoe_S15",
            "lcoe_envelope_high": "lcoe_S16",
        }
    )
    for c in ("lcoe_S15", "lcoe_S16"):
        if c not in out.columns:
            out[c] = np.nan
    return out


def cell_table(cell_ids: np.ndarray, polygons: gpd.GeoDataFrame) -> pd.DataFrame:
    """Centre, GADM region and native climate support of each 0.05 degree cell (the cell table of D3 and D4)."""
    ids = np.unique(np.asarray(cell_ids, dtype="int64"))
    row, col = row_col_from_id(ids)
    lat, lon = cell_center(row, col)
    df = pd.DataFrame({"cell_id": ids, "lat": lat, "lon": lon})
    placed = assign_regions(
        df.assign(location_accuracy="exact", region=None),
        polygons,
    )
    df["region_gid"] = placed["region_gid"].to_numpy()
    df["assignment"] = placed["region_status"].to_numpy()
    sup = [k.native_support(a, b) for a, b in zip(df["lat"], df["lon"], strict=True)]
    df["native_ids"] = ["-".join(str(i) for i in s[0]) for s in sup]
    df["weights"] = ["-".join(f"{w:.6f}" for w in s[1]) for s in sup]
    df["status"] = [s[2] for s in sup]
    df["support_id"] = [s[3] for s in sup]
    return df


def build_atoms(
    iso: str, cfg: AdaptiveExpansionConfig, cells: pd.DataFrame, root: Path | None = None
) -> pd.DataFrame:
    """One row per (technology, land scenario, member, cell): the F5 potential joined to the F6 LCOE, with the region and the support of the cell."""
    parts = []
    info = cells.set_index("cell_id")[["lat", "lon", "region_gid", "assignment", "support_id"]]
    for tech in TECHNOLOGIES:
        for land in cfg.land_scenarios:
            pot = read_potential(iso, tech, land, root)
            lc = read_lcoe(iso, tech, land, root)
            df = pot.merge(lc, on=["cell_id", "member"], how="left", validate="one_to_one")
            df = df.rename(columns={"P_MW": "p_mw", "E_MWh": "e_mwh"})
            df["technology"], df["land_scenario"] = tech, land
            df = df.join(info, on="cell_id")
            parts.append(df)
    if not parts:
        raise AdaptiveExpansionError("no potential table was read")
    return pd.concat(parts, ignore_index=True)


def read_m2(
    iso: str, root: Path | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None]:
    """The members, regions and coverage tables of M2 as written (nothing is recomputed)."""
    d = m2_data_dir(iso, root)
    out = []
    for stem in (m2c.TABLE_MEMBERS, m2c.TABLE_REGIONS, m2c.TABLE_COVERAGE):
        f = d / f"{stem}_{iso}.parquet"
        if not f.is_file():
            if stem == m2c.TABLE_COVERAGE:
                out.append(None)
                continue
            raise AdaptiveExpansionError(
                f"{iso}: the M2 table is missing, supply_gap must have run: {f}"
            )
        out.append(pd.read_parquet(f))
    return out[0], out[1], out[2]


def _find(obj, key: str):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = _find(v, key)
            if r is not None:
                return r
    return None


def read_hydro_h5(iso: str, root: Path | None = None) -> dict:
    """Prevalence of robustly negative hydro capacity from the hypotheses file of M1 (a separate exposure metric; never summed with the energy)."""
    f = m1_data_dir(iso, root) / f"fleet_risk_hypotheses_{iso}.json"
    if not f.is_file():
        return {}
    comp = json.loads(f.read_text(encoding="utf-8")).get("components", {}).get("hydro", {})
    v = _find(comp, "prevalence_robust_negative")
    return {"prevalence_robust_negative": None if v is None else float(v)}


def fleet_overlap(
    iso: str, supply_cfg: SupplyGapConfig, scenarios: list[str], root: Path | None = None
) -> tuple[pd.DataFrame, dict]:
    """Cells that hold located solar or wind units of each nested scenario, and whether a scenario has capacity that is not located (D5).

    Units come from the M1 tables only. The audit identifies the overlap; it never subtracts MW from MWh and never assumes a point plant fills a cell.
    """
    d = m1_data_dir(iso, root)
    cols = [
        "country",
        "technology",
        "gem_unit_id",
        "status",
        "capacity_mw",
        "lat",
        "lon",
        "location_accuracy",
    ]
    plants = pd.read_parquet(d / f"{m1c.TABLE_PLANTS}_{iso}.parquet")
    non_op = pd.read_parquet(d / f"{m1c.TABLE_NON_OPERATING}_{iso}.parquet")
    units = pd.concat(
        [plants.reindex(columns=cols), non_op.reindex(columns=cols)], ignore_index=True
    )
    units = units[units["technology"].isin(TECHNOLOGIES)]
    # `dedupe_units` joins the key columns as text, which fails on a missing coordinate: a sentinel stands in for it only during the call
    sentinel = -9999.0
    keyed = units.assign(
        lat=units["lat"].astype("float64").fillna(sentinel),
        lon=units["lon"].astype("float64").fillna(sentinel),
    )
    clean, _, _ = dedupe_units(keyed)
    clean = clean.assign(
        lat=clean["lat"].where(clean["lat"] != sentinel),
        lon=clean["lon"].where(clean["lon"] != sentinel),
    )
    rows, unlocated = [], {}
    for f in scenarios:
        statuses = supply_cfg.scenario_statuses.get(f)
        if not statuses:
            continue
        for tech in TECHNOLOGIES:
            sel = clean[clean["technology"].eq(tech)]
            sel = sel[in_scenario(sel["status"], statuses, supply_cfg.inferred_marker)]
            exact = (
                sel["location_accuracy"].astype(str).str.lower().eq("exact")
                & sel["lat"].notna()
                & sel["lon"].notna()
            )
            unlocated[(tech, f)] = bool((~exact).any())
            loc = sel[exact].copy()
            if loc.empty:
                continue
            loc["cell_id"] = plant_cell_ids(loc["lat"].to_numpy(), loc["lon"].to_numpy())
            loc = loc[loc["cell_id"] >= 0]
            g = (
                loc.groupby("cell_id")
                .agg(n_units=("gem_unit_id", "size"), capacity_mw=("capacity_mw", "sum"))
                .reset_index()
            )
            g["technology"], g["fleet_scenario"] = tech, f
            rows.append(g)
    ov = (
        pd.concat(rows, ignore_index=True)
        if rows
        else pd.DataFrame(
            columns=["technology", "fleet_scenario", "cell_id", "n_units", "capacity_mw"]
        )
    )
    return ov, unlocated


def climate_factors(
    atoms: pd.DataFrame, forcing: pd.DataFrame, gamma: float | None, reference: str
) -> pd.DataFrame | None:
    """Per-atom factors of the F4 forcing for H5 (solar: `delta_rsds` and `1 + gamma dT` of the M1 equation; wind: `delta_wind` and `dT`), or None without forcing."""
    need = {"cell_id", "member", "delta_rsds", "dT", "delta_wind"}
    if forcing is None or need - set(forcing.columns):
        return None
    base = atoms[atoms["land_scenario"].eq(LAND_CENTRAL) & atoms["member"].ne(reference)][
        ["technology", "member", "cell_id"]
    ].drop_duplicates()
    f = forcing[["cell_id", "member", "delta_rsds", "dT", "delta_wind"]].drop_duplicates(
        ["cell_id", "member"]
    )
    out = base.merge(f, on=["cell_id", "member"], how="left")
    out["rsds_factor"] = out["delta_rsds"]
    out["temp_factor"] = (1.0 + gamma * out["dT"]) if gamma is not None else np.nan
    out["wind_factor"] = out["delta_wind"]
    out["dt_k"] = out["dT"]
    return out[
        ["technology", "member", "cell_id", "rsds_factor", "temp_factor", "wind_factor", "dt_k"]
    ]


def run_country(
    iso: str,
    *,
    cfg: AdaptiveExpansionConfig,
    supply_cfg: SupplyGapConfig,
    polygons: gpd.GeoDataFrame,
    forcing: pd.DataFrame | None = None,
    gamma: float | None = None,
    root: Path | None = None,
) -> AdaptiveExpansionSummary:
    """M3 for one country from the tables of F5, F6, M1 and M2. No acquisition, no network, no write outside `outputs/<ISO>/adaptive_expansion/`."""
    m2_members, m2_regions, coverage = read_m2(iso, root)
    cell_ids = np.concatenate(
        [
            read_potential(iso, t, land, root)["cell_id"].to_numpy()
            for t in TECHNOLOGIES
            for land in cfg.land_scenarios
        ]
    )
    cells = cell_table(cell_ids, polygons)
    atoms = build_atoms(iso, cfg, cells, root)
    scenarios = [f for f in cfg.fleet_scenarios if f in FLEET_SCENARIOS]
    overlap, unlocated = fleet_overlap(iso, supply_cfg, scenarios, root)
    return build_adaptive_expansion(
        iso,
        atoms=atoms,
        m2_members=m2_members,
        m2_regions=m2_regions,
        cfg=cfg,
        overlap_cells=overlap,
        unlocated_fleet=unlocated,
        fleet_coverage=coverage,
        climate_factors=climate_factors(atoms, forcing, gamma, cfg.reference_member)
        if forcing is not None
        else None,
        hydro_h5=read_hydro_h5(iso, root),
        cell_support=cells[
            ["cell_id", "support_id", "native_ids", "weights", "status", "region_gid", "assignment"]
        ],
        root=root,
        provenance={
            "potential_basis_files": "potential_<tech>__<land>",
            "lcoe_files": "lcoe_summary_<tech> (central), lcoe_nominal_<tech>__<land>",
        },
    )
