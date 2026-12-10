"""The deterministic cost scenarios of F6 and the summaries computed from them (M-F6-06, M-F6-13; U-03).

Cost uncertainty is reported as a deterministic envelope, never as a probability distribution. Eight parameters carry a range: the CAPEX, the
fixed O&M, the WACC, the lifetime, the degradation, the connection line cost, the connection bay cost and the grid tortuosity. The scenarios are:

  - `S00`, the nominal vector;
  - the one-at-a-time rows `S01` to `S14`: each parameter at the limit of its range that raises the LCOE (adverse) and, for the six parameters whose
    nominal value sits inside the range, at the limit that lowers it (favorable); the lifetime and the degradation have the nominal value at the favorable
    limit, so they have the adverse row only. A row equal to `S00` is not written (the Indian line cost, whose lower limit is its nominal value);
  - `S15`, every parameter at its favorable limit, and `S16`, every parameter at its adverse limit.

`S15` and `S16` bound every scenario inside the box of the ranges when the LCOE is monotone in each parameter there; `monotonicity.py` checks the
sufficient conditions on the ranges that are loaded, and the pipeline refuses to run when one fails. The envelope is deterministic: it is not a
percentile, a confidence interval or a prediction interval.

The eight individual effects (swings) are the LCOE at the adverse limit minus the LCOE at the favorable limit (the nominal value, for the lifetime and the
degradation, and for a parameter whose favorable row coincides with `S00`). `interaction_residual` is the width of the envelope, `S16 - S15`, minus
their sum. `gamma` and `eta_loss` stay at their central value here; their range is a separate capacity-factor sensitivity (`cf_sensitivity.py`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from geofrea.lcoe_modeling.kernel import (
    ENERGY_PARAMETER_KEY,
    KERNEL_PARAMETER_KEYS,
    SampleInputs,
)

NOMINAL_ID = "S00"
ENVELOPE_LOW_ID = "S15"  # every parameter at its favorable limit
ENVELOPE_HIGH_ID = "S16"  # every parameter at its adverse limit
KIND_NOMINAL = "nominal"
KIND_ONE_AT_A_TIME = "one_at_a_time"
KIND_CORNER_FAVORABLE = "corner_favorable"
KIND_CORNER_ADVERSE = "corner_adverse"
FAVORABLE = "favorable"
ADVERSE = "adverse"
ENVELOPE_TOLERANCE = 1e-12  # relative slack for the rounding of the check that S15 and S16 bound every scenario

SCENARIO_COLUMNS = ("scenario_id", "kind", "parameter", "bound", "side", *KERNEL_PARAMETER_KEYS, ENERGY_PARAMETER_KEY)


class ScenarioError(ValueError):
    """A range cannot define the scenarios (a range is absent, or the nominal value lies outside it)."""


@dataclass(frozen=True)
class ParameterRange:
    """One parameter of the cost scenarios: its nominal value and the limits of its range (U-05)."""

    name: str
    nominal: float
    low: float
    high: float
    distribution: str = "uniform"

    def __post_init__(self) -> None:
        if not self.low <= self.nominal <= self.high:
            raise ScenarioError(f"{self.name}: nominal {self.nominal} lies outside [{self.low}, {self.high}]")


@dataclass(frozen=True)
class ScenarioParameter:
    """One of the eight parameters: the kernel key, the summary column of its swing, the direction in which it moves the LCOE and its kind of range."""

    key: str
    swing: str
    direction: int  # +1: the LCOE rises with the parameter; -1: it falls
    one_sided: bool  # the nominal value is the favorable limit: only the adverse row exists and the swing is adverse minus nominal


SCENARIO_PARAMETERS: tuple[ScenarioParameter, ...] = (
    ScenarioParameter("capex_usd_per_kw", "swing_capex", +1, False),
    ScenarioParameter("opex_fixed_frac", "swing_opex_fixed", +1, False),
    ScenarioParameter("discount_rate", "swing_wacc", +1, False),
    ScenarioParameter("lifetime_years", "swing_lifetime", -1, True),
    ScenarioParameter("degradation_weight", "swing_degradation", +1, True),
    ScenarioParameter("line_cost_usd_per_km", "swing_line_cost", +1, False),
    ScenarioParameter("bay_cost_usd", "swing_bay_cost", +1, False),
    ScenarioParameter("tortuosity_grid", "swing_grid_tortuosity", +1, False),
)
SCENARIO_KEYS = tuple(p.key for p in SCENARIO_PARAMETERS)
SWING_COLUMNS = tuple(p.swing for p in SCENARIO_PARAMETERS)


def limits(parameter: ScenarioParameter, rng: ParameterRange) -> tuple[float, float]:
    """`(favorable, adverse)` limits of the range of `parameter`."""
    if parameter.direction > 0:
        return rng.low, rng.high
    return rng.high, rng.low


def build_scenarios(
    ranges: Mapping[str, ParameterRange], nominal: Mapping[str, float], energy_key: str
) -> pd.DataFrame:
    """The scenario table of one technology: one row per scenario, with the complete parameter vector it uses.

    Implements: M-F6-13.

    Args:
        ranges: The range of each of the eight parameters, by kernel key.
        nominal: The nominal value of every kernel key and of `energy_key`.
        energy_key: The parameter that scales the stored energy (`gamma` or `eta_loss`); it stays at its nominal value in every scenario.

    Returns:
        One row per scenario, in the order `S00`, `S01` to `S14` (those that are not equal to `S00`), `S15`, `S16`; the columns are `SCENARIO_COLUMNS`
        (the energy parameter is `energy_parameter`).

    A one-sided parameter has the adverse row only and its swing is the adverse LCOE minus the nominal one (D3), whether or not its nominal value sits at the
    favorable limit (it does for the lifetime and the degradation of BRA, PRT and IND, which `monotonicity.py` reports; the synthetic country ZZZ has an
    interior lifetime, and then the favorable part of the envelope is in `interaction_residual`).

    Raises:
        ScenarioError: a range is absent or disagrees with the nominal vector.
    """
    missing = [k for k in SCENARIO_KEYS if k not in ranges]
    if missing:
        raise ScenarioError(f"no range for {missing}")
    base = {key: float(nominal[key]) for key in KERNEL_PARAMETER_KEYS}
    base[ENERGY_PARAMETER_KEY] = float(nominal[energy_key])
    for p in SCENARIO_PARAMETERS:
        if base[p.key] != ranges[p.key].nominal:
            raise ScenarioError(f"{p.key}: the nominal vector holds {base[p.key]} but the range says {ranges[p.key].nominal}")
    rows: list[dict[str, object]] = []

    def add(scenario_id: str, kind: str, parameter: str | None, bound: str | None, side: str | None, vector: Mapping[str, float]) -> None:
        rows.append({"scenario_id": scenario_id, "kind": kind, "parameter": parameter, "bound": bound, "side": side, **vector})

    add(NOMINAL_ID, KIND_NOMINAL, None, None, None, base)
    slot = 0
    for p in SCENARIO_PARAMETERS:
        favorable, adverse = limits(p, ranges[p.key])
        sides = ((ADVERSE, adverse),) if p.one_sided else ((FAVORABLE, favorable), (ADVERSE, adverse))
        for side, value in sides:
            slot += 1
            vector = {**base, p.key: float(value)}
            if vector == base:
                continue  # the limit is the nominal value: the row would repeat S00
            bound = "low" if value == ranges[p.key].low else "high"
            add(f"S{slot:02d}", KIND_ONE_AT_A_TIME, p.key, bound, side, vector)
    for scenario_id, kind, side in (
        (ENVELOPE_LOW_ID, KIND_CORNER_FAVORABLE, FAVORABLE),
        (ENVELOPE_HIGH_ID, KIND_CORNER_ADVERSE, ADVERSE),
    ):
        vector = dict(base)
        for p in SCENARIO_PARAMETERS:
            favorable, adverse = limits(p, ranges[p.key])
            vector[p.key] = float(favorable if side == FAVORABLE else adverse)
        add(scenario_id, kind, None, None, side, vector)
    table = pd.DataFrame(rows, columns=list(SCENARIO_COLUMNS))
    table["scenario_id"] = table["scenario_id"].astype(str)
    return table


def samples_from_scenarios(table: pd.DataFrame) -> SampleInputs:
    """Kernel samples from a scenario table: one sample per row, in row order."""
    values = {key: table[key].to_numpy(dtype="float64") for key in (*KERNEL_PARAMETER_KEYS, ENERGY_PARAMETER_KEY)}
    return SampleInputs.from_mapping(values, len(table))


@dataclass(frozen=True)
class ScenarioSummary:
    """Per cell of a block: the nominal LCOE, the envelope, the eight swings, the interaction residual and the count of non-finite scenarios."""

    nominal: np.ndarray
    envelope_low: np.ndarray
    envelope_high: np.ndarray
    swings: dict[str, np.ndarray]
    interaction_residual: np.ndarray
    n_nonfinite: np.ndarray


class EnvelopeError(RuntimeError):
    """A scenario of a cell falls outside `[S15, S16]`: the corners do not bound the LCOE, so the envelope is not exact (A-09, V-03)."""


def _row_of(table: pd.DataFrame, scenario_id: str) -> int | None:
    at = np.flatnonzero(table["scenario_id"].to_numpy() == scenario_id)
    return int(at[0]) if at.size else None


def swing_rows(table: pd.DataFrame) -> dict[str, tuple[int, int]]:
    """Per swing column, the table rows `(favorable, adverse)` whose difference is the swing; the favorable one is `S00` when the row is not written."""
    nominal_row = _row_of(table, NOMINAL_ID)
    out: dict[str, tuple[int, int]] = {}
    for p in SCENARIO_PARAMETERS:
        chosen: dict[str, int] = {}
        for i, (parameter, side) in enumerate(zip(table["parameter"], table["side"], strict=True)):
            if parameter == p.key:
                chosen[str(side)] = i
        out[p.swing] = (chosen.get(FAVORABLE, nominal_row), chosen.get(ADVERSE, nominal_row))
    return out


def check_envelope(block: np.ndarray, table: pd.DataFrame, member: str = "") -> None:
    """Every scenario of every cell lies in `[S15, S16]` (V-03); an infinite LCOE (zero energy) is allowed only above a finite or infinite floor.

    Raises:
        EnvelopeError: a scenario is below `S15` or above `S16` by more than the rounding slack.
    """
    low = block[:, _row_of(table, ENVELOPE_LOW_ID)][:, None]
    high = block[:, _row_of(table, ENVELOPE_HIGH_ID)][:, None]
    slack = ENVELOPE_TOLERANCE
    with np.errstate(invalid="ignore"):
        below = block < low - slack * np.abs(np.where(np.isfinite(low), low, 0.0)) - slack
        above = block > high + slack * np.abs(np.where(np.isfinite(high), high, 0.0)) + slack
    bad = below | above
    if bad.any():
        cell, scenario = np.argwhere(bad)[0]
        raise EnvelopeError(
            f"member {member}: scenario {table['scenario_id'].iloc[scenario]} of row {int(cell)} lies outside [{ENVELOPE_LOW_ID}, {ENVELOPE_HIGH_ID}] "
            f"({block[cell, scenario]!r} not in [{low[cell, 0]!r}, {high[cell, 0]!r}]): the envelope is not a bound"
        )


def summarize_scenarios(block: np.ndarray, table: pd.DataFrame) -> ScenarioSummary:
    """The summary of a block of LCOEs, shape `(C, S)` with the columns in the row order of `table`.

    Implements: M-F6-06, M-F6-13.

    A swing or the residual is NaN where one of the LCOEs it uses is not finite (a zero-energy cell has `+inf` in every scenario, and `inf - inf` is no
    difference); the nominal LCOE and the envelope keep their `+inf`. `n_nonfinite` counts the scenarios of the cell that are not finite.

    Raises:
        EnvelopeError: a scenario lies outside `[S15, S16]`.
    """
    if block.ndim != 2 or block.shape[1] != len(table):
        raise ScenarioError(f"the block has shape {block.shape} for {len(table)} scenarios")
    if np.isnan(block).any():
        raise ScenarioError("a NaN LCOE reached the summary (A-09)")
    check_envelope(block, table)
    nominal = block[:, _row_of(table, NOMINAL_ID)]
    low = block[:, _row_of(table, ENVELOPE_LOW_ID)]
    high = block[:, _row_of(table, ENVELOPE_HIGH_ID)]
    finite = np.isfinite(block)
    swings: dict[str, np.ndarray] = {}
    total = np.zeros(len(block))
    all_swings_finite = np.ones(len(block), dtype=bool)
    for column, (fav, adv) in swing_rows(table).items():
        ok = finite[:, fav] & finite[:, adv]
        with np.errstate(invalid="ignore"):
            swing = np.where(ok, block[:, adv] - block[:, fav], np.nan)
        swings[column] = swing
        all_swings_finite &= ok
        total += np.where(ok, swing, 0.0)
    ends_ok = np.isfinite(low) & np.isfinite(high)
    with np.errstate(invalid="ignore"):
        residual = np.where(ends_ok & all_swings_finite, (high - low) - total, np.nan)
    return ScenarioSummary(
        nominal=nominal,
        envelope_low=low,
        envelope_high=high,
        swings=swings,
        interaction_residual=residual,
        n_nonfinite=(~finite).sum(axis=1).astype("int64"),
    )
