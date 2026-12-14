"""Table stems and row models of F7 (schema 1.1). A value that is not available is null with its state, never zero."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "1.1"
PHASE = "climate_evaluation"

# the axes of a metric; `not_applicable` where the source table does not have the axis
AXES = ("technology", "fleet_scenario", "land_scenario", "cost_scenario", "pooling", "rule", "region", "stage", "channel", "component")
MEMBER_AXES = ("ghm", "gcm", "ssp")
NOT_APPLICABLE = "not_applicable"
NATIONAL = "national"
REFERENCE = "m0"

STATE_EVALUATED = "evaluated"
STATE_NO_VALUE = "not_evaluable"
SUMMARY_OK = "summarised"
SUMMARY_NO_VALID = "no_valid_member"
SUMMARY_NOT_COMPARABLE = "not_comparable"

TABLE_MEMBERS = "f7_members"
TABLE_ENSEMBLE = "f7_ensemble"
TABLE_CATALOG = "f7_catalog"
TABLE_STATES = "f7_hypothesis_states"
PROVENANCE_STEM = "f7_provenance"


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MemberValueRow(_Row):
    country_code: str
    metric_id: str
    technology: str
    fleet_scenario: str
    land_scenario: str
    cost_scenario: str
    pooling: str
    rule: str
    region: str
    stage: str
    channel: str
    component: str
    ghm: str
    gcm: str
    ssp: str
    value: float | None
    unit: str
    state: str
    denominator: float | None
    source_table: str
    source_field: str


class EnsembleRow(_Row):
    """Summary of the valid members of one metric and axis combination. No probability and no interval: an ensemble of opportunity."""

    country_code: str
    metric_id: str
    technology: str
    fleet_scenario: str
    land_scenario: str
    cost_scenario: str
    pooling: str
    rule: str
    region: str
    stage: str
    channel: str
    component: str
    unit: str
    n_expected: int
    n_present: int
    n_valid: int
    n_excluded: int
    state_counts: str  # `state=n` joined by ";"
    summary_status: str
    median: float | None
    min: float | None
    max: float | None
    range: float | None
    n_positive: int | None  # the sign counts are statistics too: null when the members are not comparable
    n_negative: int | None
    n_zero: int | None
    adverse_direction: str
    worst_value: float | None
    worst_member: str | None
    worst_excludes_unavailable: bool  # the worst value is over the valid members only


class CatalogRow(_Row):
    metric_id: str
    source_phase: str
    source_table: str
    source_field: str
    unit: str
    denominator: str | None
    adverse_direction: str
    justification: str
    valid_states: str
    coverage_target: str | None


class StateRow(_Row):
    """A decision or evaluation status copied as the producing phase wrote it."""

    country_code: str
    source_table: str
    technology: str
    scenario: str
    item: str
    value: str
    reason: str | None
