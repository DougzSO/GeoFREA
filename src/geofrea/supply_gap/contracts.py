"""Identity, constants and table schemas of the M2 phase (`supply_gap`; METHODOLOGY M-M2-01 to M-M2-06, DEC-125 to DEC-129).

M2 turns the capacity-based sensitivity `S_i` of M1 into a modelled reference energy and an equivalent energy variation, per technology, region and member:
`E_ref,i = P_i CF_m0,i 8760` and `dE_i,m = E_ref,i S_i,m`. They are modelled quantities of a static counterfactual fleet, never an observed or forecast generation.
The hydro conversion is a separate proxy that never enters the main totals.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "1.0"
PHASE = "supply_gap"
TECH_HYDRO, TECH_SOLAR, TECH_WIND = "hydro", "solar", "wind"
MAIN_TECHNOLOGIES = (TECH_SOLAR, TECH_WIND)  # the energy of these two enters the main total
TECH_SOLAR_WIND = "solar_wind"  # derived total of the two modelled technologies (energy only; the indices of M1 are never summed)
TECH_HYDRO_PROXY = "hydro_proxy"  # Tier 3 or plant-level conversion of the discharge sensitivity, never mixed with the main result
TECH_SOLAR_WIND_HYDRO_PROXY = "solar_wind_hydro_proxy"  # the main total with the proxy added, reported beside it, never instead of it

SCENARIOS = (
    "F0",
    "F1",
    "F2",
    "F3",
)  # nested fleet scenarios (DEC-126); the statuses of each are in `config/supply_gap.yaml`
KIND_MEMBER, KIND_ENSEMBLE = (
    "member",
    "ensemble",
)  # a row of one member, or the summary of the members of a (technology, scenario[, region])
ENSEMBLE = "ensemble"  # value of `gcm` and `ssp` on an ensemble row
NOT_APPLICABLE = "not_applicable"

# classes of the regions (DEC-128): the robust sign of the capacity-weighted index `S_region` over the members (U-09)
CLASS_FAVOURABLE, CLASS_ADVERSE, CLASS_INDETERMINATE = "favourable", "adverse", "indeterminate"

# classes of the coverage table: a partition of the units whose status belongs to the scenario
COV_INCLUDED = "included"
COV_NO_SENSITIVITY = "no_defined_sensitivity"  # eligible, but no member gives a value
COV_NO_REFERENCE_CF = "no_reference_cf"  # the capacity factor of m0 is missing or outside [0, 1]
COV_ID_CONFLICT = "unit_id_conflict"  # the id appears with different attributes; kept out of every scenario and reported
COV_HYDRO_NO_SOURCE = "hydro_energy_no_official_source"  # a hydro unit with no capacity factor of an official source: M1 indicators only
# any other class is the reason that M1 (operating units) or the planned-unit adapter (coordinates_not_exact, no_coordinates, no_region ...) gave

# basis of an energy: what the number is (never an observed or forecast generation)
BASIS_MAIN = "modelled_reference_energy"
BASIS_HYDRO_PLANT = "hydro_proportional_plant_level"
BASIS_HYDRO_NATIONAL = "hydro_proportional_national_mean_tier3_proxy"
HYDRO_SOURCE_PLANT, HYDRO_SOURCE_NATIONAL = "plant_level_official", "national_mean"
ROW_CONTEXT = "context"

# status of the coverage `C_m` and of the gap
GAP_EVALUATED, GAP_NOT_APPLICABLE = "evaluated", "not_applicable_zero_gap"
POTENTIAL_NOT_PROVIDED = "potential_not_provided"
DEMAND_D3 = "supply_only_counterfactual"  # reference demand equal to the reference energy; isolates the variation of the supply, never a demand forecast
DEMAND_D1 = "official_context"  # national context of the official plans; no gap is computed against it until the boundaries are harmonised (DEC-127)

TABLE_COUNTRY = "supply_gap_country"
TABLE_REGIONS = "supply_gap_regions"
TABLE_MEMBERS = "supply_gap_members"
TABLE_SCENARIOS = "supply_gap_fleet_scenarios"
TABLE_DEMAND = "supply_gap_demand"
TABLE_COVERAGE = "supply_gap_coverage"
TABLE_STEMS = (
    TABLE_COUNTRY,
    TABLE_REGIONS,
    TABLE_MEMBERS,
    TABLE_SCENARIOS,
    TABLE_DEMAND,
    TABLE_COVERAGE,
)


class MemberRow(BaseModel):
    """One technology of one scenario under one member (`row_kind` member) or its summary over the members (`row_kind` ensemble).

    Energies are MWh/yr of the modelled reference energy: `delta_e_net = gross_gain - gross_loss`; `national_deficit = max(0, -delta_e_net)`;
    `sum_regional_deficits` adds the deficit of every region with no netting between regions. On an ensemble row the energies are the median over the
    members and `delta_e_worst` the lowest net change (U-09: the median and the worst case).
    """

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    scenario: str
    row_kind: str
    ghm: str
    gcm: str
    ssp: str
    n_units: int  # units with a value under this member
    n_units_without_value: (
        int  # units of the scenario with no sensitivity under this member (kept out of the sums)
    )
    capacity_mw: float
    e_ref_mwh_yr: float
    delta_e_net_mwh_yr: float | None = None
    gross_loss_mwh_yr: float | None = None
    gross_gain_mwh_yr: float | None = None
    national_deficit_mwh_yr: float | None = None
    sum_regional_deficits_mwh_yr: float | None = None
    delta_e_relative: float | None = None  # delta_e_net / e_ref
    n_members_found: int | None = None  # ensemble rows only
    n_members_expected: int | None = None
    share_negative: float | None = (
        None  # ensemble rows: share of the members with a negative net change
    )
    share_positive: float | None = None
    robust_sign: int | None = None  # -1, 0 or 1 (U-09)
    delta_e_worst_mwh_yr: float | None = None
    energy_basis: str  # modelled_reference_energy | hydro_proportional_plant_level | hydro_proportional_national_mean_tier3_proxy


class RegionRow(BaseModel):
    """One region of one technology of one scenario under one member, or its ensemble summary with the robust class (DEC-128)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    scenario: str
    row_kind: str
    region: str
    region_gid: str | None = None
    ghm: str
    gcm: str
    ssp: str
    n_units: int
    capacity_mw: float
    e_ref_mwh_yr: float
    delta_e_net_mwh_yr: float | None = None
    gross_loss_mwh_yr: float | None = None
    gross_gain_mwh_yr: float | None = None
    regional_deficit_mwh_yr: float | None = None
    s_region: float | None = None  # sum(P_i S_i) / sum(P_i), the index of M-M1-02
    share_negative: float | None = None
    share_positive: float | None = None
    regional_class: str | None = None  # ensemble rows only: favourable | adverse | indeterminate
    energy_basis: str


class FleetScenarioRow(BaseModel):
    """What each nested scenario holds, per technology: its statuses, units, capacity and reference energy (DEC-126, DEC-129)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    scenario: str
    statuses: str  # the GEM statuses of the scenario, as registered
    fleet_reference: str  # `operating_fleet_snapshot_2026_09` static counterfactual (DEC-129)
    n_units: int
    capacity_mw: float
    e_ref_twh_yr: float
    n_added_vs_previous: int
    capacity_added_mw: float
    energy_basis: str


class DemandRow(BaseModel):
    """The reference demand and the gap. `supply_only_counterfactual`: demand = reference energy, one row per scenario and member; the gap is the
    supply lost, `max(0, -delta_e_net)`. `official_context`: the national figure of an official plan, as published, with its variable and boundary; no gap
    is computed against it. `coverage_c` is `potential_favourable / gap` where the gap is positive, else the status `not_applicable_zero_gap`."""

    model_config = ConfigDict(extra="forbid")

    country: str
    demand_scenario: str
    scenario: str
    technology: str
    row_kind: str
    gcm: str
    ssp: str
    demand_twh_yr: float | None = None
    supply_twh_yr: float | None = None
    gap_twh_yr: float | None = None
    gap_relative: float | None = None
    potential_favourable_twh_yr: float | None = None
    coverage_c: float | None = None
    coverage_status: str
    source: str | None = None  # official context only
    variable: str | None = None
    accounting_boundary: str | None = None
    year: int | None = None
    harmonised: bool = False


class CoverageRow(BaseModel):
    """The units of a scenario by coverage class, by number and by capacity; nothing hidden, empty classes shown."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    scenario: str
    coverage_class: str
    n: int
    capacity_mw: float
    n_total: int
    capacity_total_mw: float
    share_n: float
    share_capacity: float


class CountryRow(BaseModel):
    """Status of one technology of one country (nothing hidden): evaluable or not, the reason and the member counts (U-01)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    scenario: str
    status: str  # evaluable | not_evaluable
    reason: str | None = None
    n_units: int
    capacity_mw: float
    e_ref_twh_yr: float
    n_members_found: int
    n_members_expected: int
    energy_basis: str
