"""Computational check that the corners `S15` and `S16` bound the LCOE over the ranges that are loaded (M-F6-13).

For a cell with plant power `P`, annual energy `E`, grid efficiency `eta` and degradation `d`, the kernel (`kernel.py`) is

    LCOE = opex_var + P * [ M + K*f*a_o(r, n) ] / ( E * eta * a_e(r, d, n) ),

with `K = 1000*capex`, `f = opex_fixed_frac`, `M = K + G`, `G >= 0` the connection term (bay, line and road over `P_ref`), `a_o = sum_t (1 + r)^-t` and
`a_e = sum_t (1 - d)^(t-1) (1 + r)^-t`. The LCOE is increasing in the CAPEX, the fixed O&M, the line cost, the bay cost, the grid tortuosity and the degradation
weight on their whole domain, because every one of them enters the numerator with a non-negative coefficient or lowers `a_e` or `eta` (domain conditions,
`structure`). The WACC and the lifetime move the numerator and the denominator together, so they need a condition (`M >= K` is the only fact used about the cell):

  - WACC: `d ln(LCOE)/dr >= 0` holds when `|a_e'|/a_e >= f*|a_o'|/(1 + f*a_o)`, for every `n`, `d` and `f` of the ranges (`wacc`);
  - lifetime: `LCOE(n + 1) <= LCOE(n)` holds when `f*a_e(n) <= (1 + f*a_o(n))*(1 - d)^n`, for every `r`, `d` and `f` of the ranges (`lifetime`).

Both are evaluated here on the loaded ranges (a dense grid in `r`, every integer lifetime, a grid in `d` over each pair of degradation bounds, the two ends of
`f`). Numerical sweeps of the kernel itself complete the check (`sweeps`) and never replace it. If a condition fails, the corners are not exact limits and
F6 refuses to run (`resolve_technology_costs`). The module is pure: it reads no file.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from geofrea.lcoe_modeling.kernel import (
    ENERGY_PARAMETER_KEY,
    KERNEL_PARAMETER_KEYS,
    CellInputs,
    SampleInputs,
    lcoe_block,
)
from geofrea.lcoe_modeling.scenarios import SCENARIO_PARAMETERS, ParameterRange, limits

RATE_GRID_POINTS = 1001
DEGRADATION_GRID_POINTS = 9  # per pair of bounds
SWEEP_POINTS = 21
SWEEP_TOLERANCE = 1e-12  # relative slack of the numerical sweeps


@dataclass(frozen=True)
class Condition:
    """One checked condition: its name, whether it holds on the loaded ranges, its smallest margin (the condition holds when it is >= 0) and a note."""

    name: str
    holds: bool
    margin: float
    detail: str
    blocking: bool = True  # an informative condition never stops the run


@dataclass(frozen=True)
class EnvelopeReport:
    """The conditions checked for one technology."""

    conditions: tuple[Condition, ...]

    @property
    def holds(self) -> bool:
        return all(c.holds for c in self.conditions if c.blocking)

    @property
    def failures(self) -> list[str]:
        return [f"{c.name}: {c.detail}" for c in self.conditions if c.blocking and not c.holds]

    def as_dict(self) -> dict[str, object]:
        return {c.name: {"holds": c.holds, "margin": c.margin, "detail": c.detail, "blocking": c.blocking} for c in self.conditions}


def _integer_lifetimes(rng: ParameterRange) -> list[int] | None:
    """The whole years of the lifetime range, or None when a bound is not a whole number."""
    if rng.low != int(rng.low) or rng.high != int(rng.high):
        return None
    return list(range(int(rng.low), int(rng.high) + 1))


def _degradation_grid(pairs: Sequence[tuple[float, float]]) -> np.ndarray:
    values = [np.linspace(lo, hi, DEGRADATION_GRID_POINTS) for lo, hi in pairs]
    return np.unique(np.concatenate(values)) if values else np.zeros(1)


def _annuities(r: np.ndarray, d: np.ndarray, n: int) -> tuple[np.ndarray, ...]:
    """`a_o`, `a_o'`, `a_e` and `a_e'` (derivatives in `r`) for lifetime `n`, on the grid `(r, d)`; shapes `(R, 1)` and `(R, D)`."""
    t = np.arange(1, n + 1, dtype="float64")[:, None, None]
    r3 = r[None, :, None]
    d3 = d[None, None, :]
    disc = (1.0 + r3) ** (-t)
    keep = (1.0 - d3) ** (t - 1.0)
    a_o = disc.sum(axis=0)[:, :1]
    a_o_dr = (-t * disc / (1.0 + r3)).sum(axis=0)[:, :1]
    a_e = (keep * disc).sum(axis=0)
    a_e_dr = (-t * keep * disc / (1.0 + r3)).sum(axis=0)
    return a_o, a_o_dr, a_e, a_e_dr


def _structure(ranges: Mapping[str, ParameterRange], pairs: Sequence[tuple[float, float]], alpha: float, p_ref: float) -> Condition:
    problems = []
    for p in SCENARIO_PARAMETERS:
        rng = ranges[p.key]
        if p.key == "degradation_weight":
            if rng.low < 0 or rng.high > 1:
                problems.append(f"{p.key} range [{rng.low}, {rng.high}] outside [0, 1]")
        elif p.key == "discount_rate":
            if rng.low <= -1:
                problems.append(f"{p.key} range reaches {rng.low}, not above -1")
        elif rng.low < 0:
            problems.append(f"{p.key} range reaches {rng.low}, below zero")
    for lo, hi in pairs:
        if not 0 <= lo <= hi < 1:
            problems.append(f"degradation bounds ({lo}, {hi}) do not satisfy 0 <= low <= high < 1")
    if alpha < 0:
        problems.append(f"transmission_loss_per_km {alpha} is negative")
    if p_ref <= 0:
        problems.append(f"reference_project_mw {p_ref} is not positive")
    return Condition(
        "structure",
        not problems,
        0.0 if not problems else -1.0,
        "CAPEX, fixed O&M, line, bay, tortuosity and degradation enter the numerator with a non-negative coefficient or lower a_e or eta: domain conditions "
        + ("hold" if not problems else "fail: " + "; ".join(problems)),
    )


def _wacc(ranges: Mapping[str, ParameterRange], pairs: Sequence[tuple[float, float]]) -> Condition:
    lifetimes = _integer_lifetimes(ranges["lifetime_years"])
    if lifetimes is None:
        return Condition("wacc", False, -1.0, "the lifetime range has a bound that is not a whole number of years")
    rate, fixed = ranges["discount_rate"], ranges["opex_fixed_frac"]
    r = np.linspace(rate.low, rate.high, RATE_GRID_POINTS)
    d = _degradation_grid(pairs)
    margin = np.inf
    for n in lifetimes:
        a_o, a_o_dr, a_e, a_e_dr = _annuities(r, d, n)
        for f in (fixed.low, fixed.high):
            g = np.abs(a_e_dr) / a_e - f * np.abs(a_o_dr) / (1.0 + f * a_o)
            margin = min(margin, float(g.min()))
    return Condition(
        "wacc",
        margin >= 0.0,
        margin,
        f"|a_e'|/a_e - f|a_o'|/(1 + f a_o) over r in [{rate.low}, {rate.high}] ({RATE_GRID_POINTS} points), n in {lifetimes[0]}..{lifetimes[-1]}, "
        f"{len(d)} degradation values, f at both ends: smallest value {margin:.6g}",
    )


def _lifetime(ranges: Mapping[str, ParameterRange], pairs: Sequence[tuple[float, float]]) -> Condition:
    lifetimes = _integer_lifetimes(ranges["lifetime_years"])
    if lifetimes is None:
        return Condition("lifetime", False, -1.0, "the lifetime range has a bound that is not a whole number of years")
    rate, fixed = ranges["discount_rate"], ranges["opex_fixed_frac"]
    r = np.linspace(rate.low, rate.high, RATE_GRID_POINTS)
    d = _degradation_grid(pairs)
    margin = np.inf
    for n in lifetimes[:-1]:
        a_o, _, a_e, _ = _annuities(r, d, n)
        keep_n = (1.0 - d[None, :]) ** n
        for f in (fixed.low, fixed.high):
            h = (1.0 + f * a_o) * keep_n - f * a_e
            margin = min(margin, float(h.min()))
    if len(lifetimes) < 2:
        return Condition("lifetime", True, 0.0, "the lifetime range is one value: nothing to order")
    return Condition(
        "lifetime",
        margin >= 0.0,
        margin,
        f"(1 + f a_o(n))(1 - d)^n - f a_e(n) for n in {lifetimes[0]}..{lifetimes[-1] - 1} (each step to n + 1), r in [{rate.low}, {rate.high}], "
        f"{len(d)} degradation values, f at both ends: smallest value {margin:.6g}",
    )


def _one_sided(ranges: Mapping[str, ParameterRange]) -> Condition:
    problems = []
    for p in SCENARIO_PARAMETERS:
        if p.one_sided:
            favorable, _ = limits(p, ranges[p.key])
            if ranges[p.key].nominal != favorable:
                problems.append(f"{p.key}: nominal {ranges[p.key].nominal} is not the favorable limit {favorable}")
    return Condition(
        "nominal_at_favorable_limit",
        not problems,
        0.0 if not problems else -1.0,
        "the lifetime and the degradation have their nominal value at the favorable limit" if not problems else "; ".join(problems) + " (the swing stays adverse minus nominal; the rest of the envelope is in interaction_residual)",
        blocking=False,
    )


def _probe_cells(pairs: Sequence[tuple[float, float]]) -> CellInputs:
    rows = [(lo, hi, dist) for lo, hi in pairs for dist in (0.0, 40.0, 400.0)]
    n = len(rows)
    return CellInputs(
        p_mw=np.full(n, 3.0),
        dist_sub_km=np.array([r[2] for r in rows]),
        dist_road_km=np.array([r[2] / 4.0 for r in rows]),
        energy_mwh=np.full(n, 3.0 * 2200.0),
        energy_offset=np.ones(n),
        energy_slope=np.zeros(n),
        degradation_low=np.array([r[0] for r in rows]),
        degradation_high=np.array([r[1] for r in rows]),
    )


def sweeps(
    ranges: Mapping[str, ParameterRange],
    nominal: Mapping[str, float],
    energy_key: str,
    pairs: Sequence[tuple[float, float]],
) -> Condition:
    """Numerical complement: each parameter swept over its range on the kernel, the others at the nominal vector, at all-favorable and at all-adverse.

    The LCOE must not move against the direction of the parameter by more than `SWEEP_TOLERANCE` (relative). This never replaces the conditions above.
    """
    cells = _probe_cells(pairs)
    base = {k: float(nominal[k]) for k in KERNEL_PARAMETER_KEYS}
    base[ENERGY_PARAMETER_KEY] = float(nominal[energy_key])
    contexts = {"nominal": dict(base)}
    for name, side in (("favorable", 0), ("adverse", 1)):
        contexts[name] = {**base, **{p.key: limits(p, ranges[p.key])[side] for p in SCENARIO_PARAMETERS}}
    worst = 0.0
    failures: list[str] = []
    for p in SCENARIO_PARAMETERS:
        rng = ranges[p.key]
        if p.key == "lifetime_years":
            lifetimes = _integer_lifetimes(rng)
            grid = np.array(lifetimes if lifetimes else [rng.low, rng.high], dtype="float64")
        else:
            grid = np.linspace(rng.low, rng.high, SWEEP_POINTS)
        for name, context in contexts.items():
            values = {k: np.full(len(grid), v) for k, v in context.items()}
            values[p.key] = grid
            block = lcoe_block(cells, SampleInputs.from_mapping(values, len(grid)))
            step = np.diff(block, axis=1) * p.direction
            scale = np.maximum(np.abs(block[:, :-1]), 1.0)
            against = float((-step / scale).max()) if step.size else 0.0
            worst = max(worst, against)
            if against > SWEEP_TOLERANCE:
                failures.append(f"{p.key} against its direction by {against:.3g} (relative) with the others at {name}")
    return Condition(
        "sweeps",
        not failures,
        -worst,
        f"kernel swept on {SWEEP_POINTS} points per parameter in three contexts over {len(cells)} probe cells: "
        + ("no move against the direction of any parameter" if not failures else "; ".join(failures)),
    )


def verify_envelope(
    ranges: Mapping[str, ParameterRange],
    nominal: Mapping[str, float],
    energy_key: str,
    degradation_pairs: Sequence[tuple[float, float]],
) -> EnvelopeReport:
    """Check the conditions under which `S15` and `S16` bound every scenario of the ranges.

    Implements: M-F6-13.

    Args:
        ranges: The range of each of the eight parameters, by kernel key.
        nominal: The nominal value of every kernel key and of `energy_key`.
        energy_key: The key of the energy parameter in `nominal`.
        degradation_pairs: Every `(low, high)` pair of degradation bounds a cell can take (one pair, or one per thermal zone).
    """
    pairs = [(float(lo), float(hi)) for lo, hi in dict.fromkeys(degradation_pairs)]
    structure = _structure(
        ranges, pairs, float(nominal["transmission_loss_per_km"]), float(nominal["reference_project_mw"])
    )
    conditions = [structure, _one_sided(ranges)]
    if structure.holds:
        conditions += [_wacc(ranges, pairs), _lifetime(ranges, pairs), sweeps(ranges, nominal, energy_key, pairs)]
    return EnvelopeReport(tuple(conditions))
