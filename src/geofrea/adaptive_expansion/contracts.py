"""Contracts of M3 (adaptive_expansion): vocabulary, table stems and row models (schema 1.0).

Every table carries the axis identifiers (country, technology, fleet scenario, member, cost scenario, land scenario, pooling, rule), a status and the provenance
columns, so that no axis is collapsed (DEC-130 to DEC-142).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "1.2"
PHASE = "adaptive_expansion"

TECH_SOLAR = "solar"
TECH_WIND = "wind"
COMBINED = "solar_wind"
TECHNOLOGIES = (TECH_SOLAR, TECH_WIND)

RULE_B0 = "B0"
RULE_I = "I"
RULES = (RULE_B0, RULE_I)

POOL_P0 = "P0"
POOL_P1 = "P1"
POOLING_MODES = (POOL_P0, POOL_P1)
POOLING_LABEL = {
    POOL_P0: "no_inter_region_compensation",
    POOL_P1: "copper_plate_pooling_hypothesis",
}

FLEET_SCENARIOS = ("F0", "F1", "F2", "F3")
COST_SCENARIOS = ("S00", "S15", "S16")
LAND_SCENARIOS = ("central", "restrictive", "permissive")
LAND_CENTRAL = "central"

# Coverage of the gap (D8)
ST_ZERO_GAP = "zero_gap"
ST_FULL = "fully_covered"
ST_PARTIAL = "partially_covered"
ST_UNCOVERABLE = "uncoverable"
ST_NOT_EVALUABLE = "not_evaluable"
COVERAGE_STATUSES = (ST_ZERO_GAP, ST_FULL, ST_PARTIAL, ST_UNCOVERABLE, ST_NOT_EVALUABLE)

# Region classes: the three of M2 plus the two that M3 adds (D6); none of them is "low risk"
CLASS_FAVOURABLE = "favourable"
CLASS_ADVERSE = "adverse"
CLASS_INDETERMINATE = "indeterminate"
CLASS_NO_SUPPORT = "no_fleet_support"
CLASS_UNAVAILABLE = "class_unavailable"
REGION_CLASSES = (
    CLASS_FAVOURABLE,
    CLASS_ADVERSE,
    CLASS_INDETERMINATE,
    CLASS_NO_SUPPORT,
    CLASS_UNAVAILABLE,
)

# Fleet versus potential overlap (D5)
OV_GROSS = "gross_potential"
OV_OVERLAP = "overlap_identified"
OV_NET_VERIFIED = "net_new_potential_verified"
OV_NET_NOT_EVALUABLE = "net_new_potential_not_evaluable"
OVERLAP_STATES = (OV_GROSS, OV_OVERLAP, OV_NET_VERIFIED, OV_NET_NOT_EVALUABLE)
POTENTIAL_BASIS = "gross_technical_potential"

# rho (D10, D11)
RHO_OK = "ok"
RHO_NOT_APPLICABLE = "not_applicable"
RHO_AUDIT = "comparability_audit_required"
RHO_NOT_EVALUABLE = "not_evaluable"
RHO_STATUSES = (RHO_OK, RHO_NOT_APPLICABLE, RHO_AUDIT, RHO_NOT_EVALUABLE)

# H4-B (D12)
H4_OK = "comparable"
H4_NOT_COMPARABLE = "not_comparable"
H4_UNCOVERABLE = "uncoverable"
H4_ZERO_GAP = "zero_gap"
H4_STATUSES = (H4_OK, H4_NOT_COMPARABLE, H4_UNCOVERABLE, H4_ZERO_GAP)

COST_METRIC = "lcoe_weighted_annual_energy_cost"
COST_METRIC_NOTE = (
    "LCOE (USD2024/MWh) times first-year energy (MWh/yr): a comparative LCOE-weighted annual energy cost, "
    "not an exact annualised financial cost"
)

# Climate support (D3)
SUPPORT_OK = "native_support"
SUPPORT_OUTSIDE = "outside_native_lattice"
NATIVE_STEP_DEG = 0.5
NATIVE_NCOLS = 720
NATIVE_NROWS = 360
NATIVE_GRID_ASSUMPTION = "isimip_0p5deg_centres_at_quarter_offsets"

# Region assignment
REG_ASSIGNED = "assigned"
REG_UNASSIGNED = "unassigned"
REG_AMBIGUOUS = "ambiguous"

# H5 (D14)
CH_TECHNOLOGICAL = "technological"
CH_CLIMATIC_C1 = "climatic_c1"
BASIS_LOG_EXACT = "log_decomposition_exact"
BASIS_FACTOR_LEVEL = "factor_level_not_energy_decomposed"
BASIS_ISOLATED = "isolated_effects_with_interaction"
BASIS_PREVALENCE = "prevalence_robust_negative"
BASIS_NOT_EVALUABLE = "not_evaluable"
H5_NO_SELECTION = "no_selection"  # a fleet scenario in which no member selects a cell: its `after_selection` rows are null, never zero or absent
# the components a technology reports in m3_h5
H5_TECHNOLOGICAL_COMPONENTS = (("gross_loss_mwh_yr", "MWh/yr"), ("gross_gain_mwh_yr", "MWh/yr"))
H5_CLIMATIC_COMPONENTS = {
    TECH_SOLAR: (("radiation_log_share", "share"), ("temperature_log_share", "share")),
    TECH_WIND: (("mean_ln_delta_wind", "ln"), ("mean_dt_k", "K")),
}

TABLE_MEMBERS = "m3_members"
TABLE_ATOMS = "m3_portfolio_atoms"
TABLE_REGIONS = "m3_regions"
TABLE_RHO = "m3_rho"
TABLE_TRANSFERS = "m3_transfers"
TABLE_H4 = "m3_h4"
TABLE_H5 = "m3_h5"
TABLE_COVERAGE = "m3_coverage_fleet"
TABLE_REGIONAL_POTENTIAL = "m3_regional_potential"
TABLE_SUPPLY_CURVE = "m3_supply_curve"
TABLE_CELL_SUPPORT = "m3_cell_support"
TABLE_OVERLAP = "m3_overlap"
TABLE_H3_COVERAGE = "m3_h3_coverage"
PROVENANCE_STEM = "m3_provenance"
TABLE_STEMS = (
    TABLE_MEMBERS,
    TABLE_ATOMS,
    TABLE_REGIONS,
    TABLE_RHO,
    TABLE_TRANSFERS,
    TABLE_H4,
    TABLE_H5,
    TABLE_COVERAGE,
    TABLE_REGIONAL_POTENTIAL,
    TABLE_SUPPLY_CURVE,
    TABLE_CELL_SUPPORT,
    TABLE_OVERLAP,
    TABLE_H3_COVERAGE,
)


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MemberRow(_Row):
    """Solution of one rule for one member, in one pooling mode (national total over the regions)."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    cost_scenario: str
    land_scenario: str
    pooling: str
    pooling_label: str
    rule: str
    gap_mwh_yr: float | None
    target_mwh_yr: float | None
    covered_mwh_yr: float | None
    uncovered_mwh_yr: float | None
    available_potential_mwh_yr: float | None
    n_atoms_used: int
    n_atoms_saturated: int
    total_cost_usd_yr: float | None
    cost_per_mwh: float | None
    cost_metric: str
    status: str
    note: str


class AtomRow(_Row):
    """One candidate cell used by a solution (x > 0 only)."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    cost_scenario: str
    land_scenario: str
    pooling: str
    rule: str
    atom_id: str
    cell_id: int
    region_gid: str | None
    region_class: str
    support_id: str | None
    x: float
    potential_mwh_yr: float
    energy_used_mwh_yr: float
    capacity_used_mw: float
    lcoe_usd_mwh: float
    weighted_cost_usd_yr: float
    overlap_state: str


class RegionRow(_Row):
    """Result of one rule in one region (P0) or the national pool (P1, region_gid null)."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    cost_scenario: str
    land_scenario: str
    pooling: str
    rule: str
    region_gid: str | None
    region_class: str
    gap_mwh_yr: float | None
    covered_mwh_yr: float | None
    uncovered_mwh_yr: float | None
    available_potential_mwh_yr: float | None
    total_cost_usd_yr: float | None
    status: str


class RhoRow(_Row):
    """rho = cost of I over cost of B0 at the same covered energy (D10, D11)."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    cost_scenario: str
    land_scenario: str
    pooling: str
    covered_mwh_yr: float | None
    extra_uncovered_by_i_mwh_yr: float | None
    cost_b0_same_energy_usd_yr: float | None
    cost_i_usd_yr: float | None
    rho: float | None
    status: str


class TransferRow(_Row):
    """Diagnostic of the P1 solution: transfers implied by the proportional convention (not a physical flow)."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    cost_scenario: str
    land_scenario: str
    rule: str
    from_region: str
    to_region: str
    transfer_mwh_yr: float
    convention: str


class H4Row(_Row):
    """H4-B: cost of covering the same future gap with the future member and with the reference m0 (D12)."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    cost_scenario: str
    land_scenario: str
    pooling: str
    rule: str
    gap_mwh_yr: float | None
    cost_future_potential_future_cost: float | None
    cost_reference_potential_future_cost: float | None
    cost_future_potential_reference_cost: float | None
    cost_reference_potential_reference_cost: float | None
    effect_potential: float | None
    effect_cost: float | None
    interaction_residual: float | None
    total_difference: float | None
    status: str


class H5Row(_Row):
    """H5 channel attribution, technological and climatic kept apart (D14); no statistics."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    stage: str
    rule: str
    channel: str
    component: str
    value: float | None
    unit: str
    basis: str
    status: str


class CoverageRow(_Row):
    """Which fleet capacity was assessed, had no forcing or lies outside the F4 grid (D15); `m2_class` keeps the class of M2 untouched."""

    country_code: str
    technology: str
    fleet_scenario: str
    coverage_group: str
    m2_class: str
    n_units: int
    capacity_mw: float
    note: str


class RegionalPotentialRow(_Row):
    country_code: str
    technology: str
    member: str
    land_scenario: str
    region_gid: str | None
    assignment: str
    n_cells_005: int
    n_native_cells: int
    cells_per_native: float | None
    potential_mw: float
    potential_mwh_yr: float


class SupplyCurveRow(_Row):
    country_code: str
    technology: str
    member: str
    land_scenario: str
    cost_scenario: str
    region_gid: str | None
    share_of_potential: float
    cumulative_energy_mwh_yr: float
    marginal_lcoe_usd_mwh: float


class CellSupportRow(_Row):
    country_code: str
    cell_id: int
    support_id: str | None
    native_ids: str
    weights: str
    status: str
    grid_assumption: str
    region_gid: str | None
    assignment: str


class OverlapRow(_Row):
    country_code: str
    technology: str
    fleet_scenario: str
    cell_id: int
    cell_potential_mw: float
    fleet_capacity_mw: float
    n_units: int
    overlap_state: str
    potential_basis: str


CG_ASSESSED = "assessed"
CG_ABSENT_FORCING = "absent_forcing"
CG_OUTSIDE_GRID = "capacity_outside_f4_grid"
CG_OTHER = "not_assessed_other_reason"


# C_m of H3 (M-M3-07): status of one row
H3_EVALUATED = "evaluated"
H3_ZERO_GAP = "not_applicable_zero_gap"
H3_NO_POTENTIAL = "potential_not_provided"
H3_NO_GAP = "gap_not_available"
H3_DECOMPOSITION = "decomposition_only"


class H3CoverageRow(_Row):
    """C_m of H3: favourable gross potential of F5 over the combined solar_wind deficit of M2 (M-M3-07). `region_gid` null is the national row.
    The `solar` and `wind` rows only split the favourable potential and carry no gap. A value that cannot be known is null, never zero."""

    country_code: str
    technology: str
    fleet_scenario: str
    member: str
    land_scenario: str
    pooling: str
    region_gid: str | None
    gap_mwh_yr: float | None
    favourable_potential_mwh_yr: float | None
    coverage_c: float | None
    uncovered_mwh_yr: float | None
    surplus_mwh_yr: float | None
    implicit_transfer_mwh_yr: float | None
    m2_national_deficit_mwh_yr: float | None
    gap_without_class_mwh_yr: float | None
    n_regions: int
    n_regions_not_evaluable: int
    status: str
    potential_basis: str
