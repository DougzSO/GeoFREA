"""Pydantic models of the bundle contract (V3-04, `docs/platform/BUNDLE_CONTRACT.md`).

One model per file of the bundle. `extra="forbid"` everywhere: a field that the contract does not name is an error. The decisions that
bind the content are D1 (metric, 2/3 limit of rule U-09), D2 option B (no exclusion column, no elevation, no zone, capacity in bins)
and D6 (no parameter value outside its registered range), recorded in DEC-173.
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CONTRACT_VERSION = "1.6.0"
LANGUAGES = ("en", "pt-br")
SELECTIONS = ("solar_wind", "solar", "wind")
CLASSES = ("loss_all", "loss_most", "mixed", "gain_most", "gain_all")
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_BUNDLE_BYTES = 80 * 1024 * 1024
TWO_THIRDS = 2.0 / 3.0
TOLERANCE = 1e-9
# D2 option B: no column that reproduces WDPA, FABDEM or the PVCZ data cell by cell (docs/PUBLICATION.md, rule 6).
FORBIDDEN_CELL_FIELDS = re.compile(
    r"^(excluded_area_km2_E\d|dominant_exclusion|eligible_area_km2|elevation_m|pvcz_zone|slope.*)$"
)

Iso3 = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Share = Annotated[float, Field(ge=0.0, le=1.0)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def agreement_class(share_negative: float, share_positive: float) -> str:
    """Class of the world map (plan section 3): unanimity, or at least two thirds on one sign (rule U-09), else no agreement."""
    limit = TWO_THIRDS - TOLERANCE
    if share_negative >= 1.0 - TOLERANCE:
        return "loss_all"
    if share_negative >= limit:
        return "loss_most"
    if share_positive >= 1.0 - TOLERANCE:
        return "gain_all"
    if share_positive >= limit:
        return "gain_most"
    return "mixed"


# ---- registry.json -------------------------------------------------------------------------------------------------------------


class CountryEntry(_Model):
    iso3: Iso3
    slug: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]
    names: dict[str, str]
    state: Literal["available", "in_preparation"]
    technologies: list[Literal["solar", "wind"]]

    @field_validator("names")
    @classmethod
    def _names_cover_languages(cls, v: dict[str, str]) -> dict[str, str]:
        missing = [lang for lang in LANGUAGES if not v.get(lang)]
        if missing:
            raise ValueError(f"names lack the languages {missing}")
        return v

    @model_validator(mode="after")
    def _state_and_technologies(self) -> CountryEntry:
        if self.state == "in_preparation" and self.technologies:
            raise ValueError("a country in preparation lists no evaluable technology")
        return self


class Registry(_Model):
    bundle_kind: Literal["synthetic", "real"]
    note: str | None = None
    countries: list[CountryEntry]

    @model_validator(mode="after")
    def _unique(self) -> Registry:
        for attr in ("iso3", "slug"):
            values = [getattr(c, attr) for c in self.countries]
            if len(set(values)) != len(values):
                raise ValueError(f"duplicate {attr} in the registry")
        return self


# ---- world_metric.json ---------------------------------------------------------------------------------------------------------


class MetricRow(_Model):
    status: Literal["value", "not_evaluable"]
    value: float | None
    n_members_found: int | None
    n_members_expected: int | None
    share_negative: Share | None
    share_positive: Share | None
    worst_case: float | None
    coverage_share: Share | None
    class_: str = Field(alias="class")

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @model_validator(mode="after")
    def _consistent(self) -> MetricRow:
        numeric = (
            self.value,
            self.n_members_found,
            self.n_members_expected,
            self.share_negative,
            self.share_positive,
            self.worst_case,
            self.coverage_share,
        )
        if self.status == "not_evaluable":
            if any(x is not None for x in numeric) or self.class_ != "not_evaluable":
                raise ValueError("a not evaluable row has null numbers and the class not_evaluable")
            return self
        if any(x is None for x in numeric):
            raise ValueError("a row with a value has every number")
        assert self.n_members_found is not None and self.n_members_expected is not None
        assert (
            self.share_negative is not None
            and self.share_positive is not None
            and self.value is not None
        )
        if not (0 < self.n_members_found <= self.n_members_expected):
            raise ValueError("members found must be between 1 and the expected count")
        if not math.isfinite(self.value):
            raise ValueError("the value must be finite")
        if self.share_negative + self.share_positive > 1.0 + TOLERANCE:
            raise ValueError("the shares of the two signs exceed one")
        for share in (self.share_negative, self.share_positive):
            count = share * self.n_members_found
            if abs(count - round(count)) > 1e-6:
                raise ValueError("a share is not a whole number of members")
        expected = agreement_class(self.share_negative, self.share_positive)
        if self.class_ != expected:
            raise ValueError(
                f"class {self.class_} disagrees with the rule of two thirds ({expected})"
            )
        return self


class WorldMetric(_Model):
    metric: Literal["delta_e_relative"]
    scenario: Literal["F0"]
    row_kind: Literal["ensemble"]
    note: str | None = None
    countries: dict[Iso3, dict[str, MetricRow]]

    @field_validator("countries")
    @classmethod
    def _selections(cls, v: dict[str, dict[str, MetricRow]]) -> dict[str, dict[str, MetricRow]]:
        for iso, rows in v.items():
            bad = [k for k in rows if k not in SELECTIONS]
            if bad:
                raise ValueError(f"{iso}: unknown selections {bad}")
        return v


# ---- world_fleet.json ----------------------------------------------------------------------------------------------------------

FLEET_TECHNOLOGIES = ("hydro", "solar", "wind")


class FleetRow(_Model):
    """Fleet risk of one country and technology: the median of `s_country` over the members, with the agreement class."""

    status: Literal["value", "not_evaluable"]
    value: float | None
    worst_case: float | None
    n_members: int | None
    share_negative: Share | None
    share_positive: Share | None
    reason: str | None
    class_: str = Field(alias="class")

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @model_validator(mode="after")
    def _consistent(self) -> FleetRow:
        numeric = (
            self.value,
            self.worst_case,
            self.n_members,
            self.share_negative,
            self.share_positive,
        )
        if self.status == "not_evaluable":
            if any(x is not None for x in numeric) or self.class_ != "not_evaluable":
                raise ValueError("a not evaluable row has null numbers and the class not_evaluable")
            return self
        if any(x is None for x in numeric) or self.reason is not None:
            raise ValueError("a row with a value has every number and no reason")
        assert self.n_members is not None and self.value is not None
        assert self.share_negative is not None and self.share_positive is not None
        if self.n_members < 1 or not math.isfinite(self.value):
            raise ValueError("a row with a value needs members and a finite value")
        if self.share_negative + self.share_positive > 1.0 + TOLERANCE:
            raise ValueError("the shares of the two signs exceed one")
        for share in (self.share_negative, self.share_positive):
            count = share * self.n_members
            if abs(count - round(count)) > 1e-6:
                raise ValueError("a share is not a whole number of members")
        expected = agreement_class(self.share_negative, self.share_positive)
        if self.class_ != expected:
            raise ValueError(
                f"class {self.class_} disagrees with the rule of two thirds ({expected})"
            )
        return self


class WorldFleet(_Model):
    metric: Literal["s_country"]
    row_kind: Literal["ensemble"]
    note: str | None = None
    countries: dict[Iso3, dict[str, FleetRow]]

    @field_validator("countries")
    @classmethod
    def _technologies(cls, v: dict[str, dict[str, FleetRow]]) -> dict[str, dict[str, FleetRow]]:
        for iso, rows in v.items():
            bad = [k for k in rows if k not in FLEET_TECHNOLOGIES]
            if bad or set(rows) != set(FLEET_TECHNOLOGIES):
                raise ValueError(f"{iso}: the technologies must be exactly {FLEET_TECHNOLOGIES}")
        return v


# ---- climate_figures_<ISO>.json -----------------------------------------------------------------------------------------------

CLIMATE_VARIABLES = ("solar", "wind", "temperature")


class ClimateFigure(_Model):
    """One image of F4 (`climate_maps`): the change of one variable by SSP and window against 1995-2014, ensemble mean, with dots
    where fewer than `agreement_threshold` of the models agree on the sign. The pixels are those of the official figure."""

    variable: Literal["solar", "wind", "temperature"]
    file: str = Field(pattern=r"^[A-Za-z0-9_.-]+\.webp$")
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    agreement_threshold: float = Field(gt=0, le=1)
    windows: list[str] = Field(min_length=1)
    sensitivity_window: str
    source_title: str
    source_subtitle: str

    @model_validator(mode="after")
    def _window(self) -> ClimateFigure:
        if self.sensitivity_window not in self.windows:
            raise ValueError("the sensitivity window must be one of the windows")
        return self


class ClimateFigures(_Model):
    country: Iso3
    figures: list[ClimateFigure]

    @model_validator(mode="after")
    def _variables(self) -> ClimateFigures:
        if sorted(f.variable for f in self.figures) != sorted(CLIMATE_VARIABLES):
            raise ValueError(f"the figures must be exactly one per variable {CLIMATE_VARIABLES}")
        return self


# ---- boundaries.json -----------------------------------------------------------------------------------------------------------

CLIMATE_SSPS = ("ssp126", "ssp370", "ssp585")


class ClimateLayers(_Model):
    """Ensemble-mean climate change of one country on the 0.05 degree grid of the forcing, one layer per variable and emission scenario
    (`change_<variable>_<ssp>`: percent for radiation and wind, kelvin for temperature) and the share of models that agree on its sign
    (`agree_<variable>_<ssp>`, from 0 to 1). Same cell layout as `CellLayers`; the window is 2041-2070 against 1995-2014."""

    country: Iso3
    step_deg: Literal[0.05]
    origin_lon: float
    origin_lat: float
    rows: Annotated[int, Field(gt=0)]
    cols: Annotated[int, Field(gt=0)]
    n_cells: Annotated[int, Field(gt=0)]
    index_file: str
    window: Literal["2041-2070"]
    agreement_threshold: Annotated[float, Field(gt=0.5, lt=1)]
    n_models: Annotated[int, Field(gt=1)]
    layers: list[CellLayer]

    @model_validator(mode="after")
    def _shape(self) -> ClimateLayers:
        names = [layer.name for layer in self.layers]
        if len(set(names)) != len(names):
            raise ValueError("duplicate layer name")
        want = {
            f"{kind}_{v}_{ssp}"
            for kind in ("change", "agree")
            for v in CLIMATE_VARIABLES
            for ssp in CLIMATE_SSPS
        }
        if set(names) != want:
            raise ValueError("the layers must be change and agree for each variable and scenario")
        return self


class BoundaryCountry(_Model):
    iso3: Iso3
    names: dict[str, str]
    rings: list[list[tuple[float, float]]]

    @field_validator("rings")
    @classmethod
    def _rings(cls, v: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
        if not v:
            raise ValueError("a boundary needs at least one ring")
        for ring in v:
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("a ring is closed and has at least four points")
            if any(not (-180 <= lon <= 180 and -90 <= lat <= 90) for lon, lat in ring):
                raise ValueError("a point is outside longitude and latitude")
        return v


class Boundaries(_Model):
    note: str | None = None
    countries: list[BoundaryCountry]


# ---- parameters (D6: a live control stays inside its registered range) ---------------------------------------------------------


class Parameter(_Model):
    technology: Literal["solar", "wind"]
    name: str
    unit: str
    nominal: float
    minimum: float
    maximum: float
    source: str
    tier: Literal[1, 2, 3]

    @model_validator(mode="after")
    def _inside_range(self) -> Parameter:
        if not self.minimum <= self.nominal <= self.maximum:
            raise ValueError(f"{self.name}: the nominal value is outside its registered range")
        return self


class FixedParameter(_Model):
    """A parameter the central case holds fixed (no registered range): the browser needs it to compute the LCOE, and may not change it."""

    technology: Literal["solar", "wind"]
    name: Literal["opex_var_usd_per_mwh", "reference_project_mw"]
    unit: str
    value: float
    source: str
    tier: Literal[1, 2, 3]


class Parameters(_Model):
    countries: dict[Iso3, list[Parameter]]
    fixed: dict[Iso3, list[FixedParameter]]


# ---- country_tables_<ISO>.json and limitations.json (V3-05) --------------------------------------------------------------------

TABS = ("overview", "fleet_gap", "potential", "expansion")
Cell = str | int | float | bool | None


class TableColumn(_Model):
    name: str
    unit: str | None = None


class Table(_Model):
    """A table of one tab, copied from one source file of the official round with its nulls and states kept as they are."""

    id: Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
    tab: Literal["overview", "fleet_gap", "potential", "expansion"]
    state: Literal["value", "empty"]
    source_file: str
    source_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    columns: list[TableColumn]
    rows: list[list[Cell]]

    @model_validator(mode="after")
    def _shape(self) -> Table:
        width = len(self.columns)
        if len({c.name for c in self.columns}) != width:
            raise ValueError(f"{self.id}: duplicate column")
        if any(len(r) != width for r in self.rows):
            raise ValueError(f"{self.id}: a row does not have one cell per column")
        if any(isinstance(c, float) and not math.isfinite(c) for r in self.rows for c in r):
            raise ValueError(f"{self.id}: a cell is not finite (null is null)")
        if (self.state == "empty") != (not self.rows):
            raise ValueError(f"{self.id}: state and rows disagree")
        return self


class CountryTables(_Model):
    country: Iso3
    tables: list[Table]

    @model_validator(mode="after")
    def _unique(self) -> CountryTables:
        ids = [t.id for t in self.tables]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate table id")
        return self


class LimitationItem(_Model):
    id: Annotated[str, Field(pattern=r"^L-\d{3}$")]
    tabs: list[Literal["overview", "fleet_gap", "potential", "expansion", "cost"]]
    text: str


class Limitations(_Model):
    source: str
    items: list[LimitationItem]


# ---- regions_<ISO>.json: outlines of the M2 regions (V3-11) -------------------------------------------------------------------


class RegionOutline(_Model):
    """One M2 region (GADM level 1). `rings` are those of the Natural Earth admin 1 unit matched by an exact code; a region without an
    exact match has `status` other than `matched` and no rings: it stays in the tables and is not drawn, and nothing is merged or invented."""

    region_gid: str
    name: str
    status: Literal["matched", "unmatched", "ambiguous", "shared"]
    rings: list[list[tuple[float, float]]]

    @model_validator(mode="after")
    def _rings(self) -> RegionOutline:
        if (self.status == "matched") != bool(self.rings):
            raise ValueError(f"{self.region_gid}: rings exist exactly when the region is matched")
        for ring in self.rings:
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("a ring is closed and has at least four points")
            if any(not (-180 <= lon <= 180 and -90 <= lat <= 90) for lon, lat in ring):
                raise ValueError("a point is outside longitude and latitude")
        return self


class RegionOutlines(_Model):
    country: Iso3
    regions: list[RegionOutline]

    @model_validator(mode="after")
    def _unique(self) -> RegionOutlines:
        gids = [r.region_gid for r in self.regions]
        if len(set(gids)) != len(gids):
            raise ValueError("duplicate region")
        return self


# ---- cell layers (float32, candidate cells only) and supply bins (V3-06) -----------------------------------------------------------


class CellLayer(_Model):
    """One value per candidate cell, in the order of the index file: little-endian float32 in a binary file of `4 * n_cells` bytes."""

    name: str
    file: str
    dtype: Literal["float32"]
    unit: str
    null_value: float | None = None

    @field_validator("name")
    @classmethod
    def _no_restricted_field(cls, v: str) -> str:
        if FORBIDDEN_CELL_FIELDS.match(v):
            raise ValueError(
                f"{v} reproduces a restricted source cell by cell and is not allowed (D2 option B)"
            )
        return v


class CellLayers(_Model):
    """Layers of one country and technology on a regular 0.05 degree grid. Only candidate cells are stored: `index_file` holds, as
    little-endian int32, the flat position `row * cols + col` of each cell (increasing), with row 0 at the north edge `origin_lat`
    and column 0 at the west edge `origin_lon`."""

    country: Iso3
    technology: Literal["solar", "wind"]
    step_deg: Literal[0.05]
    origin_lon: float
    origin_lat: float
    rows: Annotated[int, Field(gt=0)]
    cols: Annotated[int, Field(gt=0)]
    n_cells: Annotated[int, Field(gt=0)]
    index_file: str
    layers: list[CellLayer]
    supply_bins_file: str

    @model_validator(mode="after")
    def _shape(self) -> CellLayers:
        if self.n_cells > self.rows * self.cols:
            raise ValueError("more cells than the grid holds")
        names = [layer.name for layer in self.layers]
        if len(set(names)) != len(names):
            raise ValueError("duplicate layer name")
        return self


SUPPLY_BIN_COLUMNS = (
    "land_scenario",
    "member",
    "cf",
    "dist_sub_km",
    "degradation_low",
    "degradation_high",
    "capacity_mw",
)


class SupplyBins(_Model):
    """Capacity only in bins (D2): each row sums the capacity of the cells of one land scenario and member that share a bin of capacity
    factor, distance to the substation and degradation bounds; `cf` and `dist_sub_km` are the capacity-weighted means of the bin."""

    country: Iso3
    technology: Literal["solar", "wind"]
    cf_step: float
    dist_step_km: float
    columns: list[str]
    rows: list[list[str | float]]

    @model_validator(mode="after")
    def _shape(self) -> SupplyBins:
        if tuple(self.columns) != SUPPLY_BIN_COLUMNS:
            raise ValueError(f"columns must be {SUPPLY_BIN_COLUMNS}")
        if not self.rows:
            raise ValueError("no bin")
        for row in self.rows:
            land, member, cf, dist, low, high, cap = row
            if not (isinstance(land, str) and isinstance(member, str)):
                raise TypeError("land scenario and member are text")
            numbers = (cf, dist, low, high, cap)
            if any(isinstance(x, str) or not math.isfinite(x) for x in numbers):
                raise ValueError("a bin holds a number that is missing or not finite")
            if not (0 < cf <= 1) or dist < 0 or not (0 <= low <= high < 1) or cap <= 0:
                raise ValueError("a bin is outside its physical range")
        return self


# ---- manifest.json -------------------------------------------------------------------------------------------------------------


class FileEntry(_Model):
    path: str
    bytes: Annotated[int, Field(ge=0, le=MAX_FILE_BYTES)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    licence: str
    attribution: str


class SourceEntry(_Model):
    name: str
    licence: str
    attribution: str
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


class Manifest(_Model):
    contract_version: Literal["1.6.0"]
    bundle_version: str
    bundle_kind: Literal["synthetic", "real"]
    official_round: str | None
    methodology_version: str | None
    code_commit: str | None
    files: list[FileEntry]
    sources: list[SourceEntry]

    @model_validator(mode="after")
    def _kind_and_size(self) -> Manifest:
        if self.bundle_kind == "real" and not (
            self.official_round and self.methodology_version and self.code_commit
        ):
            raise ValueError(
                "a real bundle names the official round, the methodology version and the code commit"
            )
        if self.bundle_kind == "synthetic" and self.official_round:
            raise ValueError("a synthetic bundle names no official round")
        if sum(f.bytes for f in self.files) > MAX_BUNDLE_BYTES:
            raise ValueError("the bundle exceeds its size limit")
        paths = [f.path for f in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("duplicate file in the manifest")
        return self
