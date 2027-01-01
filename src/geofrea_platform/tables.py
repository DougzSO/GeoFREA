"""Tables of the tabs Overview, Fleet and gap, Potential and Expansion, copied from the official round (V3-05).

A `TableSpec` names a source file, an optional filter and the columns kept. Values are copied as they are (no rounding); NaN becomes null;
states and reasons columns stay in the table. The units come from the name of the column.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from geofrea_platform.contract import Cell, CountryTables, Table, TableColumn

_UNIT_SUFFIXES = (
    ("_mwh_yr", "MWh/yr"),
    ("_twh_yr", "TWh/yr"),
    ("_mw", "MW"),
    ("_gw", "GW"),
    ("_km2", "km2"),
    ("_usd_yr", "USD/yr"),
    ("_usd_mwh", "USD/MWh"),
)


def unit_of(column: str) -> str | None:
    low = column.lower()
    for suffix, unit in _UNIT_SUFFIXES:
        if low.endswith(suffix):
            return unit
    if low in {"p_gw"}:
        return "GW"
    if low in {"e_twh"}:
        return "TWh/yr"
    return None


@dataclass(frozen=True)
class TableSpec:
    id: str
    tab: str
    phase: str
    file: str  # `{iso}` is replaced
    columns: tuple[str, ...]
    where: tuple[tuple[str, str], ...] = ()  # column == value
    artifact_key: str | None = None


SPECS: tuple[TableSpec, ...] = (
    TableSpec(
        "supply_gap_country",
        "overview",
        "supply_gap",
        "supply_gap_country_{iso}.parquet",
        (
            "technology",
            "scenario",
            "status",
            "reason",
            "n_units",
            "capacity_mw",
            "e_ref_twh_yr",
            "n_members_found",
            "n_members_expected",
            "energy_basis",
        ),
    ),
    TableSpec(
        "fleet_risk_components",
        "overview",
        "fleet_risk",
        "fleet_risk_components_{iso}.parquet",
        (
            "technology",
            "status",
            "reason",
            "n_operating",
            "capacity_operating_mw",
            "n_eligible",
            "capacity_eligible_mw",
            "h1_decision",
            "h2_decision",
        ),
    ),
    TableSpec(
        "fleet_risk_country",
        "fleet_gap",
        "fleet_risk",
        "fleet_risk_country_{iso}.parquet",
        (
            "technology",
            "ghm",
            "gcm",
            "ssp",
            "n_plants",
            "capacity_mw",
            "s_country",
            "capacity_negative_mw",
            "exposure_capacity_mw",
            "n_regions",
            "cancellation_index",
        ),
        artifact_key="fleet_risk",
    ),
    TableSpec(
        "supply_gap_ensemble",
        "fleet_gap",
        "supply_gap",
        "supply_gap_members_{iso}.parquet",
        (
            "technology",
            "scenario",
            "n_units",
            "capacity_mw",
            "e_ref_mwh_yr",
            "delta_e_net_mwh_yr",
            "gross_loss_mwh_yr",
            "gross_gain_mwh_yr",
            "national_deficit_mwh_yr",
            "delta_e_relative",
            "n_members_found",
            "n_members_expected",
            "share_negative",
            "share_positive",
            "sum_regional_deficits_mwh_yr",
            "robust_sign",
            "delta_e_worst_mwh_yr",
        ),
        where=(("row_kind", "ensemble"),),
        artifact_key="supply_gap",
    ),
    TableSpec(
        "supply_gap_members",
        "fleet_gap",
        "supply_gap",
        "supply_gap_members_{iso}.parquet",
        (
            "technology",
            "scenario",
            "ghm",
            "gcm",
            "ssp",
            "n_units",
            "capacity_mw",
            "e_ref_mwh_yr",
            "delta_e_net_mwh_yr",
            "national_deficit_mwh_yr",
            "sum_regional_deficits_mwh_yr",
            "delta_e_relative",
        ),
        where=(("row_kind", "member"),),
        artifact_key="supply_gap",
    ),
    TableSpec(
        "supply_gap_coverage",
        "fleet_gap",
        "supply_gap",
        "supply_gap_coverage_{iso}.parquet",
        (
            "technology",
            "scenario",
            "coverage_class",
            "n",
            "capacity_mw",
            "n_total",
            "capacity_total_mw",
            "share_n",
            "share_capacity",
        ),
    ),
    TableSpec(
        "supply_gap_regions",
        "fleet_gap",
        "supply_gap",
        "supply_gap_regions_{iso}.parquet",
        (
            "technology",
            "scenario",
            "region",
            "region_gid",
            "n_units",
            "capacity_mw",
            "e_ref_mwh_yr",
            "delta_e_net_mwh_yr",
            "gross_loss_mwh_yr",
            "gross_gain_mwh_yr",
            "regional_deficit_mwh_yr",
            "s_region",
            "share_negative",
            "share_positive",
            "regional_class",
        ),
        where=(("row_kind", "ensemble"),),
    ),
    TableSpec(
        "potential_solar",
        "potential",
        "technical_potential",
        "potential_aggregates_solar__0p05.parquet",
        (
            "scenario",
            "member",
            "n_cells",
            "n_cells_absent",
            "n_cells_like_for_like",
            "eligible_area_km2",
            "P_GW",
            "E_TWh",
            "cf_energy_weighted",
            "P_GW_like_for_like",
            "E_TWh_like_for_like",
            "delta_E_pct_vs_m0_like_for_like",
            "member_flags",
        ),
    ),
    TableSpec(
        "potential_wind",
        "potential",
        "technical_potential",
        "potential_aggregates_wind__0p05.parquet",
        (
            "scenario",
            "member",
            "n_cells",
            "n_cells_absent",
            "n_cells_like_for_like",
            "eligible_area_km2",
            "P_GW",
            "E_TWh",
            "cf_energy_weighted",
            "P_GW_like_for_like",
            "E_TWh_like_for_like",
            "delta_E_pct_vs_m0_like_for_like",
            "member_flags",
        ),
    ),
    TableSpec(
        "expansion_members",
        "expansion",
        "adaptive_expansion",
        "m3_members_{iso}.parquet",
        (
            "technology",
            "fleet_scenario",
            "member",
            "cost_scenario",
            "land_scenario",
            "pooling",
            "pooling_label",
            "rule",
            "gap_mwh_yr",
            "target_mwh_yr",
            "covered_mwh_yr",
            "uncovered_mwh_yr",
            "available_potential_mwh_yr",
            "n_atoms_used",
            "n_atoms_saturated",
            "total_cost_usd_yr",
            "cost_per_mwh",
            "cost_metric",
            "status",
            "note",
        ),
    ),
    TableSpec(
        "expansion_rho",
        "expansion",
        "adaptive_expansion",
        "m3_rho_{iso}.parquet",
        (
            "technology",
            "fleet_scenario",
            "member",
            "cost_scenario",
            "land_scenario",
            "pooling",
            "covered_mwh_yr",
            "extra_uncovered_by_i_mwh_yr",
            "cost_b0_same_energy_usd_yr",
            "cost_i_usd_yr",
            "rho",
            "status",
        ),
    ),
)


def cell(value: object) -> Cell:
    """A JSON cell: NaN and missing are null; numpy scalars become Python scalars; nothing is rounded."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if hasattr(value, "item"):
        value = value.item()  # type: ignore[union-attr]
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def frame_to_table(spec: TableSpec, frame: pd.DataFrame, source_file: str, sha256: str) -> Table:
    missing = [c for c in spec.columns if c not in frame.columns]
    if missing:
        raise ValueError(f"{spec.id}: the source lacks the columns {missing}")
    for column, value in spec.where:
        frame = frame[frame[column] == value]
    frame = frame[list(spec.columns)].reset_index(drop=True)
    rows = [[cell(v) for v in row] for row in frame.itertuples(index=False, name=None)]
    return Table(
        id=spec.id,
        tab=spec.tab,  # type: ignore[arg-type]
        state="value" if rows else "empty",
        source_file=source_file,
        source_sha256=sha256,
        columns=[TableColumn(name=c, unit=unit_of(c)) for c in spec.columns],
        rows=rows,
    )


def country_tables(iso: str, source) -> CountryTables:
    tables = []
    for spec in SPECS:
        name = spec.file.format(iso=iso)
        frame = source.table(iso, spec.phase, name, spec.artifact_key)
        rel = f"{iso}/{spec.phase}/data/{name}"
        tables.append(frame_to_table(spec, frame, rel, source.sha256(rel)))
    return CountryTables(country=iso, tables=tables)
