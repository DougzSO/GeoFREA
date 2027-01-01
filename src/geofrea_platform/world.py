"""World-map metric (D1): `delta_e_relative` of `supply_gap_members`, scenario F0, ensemble rows (V3-05).

The class of a row comes from `contract.agreement_class` (rule U-09). Nothing is computed here beyond one division (the worst case
relative to the reference energy) and the capacity-weighted coverage of `solar_wind`, which is not a persisted row.
"""

from __future__ import annotations

import math

import pandas as pd

from geofrea_platform.contract import SELECTIONS, MetricRow, agreement_class

INCLUDED = "included"


def _num(x: object) -> float | None:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return float(x)  # type: ignore[arg-type]


def coverage_share(coverage: pd.DataFrame, technologies: tuple[str, ...]) -> float | None:
    """Share of installed capacity assessed in scenario F0: capacity `included` over the total, summed over `technologies`."""
    rows = coverage[(coverage["scenario"] == "F0") & coverage["technology"].isin(technologies)]
    if rows.empty:
        return None
    included = rows[rows["coverage_class"] == INCLUDED]["capacity_mw"].sum()
    total = rows.groupby("technology")["capacity_total_mw"].first().sum()
    return None if total <= 0 else float(included / total)


def metric_rows(
    members: pd.DataFrame, coverage: pd.DataFrame, country: pd.DataFrame
) -> dict[str, MetricRow]:
    """The three rows (`solar_wind`, `solar`, `wind`) of one country."""
    out: dict[str, MetricRow] = {}
    for selection in SELECTIONS:
        techs = ("solar", "wind") if selection == "solar_wind" else (selection,)
        status = country[(country["scenario"] == "F0") & (country["technology"] == selection)]
        row = members[
            (members["scenario"] == "F0")
            & (members["row_kind"] == "ensemble")
            & (members["technology"] == selection)
        ]
        evaluable = len(status) == 1 and status.iloc[0]["status"] == "evaluable" and len(row) == 1
        if not evaluable:
            out[selection] = MetricRow.model_validate(
                {
                    "status": "not_evaluable",
                    "value": None,
                    "n_members_found": None,
                    "n_members_expected": None,
                    "share_negative": None,
                    "share_positive": None,
                    "worst_case": None,
                    "coverage_share": None,
                    "class": "not_evaluable",
                }
            )
            continue
        r = row.iloc[0]
        neg, pos = float(r["share_negative"]), float(r["share_positive"])
        e_ref = float(r["e_ref_mwh_yr"])
        worst = float(r["delta_e_worst_mwh_yr"]) / e_ref if e_ref > 0 else None
        out[selection] = MetricRow.model_validate(
            {
                "status": "value",
                "value": float(r["delta_e_relative"]),
                "n_members_found": int(r["n_members_found"]),
                "n_members_expected": int(r["n_members_expected"]),
                "share_negative": neg,
                "share_positive": pos,
                "worst_case": worst,
                "coverage_share": coverage_share(coverage, techs),
                "class": agreement_class(neg, pos),
            }
        )
    return out
