"""Row schemas and schema version of the F6 tables (A-07, M-F6-06; D-F6-013)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

LCOE_TABLE_SCHEMA_VERSION = "2.0"  # 2.0: the Latin hypercube draws are gone; deterministic cost scenarios, envelope and swings (M-F6-06, M-F6-13)


class LcoeSummaryRow(BaseModel):
    """LCOE of one cell in one member, USD2024/MWh, with the deterministic cost envelope.

    `lcoe_nominal` is scenario `S00`; `lcoe_envelope_low` and `lcoe_envelope_high` are `S15` (every parameter at its favorable limit) and `S16` (every
    parameter at its adverse limit). The eight `swing_*` columns are the individual effects (adverse minus favorable LCOE; adverse minus nominal for the
    lifetime and the degradation) and `interaction_residual` is `(S16 - S15)` minus their sum. A swing or the residual is null when a LCOE it uses is
    not finite (zero energy gives `+inf`, D-F6-007). `n_nonfinite` counts the non-finite scenarios of the cell. The envelope is deterministic, not a
    percentile or an interval of any probability.
    """

    model_config = ConfigDict(extra="forbid")

    cell_id: int
    member: str
    lcoe_nominal: float
    lcoe_envelope_low: float
    lcoe_envelope_high: float
    swing_capex: float | None
    swing_opex_fixed: float | None
    swing_wacc: float | None
    swing_lifetime: float | None
    swing_degradation: float | None
    swing_line_cost: float | None
    swing_bay_cost: float | None
    swing_grid_tortuosity: float | None
    interaction_residual: float | None
    n_nonfinite: int


class LcoeCfSensitivityRow(BaseModel):
    """The LCOE of one cell in one member at the two ends of the range of `gamma` (PV) or `eta_loss` (wind), every other parameter nominal (M-F6-13, U-03).

    `cf_at_x_min` and `cf_at_x_max` are the capacity factors at the lower and the upper end of the range of the energy parameter (the table metadata names
    the parameter and gives its values). This is a capacity-factor sensitivity, separate from the cost envelope.
    """

    model_config = ConfigDict(extra="forbid")

    cell_id: int
    member: str
    lcoe_nominal: float
    cf_nominal: float
    cf_at_x_min: float
    cf_at_x_max: float
    lcoe_at_x_min: float
    lcoe_at_x_max: float


class LcoeScenarioRow(BaseModel):
    """One cost scenario of a technology and the complete parameter vector it uses (M-F6-13); the vector columns are the kernel keys and `energy_parameter`."""

    model_config = ConfigDict(extra="allow")

    scenario_id: str
    kind: str
    parameter: str | None
    bound: str | None
    side: str | None


class LcoeNominalRow(BaseModel):
    """The nominal LCOE (sample `s0`, no draws) of one cell in one member for a land scenario other than the central one (M-F6-06, D-F6-018)."""

    model_config = ConfigDict(extra="forbid")

    cell_id: int
    member: str
    lcoe_nominal: float


class SupplyCurveRow(BaseModel):
    """One step of the nominal supply curve of a member: cells in increasing nominal LCOE, with cumulative capacity and energy."""

    model_config = ConfigDict(extra="forbid")

    member: str
    rank: int
    cell_id: int
    lcoe_nominal: float
    cum_P_GW: float
    cum_E_TWh: float
