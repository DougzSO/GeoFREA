"""Invented tables and region outlines for the synthetic bundle (V3-11): countries XAA and XBB.

    python scripts/platform/write_synthetic_tables.py web/synthetic_bundle

The tables go through the same builder as the real ones (`frame_to_table`), so they have the same columns, units, nulls and states. Every
number is invented (seeded), consistent with itself (ensemble rows are medians of member rows, deficits follow the regional sums) and
none comes from the thesis. XAA has hydro, solar and wind, four regions (one with no outline and one with no class) and four scenarios;
XBB has solar only: its wind and hydro are not evaluable and say why.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from write_synthetic_climate import write_climate

from geofrea_platform.bundle import write_synthetic_manifest
from geofrea_platform.contract import CountryTables, Parameters, RegionOutlines, WorldFleet
from geofrea_platform.tables import SPECS, frame_to_table
from geofrea_platform.world import fleet_rows, metric_rows

GCMS = ["gcm-a", "gcm-b", "gcm-c", "gcm-d", "gcm-e"]
SSPS = ["ssp126", "ssp370", "ssp585"]
SCENARIOS = ["F0", "F1", "F2", "F3"]
SHA = "0" * 64


def box(w: float, s: float, e: float, n: float) -> list[list[tuple[float, float]]]:
    return [[(w, n), (e, n), (e, s), (w, s), (w, n)]]


REGIONS = {
    "XAA": [
        ("XAA.1_1", "Region One", box(-60, 0, -45, 10), 12.0),
        ("XAA.2_1", "Region Two", box(-45, 0, -30, 10), 9.0),
        ("XAA.3_1", "Region Three", box(-60, -10, -45, 0), 7.0),
        ("XAA.4_1", "Region Four", [], 5.0),  # no exact code match: in the tables, not drawn
    ],
    "XBB": [("XBB.1_1", "Region A", [], 6.0), ("XBB.2_1", "Region B", [], 4.0)],
}
# which technologies each invented country can evaluate, and why not
TECH = {
    "XAA": {"solar": None, "wind": None, "hydro": None},
    "XBB": {"solar": None, "wind": "no_reference_cf", "hydro": "no_registered_association_limit"},
}


# Sorted relative changes of the 15 members of the scenario F0 of each invented selection: (worst, median, top). The shape fixes the
# number of members with a loss and with a gain, so the five classes of the world map all appear; the other scenarios scale them.
DESIGN = {
    ("XAA", "solar_wind"): (-0.074, -0.031, -0.004),  # every member a loss
    ("XAA", "solar"): (-0.049, -0.012, 0.020),  # ten losses
    ("XAA", "wind"): (-0.021, 0.018, 0.050),  # four losses, eleven gains
    ("XBB", "solar_wind"): (-0.030, -0.002, 0.030),  # eight losses, seven gains
    ("XBB", "solar"): (0.004, 0.026, 0.060),  # every member a gain
}
COVERAGE = {("XAA", "solar"): 0.71, ("XAA", "wind"): 0.40, ("XBB", "solar"): 0.55}
E_REF_PER_MW = {"solar": 8760 * 0.2, "wind": 8760 * 0.33}


def sorted_design(worst: float, median: float, top: float) -> np.ndarray:
    lower = worst + (median - worst) * np.arange(8) / 7
    upper = median + (top - median) * np.arange(1, 8) / 7
    return np.concatenate([lower, upper])


def build(iso: str, tech: str, rng: np.random.Generator) -> tuple[list[dict], list[dict]]:
    """Member rows (country) and region rows of one selection, for the four scenarios. Regional changes sum to the national one."""
    regs = REGIONS[iso]
    worst, median, top = DESIGN[(iso, tech)]
    members, regions = [], []
    for si, scenario in enumerate(SCENARIOS):
        scale = 1 + 0.15 * si
        rel = sorted_design(worst, median, top) * scale
        order = rng.permutation(15)
        techs = (
            tuple(t for t in ("solar", "wind") if TECH[iso][t] is None)
            if tech == "solar_wind"
            else (tech,)
        )
        cap = {
            g: sum(c * (1 if t == "solar" else 1.6) for t in techs) * (1 - 0.08 * si)
            for g, _, _, c in regs
        }
        e_ref = {
            g: sum(c * (1 if t == "solar" else 1.6) * E_REF_PER_MW[t] for t in techs)
            * (1 - 0.08 * si)
            for g, _, _, c in regs
        }
        e_tot = sum(e_ref.values())
        for k, (gcm, ssp) in enumerate((g, p) for g in GCMS for p in SSPS):
            total = rel[order[k]] * e_tot
            weights = np.array([e_ref[g] for g, *_ in regs]) / e_tot
            noise = rng.normal(0, abs(median) * 0.9 * e_tot / len(regs), len(regs))
            noise -= noise.mean()
            net = dict(zip([g for g, *_ in regs], total * weights + noise, strict=True))
            for g, name, _, _ in regs:
                loss = max(0.0, -net[g]) + 0.002 * e_ref[g]
                regions.append(
                    {
                        "technology": tech,
                        "scenario": scenario,
                        "row_kind": "member",
                        "region": name,
                        "region_gid": g,
                        "ghm": "not_applicable",
                        "gcm": gcm,
                        "ssp": ssp,
                        "n_units": int(cap[g] // 3) + 1,
                        "capacity_mw": cap[g],
                        "e_ref_mwh_yr": e_ref[g],
                        "delta_e_net_mwh_yr": net[g],
                        "gross_loss_mwh_yr": loss,
                        "gross_gain_mwh_yr": loss + net[g],
                        "regional_deficit_mwh_yr": max(0.0, -net[g]),
                    }
                )
            loss_total = sum(max(0.0, -v) + 0.002 * e_ref[g] for g, v in net.items())
            members.append(
                {
                    "technology": tech,
                    "scenario": scenario,
                    "row_kind": "member",
                    "ghm": "not_applicable",
                    "gcm": gcm,
                    "ssp": ssp,
                    "n_units": sum(int(cap[g] // 3) + 1 for g in cap),
                    "capacity_mw": sum(cap.values()),
                    "e_ref_mwh_yr": e_tot,
                    "delta_e_net_mwh_yr": sum(net.values()),
                    "gross_loss_mwh_yr": loss_total,
                    "gross_gain_mwh_yr": loss_total + sum(net.values()),
                    "national_deficit_mwh_yr": max(0.0, -sum(net.values())),
                    "sum_regional_deficits_mwh_yr": sum(max(0.0, -v) for v in net.values()),
                    "delta_e_relative": sum(net.values()) / e_tot,
                }
            )
    return members, regions


def member_rows(iso: str, rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    members, regions = [], []
    for country, tech in DESIGN:
        if country == iso:
            m, r = build(iso, tech, rng)
            members += m
            regions += r
    return pd.DataFrame(members), pd.DataFrame(regions)


def ensemble(frame: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Ensemble rows: the median of the members of each group, shares of negative and positive members, worst case."""
    out = []
    for keys, group in frame.groupby(by):
        row = dict(zip(by, keys if isinstance(keys, tuple) else (keys,), strict=True))
        numeric = group.select_dtypes("number")
        row.update(numeric.median().to_dict())
        d = group["delta_e_net_mwh_yr"]
        row["share_negative"] = float((d < 0).mean())
        row["share_positive"] = float((d > 0).mean())
        row["n_members_found"] = len(group)
        row["n_members_expected"] = 15
        row["delta_e_worst_mwh_yr"] = float(d.min())
        row["robust_sign"] = 1.0 if (d > 0).all() else -1.0 if (d < 0).all() else 0.0
        row["row_kind"] = "ensemble"
        out.append(row)
    return pd.DataFrame(out)


def regional_class(row: pd.Series) -> str | None:
    if row["region_gid"].endswith("3_1") and row["scenario"] == "F3":
        return None  # one invented region and scenario with no class, to exercise the null state
    if row["share_positive"] >= 2 / 3 - 1e-9:
        return "favourable"
    if row["share_negative"] >= 2 / 3 - 1e-9:
        return "adverse"
    return "indeterminate"


def tables_of(iso: str, seed: int) -> tuple[CountryTables, dict[str, pd.DataFrame]]:
    rng = np.random.default_rng(seed)
    members, regions = member_rows(iso, rng)
    ens = ensemble(members, ["technology", "scenario"])
    reg_ens = ensemble(regions, ["technology", "scenario", "region", "region_gid"])
    reg_ens["s_region"] = reg_ens["delta_e_net_mwh_yr"] / reg_ens["e_ref_mwh_yr"]
    reg_ens["regional_class"] = reg_ens.apply(regional_class, axis=1)
    derived = (
        reg_ens["technology"] == "solar_wind"
    )  # the sum of two technologies is an energy total: no index and no class
    reg_ens["s_region"] = reg_ens["s_region"].astype(object).where(~derived, None)
    reg_ens["regional_class"] = reg_ens["regional_class"].astype(object).where(~derived, None)
    frames: dict[str, pd.DataFrame] = {
        "supply_gap_members": pd.concat([members.assign(row_kind="member")], ignore_index=True),
        "supply_gap_ensemble": ens,
        "supply_gap_regions": reg_ens,
    }
    techs = [t for t in ("solar", "wind") if TECH[iso][t] is None]
    country = []
    for t in ("solar", "wind", "solar_wind"):
        ok = t == "solar_wind" or TECH[iso][t] is None
        for s in SCENARIOS:
            row = ens[(ens.technology == t) & (ens.scenario == s)]
            country.append(
                {
                    "technology": t,
                    "scenario": s,
                    "status": "evaluable" if ok and len(row) else "not_evaluable",
                    "reason": None if ok and len(row) else TECH[iso].get(t),
                    "n_units": None if not len(row) else row.iloc[0]["n_units"],
                    "capacity_mw": None if not len(row) else row.iloc[0]["capacity_mw"],
                    "e_ref_twh_yr": None if not len(row) else row.iloc[0]["e_ref_mwh_yr"] / 1e6,
                    "n_members_found": 15 if len(row) else None,
                    "n_members_expected": 15 if len(row) else None,
                    "energy_basis": "modelled_reference_energy",
                }
            )
    frames["supply_gap_country"] = pd.DataFrame(country)
    cov = []
    for t in ("solar", "wind"):
        for s in SCENARIOS:
            row = ens[(ens.technology == t) & (ens.scenario == s)]
            if not len(row):
                continue
            cap = row.iloc[0]["capacity_mw"]
            inc = COVERAGE[(iso, t)]
            for cls, share in (
                ("included", inc),
                ("no_region", (1 - inc) * 0.6),
                ("no_coordinates", (1 - inc) * 0.4),
            ):
                cov.append(
                    {
                        "technology": t,
                        "scenario": s,
                        "coverage_class": cls,
                        "n": 10,
                        "capacity_mw": cap / inc * share,
                        "n_total": 12,
                        "capacity_total_mw": cap / inc,
                        "share_n": share,
                        "share_capacity": share,
                    }
                )
    single = pd.DataFrame(cov)
    both = single.groupby(["scenario", "coverage_class"], as_index=False)[
        ["n", "capacity_mw", "n_total", "capacity_total_mw"]
    ].sum()
    both.insert(0, "technology", "solar_wind")
    both["share_n"] = both["n"] / both["n_total"]
    both["share_capacity"] = (
        both["capacity_mw"] / both["capacity_total_mw"]
    )  # the sum of the two technologies, in capacity
    cov = pd.concat([single, both], ignore_index=True)
    frames["supply_gap_coverage"] = cov
    comp = []
    for t in ("hydro", "solar", "wind"):
        ok = TECH[iso][t] is None
        comp.append(
            {
                "technology": t,
                "status": "evaluable" if ok else "not_evaluable",
                "reason": None if ok else TECH[iso][t],
                "n_operating": 30 if ok else 12,
                "capacity_operating_mw": 900.0 if ok else 400.0,
                "n_eligible": 25 if ok else 0,
                "capacity_eligible_mw": 800.0 if ok else 0.0,
                "h1_decision": "not_supported" if ok else "not_evaluable",
                "h2_decision": "not_supported" if ok else "not_evaluable",
            }
        )
    frames["fleet_risk_components"] = pd.DataFrame(comp)
    fr = []
    for t in ("hydro", "solar", "wind"):
        if TECH[iso][t] is not None:
            continue
        for ghm in ["ghm-a", "ghm-b"] if t == "hydro" else ["not_applicable"]:
            for gcm in GCMS:
                for ssp in SSPS:
                    s = float(np.clip(rng.normal(S_MEAN[t], 0.15), -0.98, 0.98))
                    fr.append(
                        {
                            "technology": t,
                            "ghm": ghm,
                            "gcm": gcm,
                            "ssp": ssp,
                            "n_plants": 25,
                            "capacity_mw": 800.0,
                            "s_country": s,
                            "capacity_negative_mw": 800.0 * abs(s),
                            "exposure_capacity_mw": 800.0 * abs(s) * 0.5,
                            "n_regions": len(REGIONS[iso]),
                            "cancellation_index": float(rng.uniform(0, 0.2)),
                        }
                    )
    frames["fleet_risk_country"] = pd.DataFrame(fr)
    for t, base_cf in (("solar", 0.18), ("wind", 0.32)):
        if TECH[iso][t] is not None:
            continue
        pot = []
        for land, area in (("restrictive", 400.0), ("central", 900.0), ("permissive", 1500.0)):
            gw = area * (0.05 if t == "solar" else 0.003)
            for member in ["m0"] + [f"{g}_{q}" for g in GCMS for q in SSPS]:
                shift = 0.0 if member == "m0" else float(rng.normal(0.0, 0.04))
                cf = base_cf * (1 + shift)
                e = gw * cf * 8.76
                pot.append(
                    {
                        "scenario": land,
                        "member": member,
                        "n_cells": int(area),
                        "n_cells_absent": 0,
                        "n_cells_like_for_like": int(area),
                        "eligible_area_km2": area,
                        "P_GW": gw,
                        "E_TWh": e,
                        "cf_energy_weighted": cf,
                        "P_GW_like_for_like": gw,
                        "E_TWh_like_for_like": e,
                        "delta_E_pct_vs_m0_like_for_like": 100 * shift,
                        "member_flags": "",
                    }
                )
        frames[f"potential_{t}"] = pd.DataFrame(pot)
    # Sums differ in the last bit between platforms; nine decimals keep the files identical.
    frames = {name: frame.map(_round9) for name, frame in frames.items()}
    tables = []
    for spec in SPECS:
        if spec.id in frames:
            tables.append(frame_to_table(spec, frames[spec.id], f"synthetic/{spec.id}", SHA))
    del techs
    return CountryTables(country=iso, tables=tables), frames


S_MEAN = {"hydro": -0.05, "solar": 0.12, "wind": -0.2}


def _round9(value: object) -> object:
    return round(value, 9) if isinstance(value, float) else value


def _rounded(node: object) -> object:
    if isinstance(node, dict):
        return {k: _rounded(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_rounded(v) for v in node]
    return _round9(node)


def main(folder: Path) -> None:
    metric: dict[str, dict] = {}
    fleet: dict[str, dict] = {}
    for seed, iso in enumerate(("XAA", "XBB"), start=11):
        doc, frames = tables_of(iso, seed)
        metric[iso] = {
            sel: json.loads(row.model_dump_json(by_alias=True))
            for sel, row in metric_rows(
                frames["supply_gap_ensemble"],
                frames["supply_gap_coverage"],
                frames["supply_gap_country"],
            ).items()
        }
        fleet[iso] = {
            tech: json.loads(row.model_dump_json(by_alias=True))
            for tech, row in fleet_rows(
                frames["fleet_risk_country"], frames["fleet_risk_components"]
            ).items()
        }
        (folder / f"country_tables_{iso}.json").write_text(
            json.dumps(json.loads(doc.model_dump_json()), indent=None, separators=(",", ":"))
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        outlines = RegionOutlines.model_validate(
            {
                "country": iso,
                "regions": [
                    {
                        "region_gid": g,
                        "name": n,
                        "status": "matched" if rings else "unmatched",
                        "rings": rings,
                    }
                    for g, n, rings, _ in REGIONS[iso]
                ],
            }
        )
        (folder / f"regions_{iso}.json").write_text(
            json.dumps(json.loads(outlines.model_dump_json()), indent=1) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    world_fleet = WorldFleet.model_validate(
        {"metric": "s_country", "row_kind": "ensemble", "countries": fleet}
    )
    (folder / "world_fleet.json").write_text(
        json.dumps(_rounded(json.loads(world_fleet.model_dump_json(by_alias=True))), indent=1)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    path = folder / "world_metric.json"
    world = json.loads(path.read_text(encoding="utf-8"))
    world["countries"].update(
        metric
    )  # the world map and the tables of the invented countries tell the same story
    path.write_text(
        json.dumps(_rounded(world), indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    write_parameters(folder)
    write_climate(folder)
    write_synthetic_manifest(folder)


# Invented registered ranges: (nominal, minimum, maximum, unit). The lifetime and the degradation weight are one-sided, as in the real countries.
PARAMETER_RANGES = {
    "capex_usd_per_kw": (800.0, 500.0, 1300.0, "USD/kW"),
    "opex_fixed_frac": (0.025, 0.02, 0.035, "fraction of capex per year"),
    "discount_rate": (0.06, 0.03, 0.12, "per year"),
    "lifetime_years": (30.0, 20.0, 30.0, "years"),
    "degradation_weight": (
        0.0,
        0.0,
        1.0,
        "position between the lower and the upper degradation bound (0 to 1)",
    ),
    "line_cost_usd_per_km": (400000.0, 250000.0, 700000.0, "USD (2024)/km"),
    "bay_cost_usd": (3000000.0, 2000000.0, 6000000.0, "USD (2024)/project"),
    "tortuosity_grid": (1.25, 1.2, 1.3, "ratio"),
}


def write_parameters(folder: Path) -> None:
    """Invented registered parameters and fixed parameters of the invented countries (the Cost tab of the synthetic preview)."""
    countries: dict[str, list[dict]] = {}
    fixed: dict[str, list[dict]] = {}
    for iso in ("XAA", "XBB"):
        techs = [t for t in ("solar", "wind") if TECH[iso][t] is None]
        countries[iso] = [
            {
                "technology": t,
                "name": name,
                "unit": unit,
                "nominal": nominal,
                "minimum": low,
                "maximum": high,
                "source": "Invented value, synthetic preview",
                "tier": 3,
            }
            for t in techs
            for name, (nominal, low, high, unit) in PARAMETER_RANGES.items()
        ]
        fixed[iso] = [
            {
                "technology": t,
                "name": name,
                "unit": unit,
                "value": value,
                "source": "Invented value, synthetic preview",
                "tier": 3,
            }
            for t in techs
            for name, unit, value in (
                ("opex_var_usd_per_mwh", "USD/MWh", 0.0),
                ("reference_project_mw", "MW", 100.0),
            )
        ]
    doc = Parameters.model_validate({"countries": countries, "fixed": fixed})
    (folder / "parameters.json").write_text(
        json.dumps(json.loads(doc.model_dump_json()), sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
