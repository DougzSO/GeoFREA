"""M2 (`supply_gap`) for one country: the modelled reference energy, its variation under each member, by technology, region and nested fleet scenario.

Inputs, all of them tables (nothing is read from a raster here): `units` (the operating plants that M1 made eligible and the planned units that the adapter
prepared, one row per unit and status), `members` (the sensitivity `S_i` of each unit under each member, from M1 or from the same formulas for a planned unit),
`cf_ref` (the capacity factor of the reference member `m0` at the unit), the registered configuration, and optionally the regional potential of F5 (for the
coverage of the gap), a hydro conversion source and the national figures of the official plans.

Output: six Parquet tables and one JSON with the provenance. The main result is the solar and wind energy of the nested scenarios F0 to F3; the hydro conversion
is a separate proxy and is never added to it. Nothing here is an observed or forecast generation or demand, and no table or statistic is a verdict on H3.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.core import paths as core_paths
from geofrea.core.tables import write_table

from .config import SupplyGapConfig
from .contracts import (
    BASIS_HYDRO_NATIONAL,
    BASIS_HYDRO_PLANT,
    BASIS_MAIN,
    CLASS_FAVOURABLE,
    COV_HYDRO_NO_SOURCE,
    COV_ID_CONFLICT,
    COV_INCLUDED,
    COV_NO_REFERENCE_CF,
    COV_NO_SENSITIVITY,
    DEMAND_D1,
    DEMAND_D3,
    ENSEMBLE,
    HYDRO_SOURCE_NATIONAL,
    HYDRO_SOURCE_PLANT,
    KIND_ENSEMBLE,
    KIND_MEMBER,
    MAIN_TECHNOLOGIES,
    NOT_APPLICABLE,
    PHASE,
    ROW_CONTEXT,
    SCENARIOS,
    SCHEMA_VERSION,
    TABLE_COUNTRY,
    TABLE_COVERAGE,
    TABLE_DEMAND,
    TABLE_MEMBERS,
    TABLE_REGIONS,
    TABLE_SCENARIOS,
    TECH_HYDRO,
    TECH_HYDRO_PROXY,
    TECH_SOLAR,
    TECH_SOLAR_WIND,
    TECH_SOLAR_WIND_HYDRO_PROXY,
    TECH_WIND,
    CountryRow,
    CoverageRow,
    DemandRow,
    FleetScenarioRow,
    MemberRow,
    RegionRow,
)
from .kernels import (
    MWH_PER_TWH,
    KernelError,
    coverage_ratio,
    dedupe_units,
    deficit,
    energy_variation_mwh,
    in_scenario,
    reference_energy_mwh,
    region_class,
    robust_sign,
    to_twh,
)

LOG = logging.getLogger(__name__)

UNIT_COLUMNS = (
    "country", "technology", "gem_unit_id", "status", "capacity_mw", "region", "region_gid", "eligible", "eligibility",
)  # fmt: skip
MEMBER_COLUMNS = ("gem_unit_id", "ghm", "gcm", "ssp", "s")
OFFICIAL_COLUMNS = ("country", "source", "variable", "accounting_boundary", "year", "value_twh_yr")
HYDRO_COLUMNS = ("gem_unit_id", "cf_ref", "source_level", "source")
POTENTIAL_COLUMNS = ("technology", "region", "gcm", "ssp", "energy_mwh_yr")
FIXED_CLASSES = (
    COV_INCLUDED, COV_ID_CONFLICT, "no_coordinates", "coordinates_not_exact", "no_region", COV_NO_SENSITIVITY, COV_NO_REFERENCE_CF,
)  # fmt: skip
MEMBER_KEY = ["ghm", "gcm", "ssp"]


class SupplyGapError(ValueError):
    """The inputs cannot give the tables (nothing is filled or estimated)."""


class SupplyGapSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    scenarios: list[str]
    technologies: list[str]
    hydro_status: str
    official_context_rows: int
    supply_gap: Path


@dataclass
class _Tables:
    members: list[pd.DataFrame]
    regions: list[pd.DataFrame]
    fleets: list[pd.DataFrame]
    coverage: list[pd.DataFrame]
    country: list[pd.DataFrame]


def data_dir(iso: str, root: Path | None = None) -> Path:
    return core_paths.output_dir(iso, PHASE, "data", outputs=root or core_paths.outputs_dir())


def _need(df: pd.DataFrame, columns: tuple[str, ...], what: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise SupplyGapError(f"{what} without the columns {missing}")


def _digest(df: pd.DataFrame | None) -> str | None:
    """Content hash of a table, independent of the row and column order."""
    if df is None:
        return None
    cols = sorted(df.columns)
    d = df[cols].sort_values(cols, kind="mergesort", na_position="last").reset_index(drop=True)
    return hashlib.sha256(d.to_csv(index=False).encode("utf-8")).hexdigest()


def _basis(technology: str, hydro_level: str | None) -> str:
    if technology in (TECH_HYDRO_PROXY, TECH_SOLAR_WIND_HYDRO_PROXY):
        return BASIS_HYDRO_PLANT if hydro_level == HYDRO_SOURCE_PLANT else BASIS_HYDRO_NATIONAL
    return BASIS_MAIN


def _units_of_scenario(
    units: pd.DataFrame,
    conflicts: pd.DataFrame,
    statuses: list[str],
    cfg: SupplyGapConfig,
    technology: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`(clean, conflict)` units of `technology` whose status belongs to the scenario."""
    sel_c = units[units["technology"].eq(technology)]
    sel_c = sel_c[in_scenario(sel_c["status"], statuses, cfg.inferred_marker)]
    sel_x = conflicts[conflicts["technology"].eq(technology)] if len(conflicts) else conflicts
    if len(sel_x):
        sel_x = sel_x[in_scenario(sel_x["status"], statuses, cfg.inferred_marker)]
    return sel_c, sel_x


def _classify(
    scen_units: pd.DataFrame,
    members: pd.DataFrame,
    cf: pd.Series,
    technology: str,
    hydro_ref: pd.DataFrame | None,
) -> pd.Series:
    """Coverage class of each unit: the reason it is out, or `included`. The order is fixed: M1 or the adapter first, then the energy, then the sensitivity."""
    cls = pd.Series(COV_INCLUDED, index=scen_units.index, dtype="object")
    cls[~scen_units["eligible"].astype(bool)] = scen_units.loc[
        ~scen_units["eligible"].astype(bool), "eligibility"
    ].astype(str)
    live = cls.eq(COV_INCLUDED)
    if technology == TECH_HYDRO and hydro_ref is None:
        cls[live] = COV_HYDRO_NO_SOURCE
        return cls
    cf_valid = cf.reindex(scen_units["gem_unit_id"]).to_numpy()
    cf_ok = np.isfinite(cf_valid) & (cf_valid >= 0.0) & (cf_valid <= 1.0)
    cls[live & ~pd.Series(cf_ok, index=scen_units.index)] = COV_NO_REFERENCE_CF
    live = cls.eq(COV_INCLUDED)
    has_s = scen_units["gem_unit_id"].isin(
        members.loc[members["s"].notna(), "gem_unit_id"].unique()
    )
    cls[live & ~has_s] = COV_NO_SENSITIVITY
    return cls


def _long(
    included: pd.DataFrame, members: pd.DataFrame, cf: pd.Series, hours: float, technology: str
) -> pd.DataFrame:
    """Unit x member frame of the included units with the energy columns (`technology` names the group it is aggregated in)."""
    base = included[["gem_unit_id", "capacity_mw", "region", "region_gid"]].copy()
    base["cf"] = base["gem_unit_id"].map(cf)
    base["e_ref"] = reference_energy_mwh(
        base["capacity_mw"].to_numpy(), base["cf"].to_numpy(), hours
    )
    m = members[["gem_unit_id", "ghm", "gcm", "ssp", "s"]]
    out = base.merge(m, on="gem_unit_id", how="inner")
    out["de"] = energy_variation_mwh(out["e_ref"].to_numpy(), out["s"].to_numpy())
    out["technology"] = technology
    return out


def _sum_frame(long: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Aggregates of a long frame by `keys`, vectorised: units with a value, their capacity and energy, gross loss and gain."""
    d = long.copy()
    has = np.isfinite(d["de"].to_numpy())
    d["has"] = has.astype(int)
    d["p_has"] = np.where(has, d["capacity_mw"], 0.0)
    d["e_has"] = np.where(has, d["e_ref"], 0.0)
    d["loss"] = np.where(has, np.maximum(0.0, -d["de"].to_numpy()), 0.0)
    d["gain"] = np.where(has, np.maximum(0.0, d["de"].to_numpy()), 0.0)
    fin = np.isfinite(d["s"].to_numpy()) & np.isfinite(d["capacity_mw"].to_numpy())
    d["p_s"] = np.where(fin, d["capacity_mw"] * d["s"].fillna(0.0), 0.0)
    d["p_fin"] = np.where(fin, d["capacity_mw"], 0.0)
    g = d.groupby(keys, dropna=False, sort=True)
    out = g.agg(
        n_units=("has", "sum"),
        n_all=("gem_unit_id", "nunique"),
        capacity_mw=("p_has", "sum"),
        e_ref=("e_has", "sum"),
        loss=("loss", "sum"),
        gain=("gain", "sum"),
        p_s=("p_s", "sum"),
        p_fin=("p_fin", "sum"),
    ).reset_index()
    out["net"] = out["gain"] - out["loss"]
    out["s_region"] = np.where(
        out["p_fin"] > 0, out["p_s"] / out["p_fin"].where(out["p_fin"] > 0), np.nan
    )
    return out


def _median(x: pd.Series) -> float:
    v = x.to_numpy(dtype="float64")
    v = v[np.isfinite(v)]
    return float(np.median(v)) if v.size else float("nan")


def _member_tables(
    long: pd.DataFrame,
    iso: str,
    scenario: str,
    technology: str,
    cfg: SupplyGapConfig,
    basis: str,
    n_included_units: int,
    derived: bool,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`(members rows, regions rows)` of one technology group of one scenario, member rows and ensemble rows."""
    if long.empty:
        return pd.DataFrame(), pd.DataFrame()
    reg = _sum_frame(long, ["region", "region_gid", *MEMBER_KEY])
    reg["deficit"] = np.maximum(0.0, -reg["net"])
    nat = _sum_frame(long, MEMBER_KEY)
    sum_def = reg.groupby(MEMBER_KEY)["deficit"].sum().rename("sum_def").reset_index()
    nat = nat.merge(sum_def, on=MEMBER_KEY, how="left")
    expected = None if technology == TECH_HYDRO_PROXY else cfg.expected_members
    rows = []
    for _, r in nat.iterrows():
        rows.append(
            {
                "country": iso, "technology": technology, "scenario": scenario, "row_kind": KIND_MEMBER, "ghm": r["ghm"], "gcm": r["gcm"], "ssp": r["ssp"],
                "n_units": int(r["n_units"]), "n_units_without_value": int(n_included_units - r["n_units"]), "capacity_mw": float(r["capacity_mw"]),
                "e_ref_mwh_yr": float(r["e_ref"]), "delta_e_net_mwh_yr": float(r["net"]), "gross_loss_mwh_yr": float(r["loss"]),
                "gross_gain_mwh_yr": float(r["gain"]), "national_deficit_mwh_yr": deficit(float(r["net"])),
                "sum_regional_deficits_mwh_yr": float(r["sum_def"]),
                "delta_e_relative": float(r["net"] / r["e_ref"]) if r["e_ref"] > 0 else None, "n_members_found": None,
                "n_members_expected": None, "share_negative": None, "share_positive": None, "robust_sign": None, "delta_e_worst_mwh_yr": None,
                "energy_basis": basis,
            }
        )  # fmt: skip
    mem = pd.DataFrame(rows)
    valid = nat[np.isfinite(nat["net"]) & (nat["n_units"] > 0)]
    sign, neg, pos = robust_sign(valid["net"].to_numpy())
    ens = {
        "country": iso, "technology": technology, "scenario": scenario, "row_kind": KIND_ENSEMBLE, "ghm": ENSEMBLE if technology == TECH_HYDRO_PROXY else NOT_APPLICABLE,
        "gcm": ENSEMBLE, "ssp": ENSEMBLE, "n_units": round(_median(nat["n_units"])), "n_units_without_value": round(_median(mem["n_units_without_value"])),
        "capacity_mw": _median(nat["capacity_mw"]), "e_ref_mwh_yr": _median(nat["e_ref"]), "delta_e_net_mwh_yr": _median(nat["net"]),
        "gross_loss_mwh_yr": _median(nat["loss"]), "gross_gain_mwh_yr": _median(nat["gain"]), "national_deficit_mwh_yr": _median(mem["national_deficit_mwh_yr"]),
        "sum_regional_deficits_mwh_yr": _median(nat["sum_def"]), "delta_e_relative": _median(mem["delta_e_relative"].astype("float64")),
        "n_members_found": len(valid), "n_members_expected": expected, "share_negative": neg, "share_positive": pos, "robust_sign": sign,
        "delta_e_worst_mwh_yr": float(valid["net"].min()) if len(valid) else None, "energy_basis": basis,
    }  # fmt: skip
    mem = pd.concat([mem, pd.DataFrame([ens])], ignore_index=True)

    rrows = []
    for _, r in reg.iterrows():
        rrows.append(
            {
                "country": iso, "technology": technology, "scenario": scenario, "row_kind": KIND_MEMBER, "region": r["region"], "region_gid": r["region_gid"],
                "ghm": r["ghm"], "gcm": r["gcm"], "ssp": r["ssp"], "n_units": int(r["n_units"]), "capacity_mw": float(r["capacity_mw"]),
                "e_ref_mwh_yr": float(r["e_ref"]), "delta_e_net_mwh_yr": float(r["net"]), "gross_loss_mwh_yr": float(r["loss"]),
                "gross_gain_mwh_yr": float(r["gain"]), "regional_deficit_mwh_yr": float(r["deficit"]),
                "s_region": None if derived or not np.isfinite(r["s_region"]) else float(r["s_region"]),
                "share_negative": None, "share_positive": None, "regional_class": None, "energy_basis": basis,
            }
        )  # fmt: skip
    for (region, gid), sub in reg.groupby(["region", "region_gid"], dropna=False, sort=True):
        cls, neg_r, pos_r = (None, None, None)
        if not derived and technology in MAIN_TECHNOLOGIES:
            cls, neg_r, pos_r = region_class(sub["s_region"].to_numpy())
        rrows.append(
            {
                "country": iso, "technology": technology, "scenario": scenario, "row_kind": KIND_ENSEMBLE, "region": region, "region_gid": gid,
                "ghm": NOT_APPLICABLE, "gcm": ENSEMBLE, "ssp": ENSEMBLE, "n_units": round(_median(sub["n_units"])),
                "capacity_mw": _median(sub["capacity_mw"]), "e_ref_mwh_yr": _median(sub["e_ref"]), "delta_e_net_mwh_yr": _median(sub["net"]),
                "gross_loss_mwh_yr": _median(sub["loss"]), "gross_gain_mwh_yr": _median(sub["gain"]), "regional_deficit_mwh_yr": _median(sub["deficit"]),
                "s_region": None if derived or not np.isfinite(_median(sub["s_region"])) else _median(sub["s_region"]),
                "share_negative": neg_r, "share_positive": pos_r, "regional_class": cls, "energy_basis": basis,
            }
        )  # fmt: skip
    return mem, pd.DataFrame(rrows)


def _proxy_total(
    main: pd.DataFrame,
    hydro: pd.DataFrame,
    iso: str,
    scenario: str,
    cfg: SupplyGapConfig,
    basis: str,
) -> pd.DataFrame:
    """The main total with the hydro proxy added, national level only, per `(ghm, gcm, ssp)`; reported beside the main total and never instead of it."""
    m = main[main["row_kind"].eq(KIND_MEMBER)][
        ["gcm", "ssp", "e_ref_mwh_yr", "gross_loss_mwh_yr", "gross_gain_mwh_yr", "capacity_mw"]
    ]
    h = hydro[hydro["row_kind"].eq(KIND_MEMBER)]
    j = h.merge(m, on=["gcm", "ssp"], how="inner", suffixes=("_h", "_m"))
    if j.empty:
        return pd.DataFrame()
    j["e_ref"] = j["e_ref_mwh_yr_h"] + j["e_ref_mwh_yr_m"]
    j["loss"] = j["gross_loss_mwh_yr_h"] + j["gross_loss_mwh_yr_m"]
    j["gain"] = j["gross_gain_mwh_yr_h"] + j["gross_gain_mwh_yr_m"]
    j["net"] = j["gain"] - j["loss"]
    rows = []
    for _, r in j.iterrows():
        rows.append(
            {
                "country": iso, "technology": TECH_SOLAR_WIND_HYDRO_PROXY, "scenario": scenario, "row_kind": KIND_MEMBER, "ghm": r["ghm"], "gcm": r["gcm"],
                "ssp": r["ssp"], "n_units": int(r["n_units"]), "n_units_without_value": int(r["n_units_without_value"]),
                "capacity_mw": float(r["capacity_mw_h"] + r["capacity_mw_m"]), "e_ref_mwh_yr": float(r["e_ref"]), "delta_e_net_mwh_yr": float(r["net"]),
                "gross_loss_mwh_yr": float(r["loss"]), "gross_gain_mwh_yr": float(r["gain"]), "national_deficit_mwh_yr": deficit(float(r["net"])),
                "sum_regional_deficits_mwh_yr": None, "delta_e_relative": float(r["net"] / r["e_ref"]) if r["e_ref"] > 0 else None,
                "n_members_found": None, "n_members_expected": None, "share_negative": None, "share_positive": None, "robust_sign": None,
                "delta_e_worst_mwh_yr": None, "energy_basis": basis,
            }
        )  # fmt: skip
    out = pd.DataFrame(rows)
    sign, neg, pos = robust_sign(out["delta_e_net_mwh_yr"].to_numpy())
    ens = {
        **{k: out[k].iloc[0] for k in ("country", "technology", "scenario", "energy_basis")}, "row_kind": KIND_ENSEMBLE, "ghm": ENSEMBLE, "gcm": ENSEMBLE, "ssp": ENSEMBLE,
        "n_units": round(_median(out["n_units"])), "n_units_without_value": round(_median(out["n_units_without_value"])),
        "capacity_mw": _median(out["capacity_mw"]), "e_ref_mwh_yr": _median(out["e_ref_mwh_yr"]), "delta_e_net_mwh_yr": _median(out["delta_e_net_mwh_yr"]),
        "gross_loss_mwh_yr": _median(out["gross_loss_mwh_yr"]), "gross_gain_mwh_yr": _median(out["gross_gain_mwh_yr"]),
        "national_deficit_mwh_yr": _median(out["national_deficit_mwh_yr"]), "sum_regional_deficits_mwh_yr": None,
        "delta_e_relative": _median(out["delta_e_relative"].astype("float64")), "n_members_found": len(out), "n_members_expected": None,
        "share_negative": neg, "share_positive": pos, "robust_sign": sign, "delta_e_worst_mwh_yr": float(out["delta_e_net_mwh_yr"].min()),
    }  # fmt: skip
    return pd.concat([out, pd.DataFrame([ens])], ignore_index=True)


def _coverage_rows(
    iso: str, technology: str, scenario: str, universe: pd.DataFrame, classes: pd.Series
) -> pd.DataFrame:
    """The units of the scenario by class, by number and by capacity (empty classes of the fixed vocabulary shown)."""
    cap = universe["capacity_mw"].astype("float64")
    n_total, cap_total = len(universe), float(cap.sum())
    names = list(FIXED_CLASSES) + sorted(set(classes) - set(FIXED_CLASSES))
    if technology == TECH_HYDRO and COV_HYDRO_NO_SOURCE not in names:
        names.append(COV_HYDRO_NO_SOURCE)
    rows = []
    for c in names:
        m = classes.eq(c)
        n, capc = int(m.sum()), float(cap[m].sum())
        rows.append(
            {
                "country": iso, "technology": technology, "scenario": scenario, "coverage_class": c, "n": n, "capacity_mw": capc, "n_total": n_total,
                "capacity_total_mw": cap_total, "share_n": n / n_total if n_total else 0.0, "share_capacity": capc / cap_total if cap_total else 0.0,
            }
        )  # fmt: skip
    return pd.DataFrame(rows)


def build_supply_gap(
    iso: str,
    *,
    units: pd.DataFrame,
    members: pd.DataFrame,
    cf_ref: pd.DataFrame,
    cfg: SupplyGapConfig,
    potential: pd.DataFrame | None = None,
    hydro_reference: pd.DataFrame | None = None,
    official_demand: pd.DataFrame | None = None,
    root: Path | None = None,
    provenance: dict[str, object] | None = None,
) -> SupplyGapSummary:
    """Write the tables of one country. A technology or scenario that cannot be evaluated is `not_evaluable` with its reason; nothing is estimated in its place.

    Implements: M-M2-01, M-M2-02, M-M2-03.
    """
    if not cfg.scenario_statuses:
        raise SupplyGapError(
            "config/supply_gap.yaml registers no scenario (scenario_statuses is empty)"
        )
    _need(units, UNIT_COLUMNS, "units")
    _need(members, MEMBER_COLUMNS, "members")
    _need(cf_ref, ("gem_unit_id", "cf_m0"), "cf_ref")
    if hydro_reference is not None:
        _need(hydro_reference, HYDRO_COLUMNS, "hydro_reference")
    if potential is not None:
        _need(potential, POTENTIAL_COLUMNS, "potential")
    if official_demand is not None:
        _need(official_demand, OFFICIAL_COLUMNS, "official_demand")
        if (official_demand["value_twh_yr"].dropna() < 0).any():
            raise SupplyGapError("official_demand has a negative value")
    hydro_level = _hydro_level(hydro_reference)
    hydro_cf = _hydro_cf(hydro_reference)
    cf = cf_ref.drop_duplicates("gem_unit_id").set_index("gem_unit_id")["cf_m0"].astype("float64")
    if hydro_cf is not None:
        cf = pd.concat([cf[~cf.index.isin(hydro_cf.index)], hydro_cf])
    units = units[units["country"].eq(iso)]
    clean, conflicts, n_collapsed = dedupe_units(units)
    if len(conflicts):
        LOG.warning(
            "%s: %d rows of %d unit ids conflict; they stay out of every scenario",
            iso,
            len(conflicts),
            conflicts["gem_unit_id"].nunique(),
        )
    hours = float(cfg.hours_per_year)
    tables = _Tables([], [], [], [], [])
    prev_n: dict[str, tuple[int, float]] = {}
    gap_inputs: dict[str, pd.DataFrame] = {}
    for scenario in SCENARIOS:
        statuses = cfg.scenario_statuses[scenario]
        by_tech: dict[str, pd.DataFrame] = {}
        main_long: list[pd.DataFrame] = []
        for tech in (TECH_SOLAR, TECH_WIND, TECH_HYDRO):
            uni, conf = _units_of_scenario(clean, conflicts, statuses, cfg, tech)
            cls = (
                _classify(uni, members, cf, tech, hydro_reference if tech == TECH_HYDRO else None)
                if len(uni)
                else pd.Series(dtype="object")
            )
            conf_ids = conf.drop_duplicates("gem_unit_id") if len(conf) else conf
            full_cls = (
                pd.concat(
                    [cls, pd.Series(COV_ID_CONFLICT, index=range(10**9, 10**9 + len(conf_ids)))]
                )
                if len(conf_ids)
                else cls
            )
            full_uni = (
                pd.concat([uni, conf_ids.set_axis(range(10**9, 10**9 + len(conf_ids)))])
                if len(conf_ids)
                else uni
            )
            tables.coverage.append(
                _coverage_rows(
                    iso,
                    tech,
                    scenario,
                    full_uni if len(full_uni) else uni,
                    full_cls if len(full_uni) else cls,
                )
            )
            included = uni[cls.eq(COV_INCLUDED)] if len(uni) else uni
            if tech == TECH_HYDRO and hydro_reference is None:
                continue
            long = (
                _long(
                    included,
                    members[members["gem_unit_id"].isin(included["gem_unit_id"])],
                    cf,
                    hours,
                    tech,
                )
                if len(included)
                else pd.DataFrame()
            )
            by_tech[tech] = long
            ttech = TECH_HYDRO_PROXY if tech == TECH_HYDRO else tech
            if tech != TECH_HYDRO:
                main_long.append(long)
            _emit(
                tables,
                long,
                iso,
                scenario,
                ttech,
                cfg,
                _basis(ttech, hydro_level),
                len(included),
                False,
                prev_n,
                included,
                statuses,
            )
        if main_long and any(len(x) for x in main_long):
            total = pd.concat([x for x in main_long if len(x)], ignore_index=True)
            total["technology"] = TECH_SOLAR_WIND
            n_inc = int(sum(x["gem_unit_id"].nunique() for x in main_long if len(x)))
            inc = total.drop_duplicates("gem_unit_id")[["gem_unit_id", "capacity_mw"]]
            m_tab, r_tab = _member_tables(
                total, iso, scenario, TECH_SOLAR_WIND, cfg, BASIS_MAIN, n_inc, True
            )
            tables.members.append(m_tab)
            tables.regions.append(r_tab)
            tables.fleets.append(
                _fleet_row(
                    iso, TECH_SOLAR_WIND, scenario, statuses, cfg, inc, total, BASIS_MAIN, prev_n
                )
            )
            tables.country.append(
                _country_row(iso, TECH_SOLAR_WIND, scenario, m_tab, inc, cfg, BASIS_MAIN, total)
            )
            gap_inputs[scenario] = m_tab
            h_long = by_tech.get(TECH_HYDRO)
            if h_long is not None and len(h_long):
                h_tab = next(
                    (
                        t
                        for t in tables.members
                        if len(t)
                        and t["technology"].iloc[0] == TECH_HYDRO_PROXY
                        and t["scenario"].iloc[0] == scenario
                    ),
                    None,
                )
                if h_tab is not None:
                    pt = _proxy_total(
                        m_tab,
                        h_tab,
                        iso,
                        scenario,
                        cfg,
                        _basis(TECH_SOLAR_WIND_HYDRO_PROXY, hydro_level),
                    )
                    if len(pt):
                        tables.members.append(pt)
    regions = _concat(tables.regions, list(RegionRow.model_fields))
    members_t = _concat(tables.members, list(MemberRow.model_fields))
    demand = _demand_rows(iso, members_t, regions, potential, official_demand, cfg)
    out_dir = data_dir(iso, root)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stem, df, model in (
        (TABLE_MEMBERS, members_t, MemberRow),
        (TABLE_REGIONS, regions, RegionRow),
        (
            TABLE_SCENARIOS,
            _concat(tables.fleets, list(FleetScenarioRow.model_fields)),
            FleetScenarioRow,
        ),
        (TABLE_COVERAGE, _concat(tables.coverage, list(CoverageRow.model_fields)), CoverageRow),
        (TABLE_COUNTRY, _concat(tables.country, list(CountryRow.model_fields)), CountryRow),
        (TABLE_DEMAND, demand, DemandRow),
    ):
        write_table(
            df, out_dir / f"{stem}_{iso}.parquet", schema_version=SCHEMA_VERSION, row_model=model
        )
    hydro_status = (
        "not_available"
        if hydro_reference is None
        else ("proxy_tier3" if hydro_level == HYDRO_SOURCE_NATIONAL else "plant_level_official")
    )
    d1_rows = len(demand[demand["row_kind"].eq(ROW_CONTEXT)]) if len(demand) else 0
    (out_dir / f"supply_gap_provenance_{iso}.json").write_text(
        json.dumps(
            {
                "country": iso,
                "schema_version": SCHEMA_VERSION,
                "evidential_status": "modelled_reference_energy_not_observed_generation",
                "fleet_reference": cfg.fleet_reference,
                "scenario_statuses": cfg.scenario_statuses,
                "hours_per_year": cfg.hours_per_year,
                "hydro": {"status": hydro_status, "level": hydro_level, "in_main_total": False},
                "demand": {
                    DEMAND_D3: "reference demand equal to the reference energy; isolates the supply variation, not a demand forecast",
                    DEMAND_D1: {
                        "rows": d1_rows,
                        "registered_source": cfg.d1_sources.get(iso),
                        "harmonised": False,
                    },
                },
                "units": {
                    "n_rows": len(units),
                    "n_collapsed_duplicates": n_collapsed,
                    "n_conflict_rows": len(conflicts),
                },
                "input_digests": {
                    "units": _digest(units),
                    "members": _digest(members),
                    "cf_ref": _digest(cf_ref),
                    "potential": _digest(potential),
                    "hydro_reference": _digest(hydro_reference),
                    "official_demand": _digest(official_demand),
                },
                "inputs": provenance or {},
            },
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    return SupplyGapSummary(
        country_code=iso,
        scenarios=list(SCENARIOS),
        technologies=sorted({str(t) for t in members_t["technology"].unique()})
        if len(members_t)
        else [],
        hydro_status=hydro_status,
        official_context_rows=d1_rows,
        supply_gap=out_dir / f"{TABLE_MEMBERS}_{iso}.parquet",
    )


def _concat(frames: list[pd.DataFrame], columns: list[str]) -> pd.DataFrame:
    f = [x for x in frames if len(x)]
    if not f:
        return pd.DataFrame(columns=columns)
    out = pd.concat(f, ignore_index=True)
    for c in columns:
        if c not in out.columns:
            out[c] = None
    return out[columns]


def _hydro_level(ref: pd.DataFrame | None) -> str | None:
    if ref is None:
        return None
    levels = set(ref["source_level"].dropna().astype(str))
    if not levels <= {HYDRO_SOURCE_PLANT, HYDRO_SOURCE_NATIONAL}:
        raise SupplyGapError(
            f"hydro_reference source_level must be {HYDRO_SOURCE_PLANT} or {HYDRO_SOURCE_NATIONAL}, got {sorted(levels)}"
        )
    if len(levels) != 1:
        raise SupplyGapError(
            "hydro_reference mixes source levels; one level per country (the proxy is never blended)"
        )
    return levels.pop()


def _hydro_cf(ref: pd.DataFrame | None) -> pd.Series | None:
    if ref is None:
        return None
    return ref.drop_duplicates("gem_unit_id").set_index("gem_unit_id")["cf_ref"].astype("float64")


def _emit(
    tables: _Tables,
    long: pd.DataFrame,
    iso: str,
    scenario: str,
    technology: str,
    cfg: SupplyGapConfig,
    basis: str,
    n_included: int,
    derived: bool,
    prev_n: dict[str, tuple[int, float]],
    included: pd.DataFrame,
    statuses: list[str],
) -> None:
    m_tab, r_tab = _member_tables(long, iso, scenario, technology, cfg, basis, n_included, derived)
    tables.members.append(m_tab)
    tables.regions.append(r_tab)
    tables.fleets.append(
        _fleet_row(iso, technology, scenario, statuses, cfg, included, long, basis, prev_n)
    )
    tables.country.append(
        _country_row(iso, technology, scenario, m_tab, included, cfg, basis, long)
    )


def _fleet_row(
    iso, technology, scenario, statuses, cfg, included, long, basis, prev_n
) -> pd.DataFrame:
    n = int(included["gem_unit_id"].nunique()) if len(included) else 0
    cap = (
        float(included.drop_duplicates("gem_unit_id")["capacity_mw"].sum())
        if len(included)
        else 0.0
    )
    e_ref = float(long.drop_duplicates("gem_unit_id")["e_ref"].sum()) if len(long) else 0.0
    pn, pc = prev_n.get(f"{technology}", (0, 0.0)) if scenario != SCENARIOS[0] else (0, 0.0)
    prev_n[technology] = (n, cap)
    return pd.DataFrame(
        [
            {
                "country": iso, "technology": technology, "scenario": scenario, "statuses": ",".join(statuses), "fleet_reference": cfg.fleet_reference,
                "n_units": n, "capacity_mw": cap, "e_ref_twh_yr": to_twh(e_ref), "n_added_vs_previous": n - pn, "capacity_added_mw": cap - pc, "energy_basis": basis,
            }
        ]
    )  # fmt: skip


def _country_row(iso, technology, scenario, m_tab, included, cfg, basis, long) -> pd.DataFrame:
    found = int((m_tab["row_kind"].eq(KIND_MEMBER)).sum()) if len(m_tab) else 0
    n = int(included["gem_unit_id"].nunique()) if len(included) else 0
    reason = None
    status = "evaluable"
    if n == 0 or found == 0:
        status, reason = (
            "not_evaluable",
            "no_included_units" if n == 0 else "no_member_with_a_value",
        )
    elif technology != TECH_HYDRO_PROXY and found != cfg.expected_members:
        reason = f"members_found_{found}_differs_from_expected_{cfg.expected_members}"
    e_ref = float(long.drop_duplicates("gem_unit_id")["e_ref"].sum()) if len(long) else 0.0
    cap = (
        float(included.drop_duplicates("gem_unit_id")["capacity_mw"].sum())
        if len(included)
        else 0.0
    )
    return pd.DataFrame(
        [
            {
                "country": iso, "technology": technology, "scenario": scenario, "status": status, "reason": reason, "n_units": n, "capacity_mw": cap,
                "e_ref_twh_yr": to_twh(e_ref), "n_members_found": found, "n_members_expected": 0 if technology == TECH_HYDRO_PROXY else cfg.expected_members,
                "energy_basis": basis,
            }
        ]
    )  # fmt: skip


def _demand_rows(
    iso: str,
    members: pd.DataFrame,
    regions: pd.DataFrame,
    potential: pd.DataFrame | None,
    official: pd.DataFrame | None,
    cfg: SupplyGapConfig,
) -> pd.DataFrame:
    """`supply_only_counterfactual` rows (demand equal to the reference energy) with the coverage of the gap, and the official context rows as published."""
    rows: list[dict[str, object]] = []
    main = members[members["technology"].eq(TECH_SOLAR_WIND)] if len(members) else members
    for _, r in main[main["row_kind"].eq(KIND_MEMBER)].iterrows() if len(main) else []:
        gap = float(r["national_deficit_mwh_yr"])
        pot, status = _coverage(iso, regions, potential, r["scenario"], r["gcm"], r["ssp"], gap)
        e = float(r["e_ref_mwh_yr"])
        rows.append(
            {
                "country": iso, "demand_scenario": DEMAND_D3, "scenario": r["scenario"], "technology": TECH_SOLAR_WIND, "row_kind": KIND_MEMBER, "gcm": r["gcm"],
                "ssp": r["ssp"], "demand_twh_yr": to_twh(e), "supply_twh_yr": to_twh(e + float(r["delta_e_net_mwh_yr"])), "gap_twh_yr": to_twh(gap),
                "gap_relative": gap / e if e > 0 else None, "potential_favourable_twh_yr": None if pot is None else to_twh(pot),
                "coverage_c": status[0], "coverage_status": status[1], "source": None, "variable": None, "accounting_boundary": None, "year": None, "harmonised": False,
            }
        )  # fmt: skip
    if rows:
        d = pd.DataFrame(rows)
        for scenario, sub in d.groupby("scenario", sort=True):
            ev = sub["coverage_c"].dropna()
            statuses = set(sub["coverage_status"])
            st = (
                "evaluated"
                if "evaluated" in statuses
                else (
                    "not_applicable_zero_gap"
                    if statuses == {"not_applicable_zero_gap"}
                    else "potential_not_provided"
                )
            )
            rows.append(
                {
                    "country": iso, "demand_scenario": DEMAND_D3, "scenario": scenario, "technology": TECH_SOLAR_WIND, "row_kind": KIND_ENSEMBLE, "gcm": ENSEMBLE,
                    "ssp": ENSEMBLE, "demand_twh_yr": _median(sub["demand_twh_yr"]), "supply_twh_yr": _median(sub["supply_twh_yr"]), "gap_twh_yr": _median(sub["gap_twh_yr"]),
                    "gap_relative": _median(sub["gap_relative"].astype("float64")), "potential_favourable_twh_yr": _median(sub["potential_favourable_twh_yr"].astype("float64")),
                    "coverage_c": float(ev.median()) if len(ev) else None, "coverage_status": st, "source": None, "variable": None, "accounting_boundary": None,
                    "year": None, "harmonised": False,
                }
            )  # fmt: skip
    if official is not None:
        for _, r in official[official["country"].eq(iso)].iterrows():
            rows.append(
                {
                    "country": iso, "demand_scenario": DEMAND_D1, "scenario": NOT_APPLICABLE, "technology": NOT_APPLICABLE, "row_kind": ROW_CONTEXT, "gcm": NOT_APPLICABLE,
                    "ssp": NOT_APPLICABLE, "demand_twh_yr": None if pd.isna(r["value_twh_yr"]) else float(r["value_twh_yr"]), "supply_twh_yr": None, "gap_twh_yr": None,
                    "gap_relative": None, "potential_favourable_twh_yr": None, "coverage_c": None, "coverage_status": "context_only_no_gap",
                    "source": str(r["source"]), "variable": str(r["variable"]), "accounting_boundary": str(r["accounting_boundary"]),
                    "year": None if pd.isna(r["year"]) else int(r["year"]), "harmonised": False,
                }
            )  # fmt: skip
    return _concat([pd.DataFrame(rows)] if rows else [], list(DemandRow.model_fields))


def _coverage(
    iso, regions, potential, scenario, gcm, ssp, gap_mwh
) -> tuple[float | None, tuple[float | None, str]]:
    """`(potential of the favourable regions, (C, status))` of one scenario and member. Favourable regions are those of the ensemble class of each technology."""
    if potential is None:
        return None, (None, "potential_not_provided")
    fav = regions[
        regions["row_kind"].eq(KIND_ENSEMBLE)
        & regions["scenario"].eq(scenario)
        & regions["regional_class"].eq(CLASS_FAVOURABLE)
    ][["technology", "region"]]
    p = potential[potential["gcm"].eq(gcm) & potential["ssp"].eq(ssp)].merge(
        fav, on=["technology", "region"], how="inner"
    )
    total = float(p["energy_mwh_yr"].sum())
    try:
        c, st = coverage_ratio(total, gap_mwh)
    except KernelError as exc:
        raise SupplyGapError(str(exc)) from exc
    return total, (c, st)


__all__ = ["MWH_PER_TWH", "SupplyGapError", "SupplyGapSummary", "build_supply_gap", "data_dir"]
