"""Identity, constants and table schemas of the M1 phase (`fleet_risk`; METHODOLOGY M-M1-01 to M-M1-08, M-F7-14).

M1 evaluates three components separately for every country: hydro, solar and wind (DEC-121). The sensitivity `S_i` of each component has its own
definition and unit of exposure; no table, indicator or decision combines two components.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "2.0"  # 2.0: component (technology) axis, eligibility, components / excluded-units / non-operating tables (DEC-121 to DEC-125)
PHASE = "fleet_risk"
TECH_HYDRO, TECH_SOLAR, TECH_WIND = "hydro", "solar", "wind"
TECHNOLOGIES = (TECH_HYDRO, TECH_SOLAR, TECH_WIND)
# the indicator of each component: what `S_i` is (never MW or MWh of generation)
INDICATORS = {
    TECH_HYDRO: "sensitivity_proportional_discharge",  # S_i = delta_dis_i - 1 (OQ-119 option A)
    TECH_SOLAR: "sensitivity_rsds_temperature",  # S_i = delta_rsds (1 + gamma dT) - 1 (M-F5-02)
    TECH_WIND: "sensitivity_cf_ratio_plant_pixel",  # S_i = CF_m / CF_m0 - 1 at the 0.01 degree pixel of the plant (M-F5-03)
}
NOT_APPLICABLE = "not_applicable"  # `ghm` of a member of the atmospheric components, `association` of a plant that needs no river
HYDRO_TYPOLOGIES = (
    "reservoir",
    "run_of_river",
    "mixed_reservoir_run_of_river",
    "pumped_storage",
    "unknown",
)  # GEM `Technology`, reported apart and never merged (M-M1-03)
PUMPED_STORAGE = "pumped_storage"
LICENSE_UNASSIGNED = "unassigned"  # a record whose licence is not verified never enters an output
OPERATING = "operating"  # the only GEM status of the main population (DEC-122); every other status is an inventory for M2
EXCLUDED_PUMPED = "pumped_storage"
EXCLUDED_BINATIONAL = "binational_unallocated"
COMPONENT_EVALUABLE, COMPONENT_NOT_EVALUABLE = "evaluable", "not_evaluable"
TABLE_PLANTS = "fleet_risk_plants"
TABLE_MEMBERS = "fleet_risk_plant_members"
TABLE_REGIONS = "fleet_risk_regions"
TABLE_COUNTRY = "fleet_risk_country"
TABLE_COVERAGE = "fleet_risk_coverage"
TABLE_INTERVAL = "fleet_risk_approximate"
TABLE_COMPONENTS = "fleet_risk_components"
TABLE_EXCLUDED = "fleet_risk_excluded_units"
TABLE_NON_OPERATING = "fleet_risk_non_operating"
TABLE_STEMS = (
    TABLE_PLANTS,
    TABLE_MEMBERS,
    TABLE_REGIONS,
    TABLE_COUNTRY,
    TABLE_COVERAGE,
    TABLE_INTERVAL,
    TABLE_COMPONENTS,
    TABLE_EXCLUDED,
    TABLE_NON_OPERATING,
)
ALL_TYPES = "all"  # the row that sums every typology (the only row of a component without typology)


class PlantRow(BaseModel):
    """One operating plant of one component after the checks (capacity is the share of the country for a binational unit that GEM allocates)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    gem_unit_id: str
    plant_name: str | None = None
    region: str | None = (
        None  # GADM unit of the plant (DEC-117); None when `region_status` is not `assigned`
    )
    region_gid: str | None = None
    region_status: str = "assigned"  # assigned | unassigned | ambiguous (never guessed)
    region_gem: str | None = (
        None  # GEM `subnational_unit`, the original attribute kept for comparison
    )
    hydro_typology: str | None = None  # hydro only
    status: str
    capacity_mw: float
    lat: float
    lon: float
    location_accuracy: str | None = None
    license_record: str
    eligible: bool  # enters the indicators and H1 / H2 of its component
    eligibility: str  # `eligible` or the reason it is not (D-A3)
    cell_lat: float | None = None  # hydro: centre of the 0.5 degree cell of `delta_dis`
    cell_lon: float | None = None
    cell_id: int | None = None  # solar and wind: cell of the F4 forcing (active lattice)
    dist_nearest_m: float | None = None
    n_basins_within_limit: int | None = None
    n_basins_candidate: int | None = None
    basin_id: int | None = None
    candidate_basin_id: int | None = None
    association: str  # hydro: reliable | approximate | unassociated | not_assessed; other components: not_applicable


class PlantMemberRow(BaseModel):
    """One plant under one member. Hydro: GHM x GCM x SSP; solar and wind: GCM x SSP (`ghm` is `not_applicable`). `s` is dimensionless;
    `exposure_capacity_mw` is capacity-equivalent exposure, not generation."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    gem_unit_id: str
    ghm: str
    gcm: str
    ssp: str
    association: str
    delta_dis: float | None = None
    delta_rsds: float | None = None
    dt_k: float | None = None
    delta_wind: float | None = None
    cf_ratio: float | None = None  # wind: CF of the member over CF of `m0` at the plant pixel
    flag: str | None = None
    s: float | None = None
    exposure_capacity_mw: float | None = None


class RegionRow(BaseModel):
    """One region of one component under one member and one typology subset; `s_region` is the capacity-weighted index of M-M1-02."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    region: str
    ghm: str
    gcm: str
    ssp: str
    hydro_typology: str  # a typology or ALL_TYPES; only eligible plants enter
    n_plants: int
    capacity_mw: float
    s_region: float | None = None
    exposure_capacity_mw: float | None = None


class CountryRow(BaseModel):
    """One member of one component of one country: index, capacity under a negative signal, and the descriptors of H1 (no thresholds applied here)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    ghm: str
    gcm: str
    ssp: str
    n_plants: int
    capacity_mw: float
    s_country: float | None = None
    capacity_negative_mw: float
    exposure_capacity_mw: float
    n_regions: int
    cancellation_index: float | None = None


class CoverageRow(BaseModel):
    """Operating units of a component by coverage class, by number and by capacity (nothing hidden, empty classes shown). The denominator is every
    operating unit of the component that the country holds, binational and pumped-storage units excluded (they have their own table)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    coverage_class: str
    n: int
    capacity_mw: float
    n_total: int
    capacity_total_mw: float
    share_n: float
    share_capacity: float


class IntervalRow(BaseModel):
    """Hydro only. Complementary result for plants located at basin level only: the interval of `sum(P_i max(0, -S_i))` over the cells of their basin (M-M1-07)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    ghm: str
    gcm: str
    ssp: str
    n_plants: int
    capacity_mw: float
    exposure_low_capacity_mw: float | None = None
    exposure_high_capacity_mw: float | None = None


class ComponentRow(BaseModel):
    """Status of one component of one country (D-A3). A component that is `not_evaluable` keeps its data; it never blocks another component."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    status: str  # evaluable | not_evaluable
    reason: str | None = None
    n_operating: int  # the denominator of the coverage
    capacity_operating_mw: float
    n_eligible: int
    capacity_eligible_mw: float
    h1_decision: str
    h2_decision: str


class ExcludedUnitRow(BaseModel):
    """A unit kept out of the statistics of a component, with the reason and its original GEM attributes (D-A4, D-A5)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    exclusion_reason: str  # pumped_storage | binational_unallocated
    gem_unit_id: str
    gem_location_id: str | None = None
    plant_name: str | None = None
    unit_name: str | None = None
    gem_country: str | None = None
    country_iso3: str | None = None
    status: str
    capacity_mw: float  # as recorded in GEM, never re-allocated
    hydro_typology: str | None = None
    is_binational: bool = False
    hydro_country_1: str | None = None
    hydro_country_2: str | None = None
    hydro_capacity_1_mw: float | None = None
    hydro_capacity_2_mw: float | None = None
    lat: float | None = None
    lon: float | None = None
    location_accuracy: str | None = None
    license_record: str | None = None


class NonOperatingRow(BaseModel):
    """Inventory of the units whose status is not `operating` (announced, planned, under construction, retired ...): input of M2, never of M1 (DEC-122)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    technology: str
    gem_unit_id: str
    plant_name: str | None = None
    status: str
    capacity_mw: float
    hydro_typology: str | None = None
    lat: float | None = None
    lon: float | None = None
    location_accuracy: str | None = None
    license_record: str | None = None
