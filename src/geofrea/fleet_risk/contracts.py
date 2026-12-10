"""Identity, constants and table schemas of the M1 phase (`fleet_risk`; METHODOLOGY M-M1-01 to M-M1-07, M-F7-14)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "1.1"  # 1.1: `PlantRow` gains region_gid, region_status, region_gem; `region` is the GADM unit (DEC-117)
PHASE = "fleet_risk"
INDICATOR = "sensitivity_proportional_discharge"  # S_i = delta_dis_i - 1 (OQ-119 option A)
TECH_HYDRO = "hydro"
HYDRO_TYPOLOGIES = (
    "reservoir",
    "run_of_river",
    "mixed_reservoir_run_of_river",
    "pumped_storage",
    "unknown",
)  # GEM `Technology`, reported apart and never merged (M-M1-03)
LICENSE_UNASSIGNED = "unassigned"  # a record whose licence is not verified never enters an output
TABLE_PLANTS = "fleet_risk_plants"
TABLE_MEMBERS = "fleet_risk_plant_members"
TABLE_REGIONS = "fleet_risk_regions"
TABLE_COUNTRY = "fleet_risk_country"
TABLE_COVERAGE = "fleet_risk_coverage"
TABLE_INTERVAL = "fleet_risk_approximate"
TABLE_STEMS = (
    TABLE_PLANTS,
    TABLE_MEMBERS,
    TABLE_REGIONS,
    TABLE_COUNTRY,
    TABLE_COVERAGE,
    TABLE_INTERVAL,
)
ALL_TYPES = "all"  # the row that sums every typology


class PlantRow(BaseModel):
    """One hydro plant of one country after the association (capacity is the share of the country for a binational unit)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    gem_unit_id: str
    plant_name: str | None = None
    region: str | None = None  # GADM unit of the plant (DEC-117); None when `region_status` is not `assigned`
    region_gid: str | None = None
    region_status: str = "assigned"  # assigned | unassigned | ambiguous (never guessed)
    region_gem: str | None = None  # GEM `subnational_unit`, the original attribute kept for comparison
    hydro_typology: str
    status: str
    capacity_mw: float
    lat: float
    lon: float
    location_accuracy: str | None = None
    license_record: str
    cell_lat: float | None = None
    cell_lon: float | None = None
    dist_nearest_m: float | None = None
    n_basins_within_limit: int | None = None
    n_basins_candidate: int | None = None
    basin_id: int | None = None
    candidate_basin_id: int | None = None
    association: str  # reliable | approximate | unassociated


class PlantMemberRow(BaseModel):
    """One plant under one member (GHM x GCM x SSP). `s` is dimensionless; `exposure_capacity_mw` is capacity under a discharge reduction, not generation."""

    model_config = ConfigDict(extra="forbid")

    country: str
    gem_unit_id: str
    ghm: str
    gcm: str
    ssp: str
    association: str
    delta_dis: float | None = None
    flag: str | None = None
    s: float | None = None
    exposure_capacity_mw: float | None = None


class RegionRow(BaseModel):
    """One region under one member and one association subset; `s_region` is the capacity-weighted index of M-M1-02."""

    model_config = ConfigDict(extra="forbid")

    country: str
    region: str
    ghm: str
    gcm: str
    ssp: str
    hydro_typology: str  # a typology or ALL_TYPES; only plants with a `reliable` association enter
    n_plants: int
    capacity_mw: float
    s_region: float | None = None
    exposure_capacity_mw: float | None = None


class CountryRow(BaseModel):
    """One member of one country: national index, capacity under a negative signal, and the H1 / H2 statistics (no thresholds applied here)."""

    model_config = ConfigDict(extra="forbid")

    country: str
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
    model_config = ConfigDict(extra="forbid")

    country: str
    association: str
    n: int
    capacity_mw: float
    n_total: int
    capacity_total_mw: float
    share_n: float
    share_capacity: float


class IntervalRow(BaseModel):
    """Complementary result for plants located at basin level only: the interval of `sum(P_i max(0, -S_i))` over the cells of their basin (M-M1-07)."""

    model_config = ConfigDict(extra="forbid")

    country: str
    ghm: str
    gcm: str
    ssp: str
    n_plants: int
    capacity_mw: float
    exposure_low_capacity_mw: float | None = None
    exposure_high_capacity_mw: float | None = None
