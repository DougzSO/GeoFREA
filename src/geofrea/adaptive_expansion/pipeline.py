"""Builder of M3: tables of the B0 and I portfolios, rho, H4-B, H5, regions, support and coverage (DEC-130 to DEC-142).

The builder takes data frames and writes the tables; the reading of F5, F6, M1 and M2 is in `inputs.py`. Nothing here reads a data directory, estimates a
missing value or applies a solver: a member, a scenario or a region that cannot be evaluated is written with its status and its reason.
The cost is the LCOE-weighted annual energy cost (`LCOE x first-year energy`), a comparative metric and not a financial cost.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.core import paths as core_paths
from geofrea.core.tables import write_table
from geofrea.fleet_risk.sampling import parse_member

from . import kernels as k
from .config import AdaptiveExpansionConfig
from .contracts import (
    BASIS_FACTOR_LEVEL,
    BASIS_LOG_EXACT,
    BASIS_NOT_EVALUABLE,
    BASIS_PREVALENCE,
    CG_ABSENT_FORCING,
    CG_ASSESSED,
    CG_OTHER,
    CG_OUTSIDE_GRID,
    CH_CLIMATIC_C1,
    CH_TECHNOLOGICAL,
    CLASS_FAVOURABLE,
    CLASS_NO_SUPPORT,
    CLASS_UNAVAILABLE,
    COMBINED,
    COST_METRIC,
    COST_METRIC_NOTE,
    H3_DECOMPOSITION,
    H3_EVALUATED,
    H3_NO_GAP,
    H3_NO_POTENTIAL,
    H3_ZERO_GAP,
    H5_CLIMATIC_COMPONENTS,
    H5_NO_SELECTION,
    H5_TECHNOLOGICAL_COMPONENTS,
    NATIVE_GRID_ASSUMPTION,
    OV_OVERLAP,
    PHASE,
    POOL_P0,
    POOL_P1,
    POOLING_LABEL,
    POTENTIAL_BASIS,
    PROVENANCE_STEM,
    RULE_B0,
    RULE_I,
    SCHEMA_VERSION,
    ST_NOT_EVALUABLE,
    TABLE_ATOMS,
    TABLE_CELL_SUPPORT,
    TABLE_COVERAGE,
    TABLE_H3_COVERAGE,
    TABLE_H4,
    TABLE_H5,
    TABLE_MEMBERS,
    TABLE_OVERLAP,
    TABLE_REGIONAL_POTENTIAL,
    TABLE_REGIONS,
    TABLE_RHO,
    TABLE_SUPPLY_CURVE,
    TABLE_TRANSFERS,
    TECH_SOLAR,
    TECH_WIND,
    AtomRow,
    CellSupportRow,
    CoverageRow,
    H3CoverageRow,
    H4Row,
    H5Row,
    MemberRow,
    OverlapRow,
    RegionalPotentialRow,
    RegionRow,
    RhoRow,
    SupplyCurveRow,
    TransferRow,
)

LOG = logging.getLogger(__name__)

ATOM_COLUMNS = (
    "technology",
    "land_scenario",
    "member",
    "cell_id",
    "lat",
    "lon",
    "p_mw",
    "e_mwh",
    "lcoe_S00",
    "lcoe_S15",
    "lcoe_S16",
    "region_gid",
    "assignment",
    "support_id",
)
TRANSFER_CONVENTION = (
    "proportional_allocation_of_surplus_to_shortfall_diagnostic_not_a_physical_flow"
)
REFERENCE = "m0"


class AdaptiveExpansionError(ValueError):
    """The inputs cannot give the tables (nothing is filled or estimated)."""


class AdaptiveExpansionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    rules: list[str]
    pooling_modes: list[str]
    n_members: int
    n_atoms_input: int
    adaptive_expansion: Path


def data_dir(iso: str, root: Path | None = None) -> Path:
    return core_paths.output_dir(iso, PHASE, "data", outputs=root or core_paths.outputs_dir())


def _digest(df: pd.DataFrame | None) -> str | None:
    if df is None:
        return None
    cols = sorted(df.columns)
    # the order of `sort_values(cols, kind="mergesort", na_position="last")` from integer codes, and the CSV in chunks: one chunk of text at a time
    codes = []
    for c in cols:
        code, _ = pd.factorize(df[c], sort=True)
        code = code.astype(np.int64)
        code[code < 0] = code.max(initial=-1) + 1
        codes.append(code)
    order = np.lexsort(codes[::-1]) if codes else np.arange(len(df))
    del codes
    h = hashlib.sha256()
    if df.empty:
        h.update(df[cols].to_csv(index=False).encode("utf-8"))
    for i in range(0, len(order), _DIGEST_CHUNK_ROWS):
        chunk = df.iloc[order[i : i + _DIGEST_CHUNK_ROWS]][cols].reset_index(drop=True)
        h.update(chunk.to_csv(index=False, header=i == 0).encode("utf-8"))
    return h.hexdigest()


_DIGEST_CHUNK_ROWS = 100_000

_EMPTY_ATOMS = pd.DataFrame({c: pd.Series(dtype=object) for c in (*ATOM_COLUMNS, "atom_id")})


def _atom_ids(df: pd.DataFrame) -> list[str]:
    return [k.atom_id(t, c) for t, c in zip(df["technology"], df["cell_id"], strict=True)]


def _member_blocks(atoms: pd.DataFrame):
    """Return `block(land, member)`: the rows of one (land scenario, member) with `atom_id`, in input order; one block lives at a time."""
    pos = atoms.groupby(["land_scenario", "member"], sort=True).indices

    def block(land, member):
        idx = pos.get((land, member))
        if idx is None:
            return None
        b = atoms.iloc[idx].reset_index(drop=True)
        b["atom_id"] = _atom_ids(b)
        return b

    return block, pos


def _none(v):
    if v is None:
        return None
    try:
        return None if (isinstance(v, float) and math.isnan(v)) else v
    except TypeError:
        return v


def _need(df: pd.DataFrame, cols, what: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise AdaptiveExpansionError(f"{what} without the columns {missing}")


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# M2 lookups
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def _class_lookup(m2_regions: pd.DataFrame) -> dict:
    """(technology, scenario, region_gid) -> class or None, from the ensemble rows of the single technologies."""
    r = m2_regions[
        m2_regions["row_kind"].eq("ensemble")
        & m2_regions["technology"].isin([TECH_SOLAR, TECH_WIND])
    ]
    return {
        (t, s, g): (None if pd.isna(c) else c)
        for t, s, g, c in zip(
            r["technology"], r["scenario"], r["region_gid"], r["regional_class"], strict=True
        )
    }


def _gap_lookups(m2_members: pd.DataFrame, m2_regions: pd.DataFrame) -> tuple[dict, dict]:
    m = m2_members[m2_members["technology"].eq(COMBINED) & m2_members["row_kind"].eq("member")]
    nat = {
        (s, g, p): (None if pd.isna(v) else float(v))
        for s, g, p, v in zip(
            m["scenario"], m["gcm"], m["ssp"], m["national_deficit_mwh_yr"], strict=True
        )
    }
    r = m2_regions[m2_regions["technology"].eq(COMBINED) & m2_regions["row_kind"].eq("member")]
    reg: dict = {}
    for s, g, p, gid, v in zip(
        r["scenario"],
        r["gcm"],
        r["ssp"],
        r["region_gid"],
        r["regional_deficit_mwh_yr"],
        strict=True,
    ):
        if pd.isna(gid):
            continue
        reg.setdefault((s, g, p), {})[gid] = None if pd.isna(v) else float(v)
    return nat, reg


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# C_m of H3 (M-M3-07)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------

H3_TECHS = (TECH_SOLAR, TECH_WIND)


def _favourable_region(classes, f, gid, potential: dict) -> tuple[dict, str | None]:
    """Favourable potential per technology of one region, or the reason why it is unknown. `potential` is {technology: MWh/yr} of the region."""
    if not potential:
        return dict.fromkeys(H3_TECHS), H3_NO_POTENTIAL
    cls = {
        t: k.resolve_region_class(True, (t, f, gid) in classes, classes.get((t, f, gid)))
        for t in potential
    }
    if CLASS_FAVOURABLE not in cls.values():
        # no favourable technology: a real zero only where every class is known
        if CLASS_UNAVAILABLE in cls.values():
            return dict.fromkeys(H3_TECHS), CLASS_UNAVAILABLE
        if set(cls.values()) == {CLASS_NO_SUPPORT}:
            return dict.fromkeys(H3_TECHS), CLASS_NO_SUPPORT
    split = {
        t: (potential.get(t, 0.0) if cls.get(t) == CLASS_FAVOURABLE else 0.0) for t in H3_TECHS
    }
    return split, None


def _h3_coverage(iso, atoms, m2_members, m2_regions, cfg, fleet_scenarios, gp) -> pd.DataFrame:
    """P0 (each region alone) and P1 (national copper plate, `sum P / sum G`) of the favourable gross potential over the deficits of M2."""
    classes = _class_lookup(m2_regions)
    national, regional = _gap_lookups(m2_members, m2_regions)
    summed = {}
    if "sum_regional_deficits_mwh_yr" in m2_members.columns:
        m = m2_members[m2_members["technology"].eq(COMBINED) & m2_members["row_kind"].eq("member")]
        summed = {
            (s, g, p): float(v)
            for s, g, p, v in zip(
                m["scenario"], m["gcm"], m["ssp"], m["sum_regional_deficits_mwh_yr"], strict=True
            )
            if not pd.isna(v)
        }
    # deficit of the units that M2 could not place in a region: part of the M2 regional sum, covered by no region
    r = m2_regions[m2_regions["technology"].eq(COMBINED) & m2_regions["row_kind"].eq("member")]
    r = r[r["region_gid"].isna() & r["regional_deficit_mwh_yr"].notna()]
    unplaced = r.groupby(["scenario", "gcm", "ssp"])["regional_deficit_mwh_yr"].sum().to_dict()
    pot = atoms.groupby(["land_scenario", "member", "region_gid", "technology"])["e_mwh"].sum()
    by_case: dict = {}
    for (land, mem, gid, t), v in pot.items():
        by_case.setdefault((land, mem), {}).setdefault(gid, {})[t] = float(v)
    present = {
        key: set(g["technology"])
        for key, g in atoms.groupby(["land_scenario", "member"], sort=False)
    }
    rows: list[dict] = []
    for land in cfg.land_scenarios:
        for member, (gcm, ssp) in gp.items():
            if (land, member) not in present:
                continue
            complete = set(H3_TECHS) <= present[(land, member)]
            regions = by_case.get((land, member), {})
            for f in fleet_scenarios:
                key = (f, gcm, ssp)
                gaps = regional.get(key, {})
                known_gaps = bool(gaps) and all(v is not None for v in gaps.values())
                if known_gaps and key in summed:
                    total = sum(gaps.values()) + unplaced.get(key, 0.0)
                    if not math.isclose(total, summed[key], rel_tol=1e-9, abs_tol=1e-6):
                        raise AdaptiveExpansionError(
                            f"M2 regional deficits {total} differ from their sum {summed[key]} {key}"
                        )
                base = {
                    "country_code": iso,
                    "fleet_scenario": f,
                    "member": member,
                    "land_scenario": land,
                    "m2_national_deficit_mwh_yr": national.get(key),
                    "potential_basis": POTENTIAL_BASIS,
                }
                if not known_gaps:
                    for pooling in cfg.pooling_modes:
                        rows.append(_h3_row(base, COMBINED, pooling, None, status=H3_NO_GAP))
                    continue
                per_region = []
                for gid in sorted(set(gaps) | set(regions)):
                    potential = regions.get(gid, {}) if complete else {}
                    split, reason = _favourable_region(classes, f, gid, potential)
                    p = None if reason else sum(split.values())
                    per_region.append((gid, gaps.get(gid, 0.0), split, p, reason))
                if unplaced.get(key, 0.0) > 0.0:
                    none = dict.fromkeys(H3_TECHS)
                    per_region.append((None, unplaced[key], none, None, CLASS_UNAVAILABLE))
                for pooling in cfg.pooling_modes:
                    _h3_emit(rows, base, pooling, per_region)
    return _frame(rows, H3CoverageRow)


def _h3_row(base, technology, pooling, gid, *, status, **values) -> dict:
    row = dict.fromkeys(H3CoverageRow.model_fields)
    row.update(base)
    row.update(technology=technology, pooling=pooling, region_gid=gid, status=status)
    row.update(n_regions=0, n_regions_not_evaluable=0)
    row.update(values)
    return row


def _h3_emit(rows, base, pooling, per_region) -> None:
    """Rows of one case. P0 writes every region and the national sum without compensation; P1 writes the national pool only."""
    gap = sum(g for _, g, _, _, _ in per_region)
    unknown = [(g, r) for _, g, _, p, r in per_region if p is None and g > 0]
    known = [p for _, _, _, p, _ in per_region if p is not None]
    missing = any(r == H3_NO_POTENTIAL for _, r in unknown)
    fav = None if missing or not known else sum(known)
    # a region without class adds no favourable potential, so its gap stays uncovered; missing potential data leaves the sum unknown
    deficit = (
        None
        if missing
        else sum(g if p is None else max(g - p, 0.0) for _, g, _, p, _ in per_region)
    )
    surplus = sum(max(p - g, 0.0) for _, g, _, p, _ in per_region if p is not None)
    counts = {
        "n_regions": sum(gid is not None for gid, *_ in per_region),
        "n_regions_not_evaluable": sum(
            gid is not None and p is None for gid, _, _, p, _ in per_region
        ),
        "gap_without_class_mwh_yr": sum(g for g, r in unknown if r != H3_NO_POTENTIAL),
    }
    if gap <= 0.0:
        status = H3_ZERO_GAP
    elif missing:
        status = H3_NO_POTENTIAL
    elif fav is None:
        reasons = {r for _, r in unknown}
        status = CLASS_UNAVAILABLE if CLASS_UNAVAILABLE in reasons else CLASS_NO_SUPPORT
    else:
        status = H3_EVALUATED
    if pooling == POOL_P0:
        for gid, g, split, p, reason in per_region:
            if gid is None:
                continue  # it enters the national sums only
            st = H3_ZERO_GAP if g <= 0.0 else (reason or H3_EVALUATED)
            rows.append(
                _h3_row(
                    base,
                    COMBINED,
                    pooling,
                    gid,
                    status=st,
                    gap_mwh_yr=g,
                    favourable_potential_mwh_yr=p,
                    coverage_c=p / g if st == H3_EVALUATED else None,
                    uncovered_mwh_yr=0.0 if g <= 0.0 else (None if p is None else max(g - p, 0.0)),
                    surplus_mwh_yr=None if p is None else max(p - g, 0.0),
                    n_regions=1,
                    n_regions_not_evaluable=int(p is None),
                )
            )
            for t in H3_TECHS:
                rows.append(
                    _h3_row(
                        base,
                        t,
                        pooling,
                        gid,
                        status=H3_DECOMPOSITION,
                        favourable_potential_mwh_yr=split[t],
                        n_regions=1,
                    )
                )
        national = {
            "coverage_c": None,  # a national ratio would compensate between regions
            "uncovered_mwh_yr": deficit,
            "surplus_mwh_yr": surplus,
        }
    else:
        transfer = None
        if deficit is not None and fav is not None:
            transfer = min(deficit, surplus)
        national = {
            "coverage_c": fav / gap if status == H3_EVALUATED else None,
            "uncovered_mwh_yr": None if fav is None else max(gap - fav, 0.0),
            "surplus_mwh_yr": None if fav is None else max(fav - gap, 0.0),
            "implicit_transfer_mwh_yr": transfer,
        }
    rows.append(
        _h3_row(
            base,
            COMBINED,
            pooling,
            None,
            status=status,
            gap_mwh_yr=gap,
            favourable_potential_mwh_yr=fav,
            **national,
            **counts,
        )
    )
    for t in H3_TECHS:
        values = [split[t] for _, _, split, _, _ in per_region if split[t] is not None]
        rows.append(
            _h3_row(
                base,
                t,
                pooling,
                None,
                status=H3_DECOMPOSITION,
                favourable_potential_mwh_yr=None if missing or not values else sum(values),
                n_regions=counts["n_regions"],
            )
        )


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Solving one case
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def _solve_case(e, lc, keys, regs, mask, pooling, nat_gap, reg_gaps, tol):
    """Solutions of one rule and pooling: (per-region solutions or {None: pooled}, x over the atoms, summary dict)."""
    if pooling == POOL_P1:
        sol = k.solve_p1(e, lc, keys, nat_gap, mask, tol)
        sols = {None: sol}
        x = sol.x
        gap, tgt, cov, unc, reach, cost = (
            sol.gap,
            sol.target,
            sol.covered,
            sol.uncovered,
            sol.reachable,
            sol.cost,
        )
        used, sat, status = sol.n_used, sol.n_saturated, sol.status
    else:
        sols = k.solve_p0(e, lc, keys, regs, reg_gaps, mask, tol)
        x = np.zeros(len(e))
        for s in sols.values():
            x = np.maximum(x, s.x)
        vals = list(sols.values())
        if not vals or any(s.status == ST_NOT_EVALUABLE for s in vals):
            gap = tgt = cov = unc = reach = cost = None
            used = sat = 0
            status = ST_NOT_EVALUABLE if vals else k.coverage_status(0.0, 0.0, 0.0, tol)
            if not vals:
                gap, tgt, cov, unc, reach, cost = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        else:
            gap = sum(s.gap for s in vals)
            tgt = sum(s.target for s in vals)
            cov = sum(s.covered for s in vals)
            unc = sum(s.uncovered for s in vals)
            reach = sum(s.reachable for s in vals)
            cost = sum(s.cost for s in vals)
            used = sum(s.n_used for s in vals)
            sat = sum(s.n_saturated for s in vals)
            status = k.coverage_status(gap, cov, reach, tol)
    return (
        sols,
        x,
        {
            "gap": gap,
            "target": tgt,
            "covered": cov,
            "uncovered": unc,
            "reach": reach,
            "cost": cost,
            "used": used,
            "saturated": sat,
            "status": status,
        },
    )


def _cover_cost(e, lc, keys, regs, mask, pooling, nat_gap, reg_gaps, tol):
    """Cost of covering the gap in full, or None when it cannot be covered in full."""
    _, _, s = _solve_case(e, lc, keys, regs, mask, pooling, nat_gap, reg_gaps, tol)
    if s["status"] in ("fully_covered", "zero_gap"):
        return s["cost"]
    return None


def _cost_at(e, lc, keys, regs, mask, pooling, target_total, sols_i, tol):
    """B0 cost for exactly the energy that rule I covered (per region under P0, so the comparison is made region by region)."""
    if pooling == POOL_P1:
        c, cov = k.cost_at_energy(e, lc, keys, target_total, mask)
        return c, cov
    total_c = total_cov = 0.0
    regs = np.asarray(regs, dtype=object)
    for r, s in sols_i.items():
        sel = regs == r
        c, cov = k.cost_at_energy(
            e[sel], np.asarray(lc)[sel], np.asarray(keys)[sel], s.covered or 0.0, None
        )
        total_c += c
        total_cov += cov
    return total_c, total_cov


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def build_adaptive_expansion(
    iso: str,
    *,
    atoms: pd.DataFrame,
    m2_members: pd.DataFrame,
    m2_regions: pd.DataFrame,
    cfg: AdaptiveExpansionConfig,
    overlap_cells: pd.DataFrame | None = None,
    unlocated_fleet: dict | None = None,
    fleet_coverage: pd.DataFrame | None = None,
    climate_factors: pd.DataFrame | None = None,
    hydro_h5: dict | None = None,
    cell_support: pd.DataFrame | None = None,
    root: Path | None = None,
    provenance: dict[str, object] | None = None,
) -> AdaptiveExpansionSummary:
    """Write the tables of one country. `atoms` has one row per (technology, land scenario, member, cell) with the S00/S15/S16 LCOE (NaN where absent).

    Implements: M-M3-01, M-M3-02, M-M3-03.
    """
    if not cfg.rules:
        raise AdaptiveExpansionError(
            "config/adaptive_expansion.yaml registers no rule (rules is empty)"
        )
    cfg.validate_axes()
    _need(atoms, ATOM_COLUMNS, "atoms")
    _need(
        m2_members,
        ("technology", "row_kind", "scenario", "gcm", "ssp", "national_deficit_mwh_yr"),
        "m2_members",
    )
    _need(
        m2_regions,
        (
            "technology",
            "row_kind",
            "scenario",
            "region_gid",
            "gcm",
            "ssp",
            "regional_deficit_mwh_yr",
            "regional_class",
        ),
        "m2_regions",
    )
    tol = cfg.numeric_tolerance
    if atoms["cell_id"].dtype != np.int64:
        atoms = atoms.assign(cell_id=atoms["cell_id"].astype("int64"))
    block, positions = _member_blocks(atoms)
    member_ids = sorted(atoms["member"].unique())
    future = [m for m in member_ids if m != cfg.reference_member]
    if len(future) != cfg.expected_members:
        LOG.warning(
            "%s: %d future members found, %d expected", iso, len(future), cfg.expected_members
        )
    gp = {m: parse_member(m) for m in future}

    classes = _class_lookup(m2_regions)
    nat_gaps, reg_gaps_all = _gap_lookups(m2_members, m2_regions)
    fleet_scenarios = [f for f in cfg.fleet_scenarios if f in set(m2_members["scenario"])]
    unlocated = unlocated_fleet or {}
    audit = overlap_cells is not None
    ov_units: dict = {}
    if audit:
        _need(
            overlap_cells,
            ("technology", "fleet_scenario", "cell_id", "n_units", "capacity_mw"),
            "overlap_cells",
        )
        for t, f, c, n in zip(
            overlap_cells["technology"],
            overlap_cells["fleet_scenario"],
            overlap_cells["cell_id"],
            overlap_cells["n_units"],
            strict=True,
        ):
            ov_units[(t, f, int(c))] = int(n)

    out = {n: [] for n in ("members", "atoms", "regions", "rho", "transfers", "h4", "h5")}

    for land in cfg.land_scenarios:
        if not any(key[0] == land for key in positions):
            continue
        ref = block(land, cfg.reference_member)
        for m in future:
            sub = block(land, m)
            if sub is None:
                continue
            gcm, ssp = gp[m]
            for cost in cfg.cost_scenarios:
                col = f"lcoe_{cost}"
                lc = sub[col].to_numpy(dtype=float)
                if not np.isfinite(lc).any():
                    continue
                e = sub["e_mwh"].to_numpy(dtype=float)
                keys = sub["atom_id"].to_numpy()
                regs = sub["region_gid"].to_numpy(dtype=object)
                for f in fleet_scenarios:
                    nat = nat_gaps.get((f, gcm, ssp))
                    rg = {r: v for r, v in reg_gaps_all.get((f, gcm, ssp), {}).items()}
                    if nat is None:
                        rg = {r: None for r in rg}
                    cls = np.array(
                        [
                            k.resolve_region_class(
                                bool(isinstance(r, str)),
                                (t, f, r) in classes,
                                classes.get((t, f, r)),
                            )
                            for t, r in zip(sub["technology"], regs, strict=True)
                        ],
                        dtype=object,
                    )
                    fav = k.favourable_mask(cls)
                    cases = {}
                    for pooling in cfg.pooling_modes:
                        for rule in cfg.rules:
                            mask = None if rule == RULE_B0 else fav
                            sols, x, s = _solve_case(e, lc, keys, regs, mask, pooling, nat, rg, tol)
                            cases[(pooling, rule)] = (sols, x, s, mask)
                            _emit_case(
                                out,
                                iso,
                                land,
                                m,
                                cost,
                                f,
                                pooling,
                                rule,
                                sub,
                                cls,
                                x,
                                s,
                                sols,
                                e,
                                lc,
                                regs,
                                tol,
                            )
                    for pooling in cfg.pooling_modes:
                        _emit_rho_h4_transfers(
                            out,
                            cfg,
                            iso,
                            land,
                            m,
                            cost,
                            f,
                            pooling,
                            sub,
                            cases,
                            e,
                            lc,
                            keys,
                            regs,
                            ref,
                            col,
                            cls,
                            classes,
                            nat,
                            rg,
                            tol,
                        )

    members_df = _frame(out["members"], MemberRow)
    out_dir = data_dir(iso, root)
    out_dir.mkdir(parents=True, exist_ok=True)
    out["h5"].extend(_h5_rows(iso, cfg, block, positions, out["atoms"], climate_factors, hydro_h5, future, fleet_scenarios))

    for r in out["atoms"]:
        r["overlap_state"] = k.overlap_state(
            audit,
            ov_units.get((r["technology"], r["fleet_scenario"], r["cell_id"]), 0),
            bool(unlocated.get((r["technology"], r["fleet_scenario"]), True)),
        )
    atoms_df = _frame(out["atoms"], AtomRow)
    tables = {
        TABLE_MEMBERS: (members_df, MemberRow),
        TABLE_ATOMS: (atoms_df, AtomRow),
        TABLE_REGIONS: (_frame(out["regions"], RegionRow), RegionRow),
        TABLE_RHO: (_frame(out["rho"], RhoRow), RhoRow),
        TABLE_TRANSFERS: (_frame(out["transfers"], TransferRow), TransferRow),
        TABLE_H4: (_frame(out["h4"], H4Row), H4Row),
        TABLE_H5: (_frame(out["h5"], H5Row), H5Row),
        TABLE_COVERAGE: (_coverage_rows(iso, fleet_coverage), CoverageRow),
        TABLE_REGIONAL_POTENTIAL: (_regional_potential(iso, atoms), RegionalPotentialRow),
        TABLE_SUPPLY_CURVE: (_supply_curves(iso, atoms, cfg), SupplyCurveRow),
        TABLE_CELL_SUPPORT: (_cell_support_rows(iso, cell_support), CellSupportRow),
        TABLE_OVERLAP: (_overlap_rows(iso, atoms, overlap_cells, cfg), OverlapRow),
        TABLE_H3_COVERAGE: (
            _h3_coverage(iso, atoms, m2_members, m2_regions, cfg, fleet_scenarios, gp),
            H3CoverageRow,
        ),
    }
    for stem, (df, model) in tables.items():
        write_table(
            df, out_dir / f"{stem}_{iso}.parquet", schema_version=SCHEMA_VERSION, row_model=model
        )

    (out_dir / f"{PROVENANCE_STEM}_{iso}.json").write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "phase": PHASE,
                "country": iso,
                "axes": {
                    "rules": cfg.rules,
                    "pooling": {p: POOLING_LABEL[p] for p in cfg.pooling_modes},
                    "fleet_scenarios": fleet_scenarios,
                    "cost_scenarios": cfg.cost_scenarios,
                    "land_scenarios": cfg.land_scenarios,
                    "demand_scenario": cfg.demand_scenario,
                },
                "potential_basis": POTENTIAL_BASIS,
                "cost_metric": COST_METRIC,
                "cost_metric_note": COST_METRIC_NOTE,
                "native_grid_assumption": NATIVE_GRID_ASSUMPTION,
                "solver": "none: deterministic sort and fractional fill",
                "members_future": future,
                "reference_member": cfg.reference_member,
                "overlap_audit_available": audit,
                "climate_channels_available": climate_factors is not None,
                "row_counts": {stem: len(df) for stem, (df, _) in tables.items()},
                "input_digests": {
                    "atoms": _digest(atoms),
                    "m2_members": _digest(m2_members),
                    "m2_regions": _digest(m2_regions),
                    "overlap_cells": _digest(overlap_cells),
                    "fleet_coverage": _digest(fleet_coverage),
                    "climate_factors": _digest(climate_factors),
                },
                "output_digests": {stem: _digest(df) for stem, (df, _) in tables.items()},
                "inputs": provenance or {},
            },
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    return AdaptiveExpansionSummary(
        country_code=iso,
        rules=list(cfg.rules),
        pooling_modes=list(cfg.pooling_modes),
        n_members=len(future),
        n_atoms_input=len(atoms),
        adaptive_expansion=out_dir / f"{TABLE_MEMBERS}_{iso}.parquet",
    )


def _frame(rows: list[dict], model: type[BaseModel]) -> pd.DataFrame:
    cols = list(model.model_fields)
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    return df[cols]


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Emission of one case
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def _emit_case(out, iso, land, m, cost, f, pooling, rule, sub, cls, x, s, sols, e, lc, regs, tol):
    base = {
        "country_code": iso,
        "fleet_scenario": f,
        "member": m,
        "cost_scenario": cost,
        "land_scenario": land,
        "pooling": pooling,
        "rule": rule,
    }
    note = POOLING_LABEL[pooling]
    cov = s["covered"]
    out["members"].append(
        {
            **base,
            "technology": COMBINED,
            "pooling_label": POOLING_LABEL[pooling],
            "gap_mwh_yr": s["gap"],
            "target_mwh_yr": s["target"],
            "covered_mwh_yr": cov,
            "uncovered_mwh_yr": s["uncovered"],
            "available_potential_mwh_yr": s["reach"],
            "n_atoms_used": s["used"],
            "n_atoms_saturated": s["saturated"],
            "total_cost_usd_yr": s["cost"],
            "cost_per_mwh": (s["cost"] / cov)
            if (cov and cov > 0 and s["cost"] is not None)
            else None,
            "cost_metric": COST_METRIC,
            "status": s["status"],
            "note": note,
        }
    )
    used = x > 0
    if used.any():
        idx = np.flatnonzero(used)
        for i in idx:
            t = sub["technology"].iat[i]
            cell = int(sub["cell_id"].iat[i])
            out["atoms"].append(
                {
                    "country_code": iso,
                    "technology": t,
                    "fleet_scenario": f,
                    "member": m,
                    "cost_scenario": cost,
                    "land_scenario": land,
                    "pooling": pooling,
                    "rule": rule,
                    "atom_id": sub["atom_id"].iat[i],
                    "cell_id": cell,
                    "region_gid": _none(sub["region_gid"].iat[i]),
                    "region_class": cls[i],
                    "support_id": _none(sub["support_id"].iat[i]),
                    "x": float(x[i]),
                    "potential_mwh_yr": float(e[i]),
                    "energy_used_mwh_yr": float(e[i] * x[i]),
                    "capacity_used_mw": float(sub["p_mw"].iat[i] * x[i]),
                    "lcoe_usd_mwh": float(lc[i]),
                    "weighted_cost_usd_yr": float(e[i] * x[i] * lc[i]),
                    "overlap_state": "pending",
                }
            )
    if pooling == POOL_P0:
        sel_cls = {}
        for t, r, c in zip(sub["technology"], regs, cls, strict=True):
            if isinstance(r, str):
                sel_cls.setdefault(r, {})[t] = c
        for r, sol in sols.items():
            cdesc = ";".join(
                f"{t}={sel_cls.get(r, {}).get(t, CLASS_UNAVAILABLE)}"
                for t in (TECH_SOLAR, TECH_WIND)
            )
            out["regions"].append(
                {
                    **base,
                    "technology": COMBINED,
                    "region_gid": r,
                    "region_class": cdesc,
                    "gap_mwh_yr": sol.gap,
                    "covered_mwh_yr": sol.covered,
                    "uncovered_mwh_yr": sol.uncovered,
                    "available_potential_mwh_yr": sol.reachable,
                    "total_cost_usd_yr": sol.cost,
                    "status": sol.status,
                }
            )
    else:
        sol = sols[None]
        out["regions"].append(
            {
                **base,
                "technology": COMBINED,
                "region_gid": None,
                "region_class": "national_pool",
                "gap_mwh_yr": sol.gap,
                "covered_mwh_yr": sol.covered,
                "uncovered_mwh_yr": sol.uncovered,
                "available_potential_mwh_yr": sol.reachable,
                "total_cost_usd_yr": sol.cost,
                "status": sol.status,
            }
        )


def _emit_rho_h4_transfers(
    out,
    cfg,
    iso,
    land,
    m,
    cost,
    f,
    pooling,
    sub,
    cases,
    e,
    lc,
    keys,
    regs,
    ref,
    col,
    cls,
    classes,
    nat,
    rg,
    tol,
):
    base = {
        "country_code": iso,
        "technology": COMBINED,
        "fleet_scenario": f,
        "member": m,
        "cost_scenario": cost,
        "land_scenario": land,
    }
    b0 = cases.get((pooling, RULE_B0))
    i = cases.get((pooling, RULE_I))
    if b0 is not None and i is not None:
        sols_i, _, s_i, _mask_i = i
        s_b = b0[2]
        if s_i["covered"] is None or s_b["covered"] is None:
            rho, status, c_b, extra = None, "not_evaluable", None, None
        else:
            c_b, _cov_b = _cost_at(e, lc, keys, regs, None, pooling, s_i["covered"], sols_i, tol)
            rho, status = k.rho_values(s_i["cost"], c_b, s_i["covered"], tol)
            extra = max(0.0, (s_b["covered"] or 0.0) - s_i["covered"])
        out["rho"].append(
            {
                **base,
                "pooling": pooling,
                "covered_mwh_yr": s_i["covered"],
                "extra_uncovered_by_i_mwh_yr": extra,
                "cost_b0_same_energy_usd_yr": c_b,
                "cost_i_usd_yr": s_i["cost"],
                "rho": rho,
                "status": status,
            }
        )
    if pooling == POOL_P1:
        for rule in cfg.rules:
            if (POOL_P0, rule) not in cases or (POOL_P1, rule) not in cases:
                continue
            sols0 = cases[(POOL_P0, rule)][0]
            demand = {r: (s.gap or 0.0) for r, s in sols0.items()}
            x1 = cases[(POOL_P1, rule)][1]
            supply = {}
            regs_arr = np.asarray(regs, dtype=object)
            for r in demand:
                sel = regs_arr == r
                supply[r] = float(np.sum(e[sel] * x1[sel]))
            for r, s_, v in k.implied_transfers(supply, demand):
                out["transfers"].append(
                    {
                        "country_code": iso,
                        "technology": COMBINED,
                        "fleet_scenario": f,
                        "member": m,
                        "cost_scenario": cost,
                        "land_scenario": land,
                        "rule": rule,
                        "from_region": r,
                        "to_region": s_,
                        "transfer_mwh_yr": float(v),
                        "convention": TRANSFER_CONVENTION,
                    }
                )
    # H4-B: same gap with the future and the reference potential and cost
    if ref is None or col not in ref.columns:
        return
    refm = ref.set_index("atom_id")
    u = sub.set_index("atom_id")
    ids = u.index.union(refm.index)
    ids = pd.Index(sorted(ids))
    e_m = u["e_mwh"].reindex(ids).to_numpy(dtype=float)
    e_r = refm["e_mwh"].reindex(ids).to_numpy(dtype=float)
    l_m = u[col].reindex(ids).to_numpy(dtype=float)
    l_r = refm[col].reindex(ids).to_numpy(dtype=float)
    reg_u = u["region_gid"].reindex(ids)
    reg_r = refm["region_gid"].reindex(ids)
    regs_u = reg_u.where(reg_u.notna(), reg_r).to_numpy(dtype=object)
    techs = np.array([a.split(":")[0] for a in ids], dtype=object)
    cls_u = np.array(
        [
            k.resolve_region_class(isinstance(r, str), (t, f, r) in classes, classes.get((t, f, r)))
            for t, r in zip(techs, regs_u, strict=True)
        ],
        dtype=object,
    )
    fav_u = k.favourable_mask(cls_u)
    keys_u = np.asarray(ids, dtype=object)
    for rule in cfg.rules:
        mask = None if rule == RULE_B0 else fav_u
        gap_ok = nat is not None
        gap = (
            nat
            if pooling == POOL_P1
            else (sum(v for v in rg.values() if v is not None) if gap_ok else None)
        )
        if gap is None or gap <= 0.0:
            res = k.h4b_decomposition(None, None, None, None, gap)
            costs = (None, None, None, None)
        else:

            def cc(ee, ll, _mask=mask):
                return _cover_cost(
                    np.nan_to_num(ee, nan=0.0), ll, keys_u, regs_u, _mask, pooling, nat, rg, tol
                )

            costs = (cc(e_m, l_m), cc(e_m, l_r), cc(e_r, l_m), cc(e_r, l_r))
            res = k.h4b_decomposition(*costs, gap)
        out["h4"].append(
            {
                **base,
                "pooling": pooling,
                "rule": rule,
                "gap_mwh_yr": gap,
                "cost_future_potential_future_cost": costs[0],
                "cost_reference_potential_future_cost": costs[2],
                "cost_future_potential_reference_cost": costs[1],
                "cost_reference_potential_reference_cost": costs[3],
                "effect_potential": res["effect_potential"],
                "effect_cost": res["effect_cost"],
                "interaction_residual": res["interaction_residual"],
                "total_difference": res["total_difference"],
                "status": res["status"] if gap is not None else "not_comparable",
            }
        )


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# H5, regional potential, supply curves, support, overlap, coverage
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def _weighted_mean(v: np.ndarray, w: np.ndarray) -> float | None:
    ok = np.isfinite(v) & np.isfinite(w) & (w > 0)
    if not ok.any() or w[ok].sum() <= 0:
        return None
    return float(np.sum(v[ok] * w[ok]) / np.sum(w[ok]))


def _h5_rows(iso, cfg, block, positions, atom_rows, climate_factors, hydro_h5, future, fleet_scenarios) -> list[dict]:
    """Technological and climatic channels, kept apart, before the selection (all eligible atoms) and after it (selected atoms, rule B0 and I, P1, S00, central)."""
    rows: list[dict] = []
    if not any(key[0] == "central" for key in positions):
        return rows
    ref = block("central", cfg.reference_member)
    ref = (ref if ref is not None else _EMPTY_ATOMS).set_index("atom_id")
    sel = pd.DataFrame(atom_rows)
    if len(sel):
        sel = sel[
            sel["land_scenario"].eq("central")
            & sel["cost_scenario"].eq("S00")
            & sel["pooling"].eq(POOL_P1)
        ]
    factors = None
    if climate_factors is not None:
        _need(
            climate_factors,
            (
                "technology",
                "member",
                "cell_id",
                "rsds_factor",
                "temp_factor",
                "wind_factor",
                "dt_k",
            ),
            "climate_factors",
        )
        factors = climate_factors.copy()
        factors["atom_id"] = [
            k.atom_id(t, int(c))
            for t, c in zip(factors["technology"], factors["cell_id"], strict=True)
        ]
    fleets = sorted(set(sel["fleet_scenario"])) if len(sel) else []
    for m in future:
        mem = block("central", m)
        if mem is None:
            continue
        mem = mem.set_index("atom_id")
        common = mem.index.intersection(ref.index)
        d_e = (mem.loc[common, "e_mwh"] - ref.loc[common, "e_mwh"]).astype(float)
        stages = [("before_selection", RULE_B0, "none", pd.Series(1.0, index=common))]
        for f in fleets:
            for rule in cfg.rules:
                s = sel[sel["member"].eq(m) & sel["fleet_scenario"].eq(f) & sel["rule"].eq(rule)]
                w = s.set_index("atom_id")["x"].reindex(common).fillna(0.0)
                stages.append(("after_selection", rule, f, w))
        for stage, rule, f, w in stages:
            for tech in (TECH_SOLAR, TECH_WIND):
                sel_t = pd.Series([a.startswith(tech + ":") for a in common], index=common)
                dt = d_e[sel_t] * w[sel_t]
                loss = float((-dt.clip(upper=0.0)).sum())
                gain = float(dt.clip(lower=0.0).sum())
                base = {
                    "country_code": iso,
                    "technology": tech,
                    "fleet_scenario": f,
                    "member": m,
                    "stage": stage,
                    "rule": rule,
                }
                for comp, val in (("gross_loss_mwh_yr", loss), ("gross_gain_mwh_yr", gain)):
                    rows.append(
                        {
                            **base,
                            "channel": CH_TECHNOLOGICAL,
                            "component": comp,
                            "value": val,
                            "unit": "MWh/yr",
                            "basis": "energy_difference_to_reference_member",
                            "status": "evaluated",
                        }
                    )
                # climatic C1
                if factors is None:
                    rows.extend(_h5_climatic_null_rows(base, tech, "not_evaluable"))
                    continue
                fm = factors[factors["member"].eq(m) & factors["technology"].eq(tech)].set_index(
                    "atom_id"
                )
                ids = common[sel_t.to_numpy()]
                if stage == "after_selection" and not bool((w[ids] > 0).any()):
                    # the member selects no atom of this technology: its components are stated, null, never absent or renamed
                    rows.extend(_h5_climatic_null_rows(base, tech, H5_NO_SELECTION))
                    continue
                ww = (mem.loc[ids, "e_mwh"] * w[ids]).to_numpy(dtype=float)
                fm = fm.reindex(ids)
                if tech == TECH_SOLAR:
                    lr = _weighted_mean(np.log(fm["rsds_factor"].to_numpy(dtype=float)), ww)
                    lt = _weighted_mean(np.log(fm["temp_factor"].to_numpy(dtype=float)), ww)
                    if lr is None or lt is None:
                        rows.extend(_h5_climatic_null_rows(base, tech, "not_evaluable"))
                    else:
                        sh, ok = k.log_shares(
                            {"radiation": math.exp(lr), "temperature": math.exp(lt)}
                        )
                        for comp, v in sh.items():
                            rows.append(
                                {
                                    **base,
                                    "channel": CH_CLIMATIC_C1,
                                    "component": f"{comp}_log_share",
                                    "value": None if not ok else v,
                                    "unit": "share",
                                    "basis": BASIS_LOG_EXACT,
                                    "status": "evaluated" if ok else "not_evaluable",
                                }
                            )
                else:
                    lw = _weighted_mean(np.log(fm["wind_factor"].to_numpy(dtype=float)), ww)
                    dtk = _weighted_mean(fm["dt_k"].to_numpy(dtype=float), ww)
                    for comp, v, unit in (
                        ("mean_ln_delta_wind", lw, "ln"),
                        ("mean_dt_k", dtk, "K"),
                    ):
                        rows.append(
                            {
                                **base,
                                "channel": CH_CLIMATIC_C1,
                                "component": comp,
                                "value": v,
                                "unit": unit,
                                "basis": BASIS_FACTOR_LEVEL,
                                "status": "evaluated" if v is not None else "not_evaluable",
                            }
                        )
        for f in fleet_scenarios:
            if f not in fleets:
                rows.extend(_h5_no_selection(iso, cfg, m, f))
    hydro = hydro_h5 or {}
    rows.append(
        {
            "country_code": iso,
            "technology": "hydro",
            "fleet_scenario": "not_applicable",
            "member": "ensemble",
            "stage": "before_selection",
            "rule": RULE_B0,
            "channel": CH_TECHNOLOGICAL,
            "component": "prevalence_robust_negative",
            "value": hydro.get("prevalence_robust_negative"),
            "unit": "share_of_capacity",
            "basis": BASIS_PREVALENCE,
            "status": "evaluated"
            if hydro.get("prevalence_robust_negative") is not None
            else "not_evaluable",
        }
    )
    return rows


def _h5_climatic_null_rows(base: dict, tech: str, status: str) -> list[dict]:
    """The climatic C1 components of a technology with a null value and an explicit state (`no_selection` or `not_evaluable`): the rows of the contract, never a state used as a component name."""
    return [
        {**base, "channel": CH_CLIMATIC_C1, "component": component, "value": None, "unit": unit, "basis": BASIS_NOT_EVALUABLE, "status": status}
        for component, unit in H5_CLIMATIC_COMPONENTS[tech]
    ]


def _h5_no_selection(iso, cfg, member, fleet) -> list[dict]:
    """The `after_selection` rows of a fleet scenario in which nothing is selected: every component, with a null value and its state."""
    out = []
    for rule in cfg.rules:
        for tech in (TECH_SOLAR, TECH_WIND):
            for channel, components in ((CH_TECHNOLOGICAL, H5_TECHNOLOGICAL_COMPONENTS), (CH_CLIMATIC_C1, H5_CLIMATIC_COMPONENTS[tech])):
                for component, unit in components:
                    out.append(
                        {
                            "country_code": iso,
                            "technology": tech,
                            "fleet_scenario": fleet,
                            "member": member,
                            "stage": "after_selection",
                            "rule": rule,
                            "channel": channel,
                            "component": component,
                            "value": None,
                            "unit": unit,
                            "basis": BASIS_NOT_EVALUABLE,
                            "status": H5_NO_SELECTION,
                        }
                    )
    return out


def _native_count(support_ids: pd.Series) -> int:
    ids: set[str] = set()
    for s in support_ids.dropna().unique():
        ids.update(str(s)[1:].split("-"))
    return len(ids)


def _regional_potential(iso: str, atoms: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (t, m, land, gid), g in atoms.groupby(
        ["technology", "member", "land_scenario", "region_gid"], dropna=False, sort=True
    ):
        nn = _native_count(g["support_id"])
        rows.append(
            {
                "country_code": iso,
                "technology": t,
                "member": m,
                "land_scenario": land,
                "region_gid": None if pd.isna(gid) else gid,
                "assignment": "assigned" if not pd.isna(gid) else "unassigned",
                "n_cells_005": len(g),
                "n_native_cells": nn,
                "cells_per_native": (len(g) / nn) if nn else None,
                "potential_mw": float(g["p_mw"].sum()),
                "potential_mwh_yr": float(g["e_mwh"].sum()),
            }
        )
    return _frame(rows, RegionalPotentialRow)


def _supply_curves(iso: str, atoms: pd.DataFrame, cfg: AdaptiveExpansionConfig) -> pd.DataFrame:
    rows = []
    shares = np.linspace(0.0, 1.0, cfg.supply_curve_points)
    for (t, m, land), g in atoms.groupby(["technology", "member", "land_scenario"], sort=True):
        for cost in cfg.cost_scenarios:
            col = f"lcoe_{cost}"
            ok = k.eligible_mask(g["e_mwh"].to_numpy(), g[col].to_numpy())
            if not ok.any():
                continue
            h = g[ok]
            h = h.assign(atom_id=_atom_ids(h))
            for gid, gg in [(None, h)] + [(r, x) for r, x in h.groupby("region_gid", sort=True)]:
                order = k.sort_order(gg[col].to_numpy(), gg["atom_id"].to_numpy())
                e = gg["e_mwh"].to_numpy()[order]
                lcv = gg[col].to_numpy()[order]
                cum = np.cumsum(e)
                tot = cum[-1]
                for s in shares:
                    j = min(int(np.searchsorted(cum, s * tot, side="left")), len(cum) - 1)
                    rows.append(
                        {
                            "country_code": iso,
                            "technology": t,
                            "member": m,
                            "land_scenario": land,
                            "cost_scenario": cost,
                            "region_gid": gid,
                            "share_of_potential": float(s),
                            "cumulative_energy_mwh_yr": float(s * tot),
                            "marginal_lcoe_usd_mwh": float(lcv[j]),
                        }
                    )
    return _frame(rows, SupplyCurveRow)


def _cell_support_rows(iso: str, cell_support: pd.DataFrame | None) -> pd.DataFrame:
    if cell_support is None or cell_support.empty:
        return _frame([], CellSupportRow)
    df = cell_support.copy()
    df["country_code"] = iso
    df["grid_assumption"] = NATIVE_GRID_ASSUMPTION
    return df[list(CellSupportRow.model_fields)]


def _overlap_rows(iso, atoms, overlap_cells, cfg) -> pd.DataFrame:
    if overlap_cells is None or overlap_cells.empty:
        return _frame([], OverlapRow)
    ref = atoms[atoms["land_scenario"].eq("central") & atoms["member"].eq(cfg.reference_member)]
    pot = ref.groupby(["technology", "cell_id"])["p_mw"].max()
    rows = []
    for t, f, c, n, mw in zip(
        overlap_cells["technology"],
        overlap_cells["fleet_scenario"],
        overlap_cells["cell_id"],
        overlap_cells["n_units"],
        overlap_cells["capacity_mw"],
        strict=True,
    ):
        rows.append(
            {
                "country_code": iso,
                "technology": t,
                "fleet_scenario": f,
                "cell_id": int(c),
                "cell_potential_mw": float(pot.get((t, int(c)), 0.0)),
                "fleet_capacity_mw": float(mw),
                "n_units": int(n),
                "overlap_state": OV_OVERLAP,
                "potential_basis": POTENTIAL_BASIS,
            }
        )
    return _frame(rows, OverlapRow)


def _coverage_rows(iso: str, fleet_coverage: pd.DataFrame | None) -> pd.DataFrame:
    if fleet_coverage is None or fleet_coverage.empty:
        return _frame([], CoverageRow)
    rows = []
    for t, s, c, n, mw in zip(
        fleet_coverage["technology"],
        fleet_coverage["scenario"],
        fleet_coverage["coverage_class"],
        fleet_coverage["n"],
        fleet_coverage["capacity_mw"],
        strict=True,
    ):
        cc = str(c)
        if cc == "included":
            grp = CG_ASSESSED
        elif "no_cell" in cc or "outside" in cc or "no_pixel" in cc:
            grp = CG_OUTSIDE_GRID
        elif "no_row" in cc or "no_input" in cc or "no_wind" in cc or "forcing" in cc:
            grp = CG_ABSENT_FORCING
        else:
            grp = CG_OTHER
        rows.append(
            {
                "country_code": iso,
                "technology": t,
                "fleet_scenario": s,
                "coverage_group": grp,
                "m2_class": cc,
                "n_units": int(n),
                "capacity_mw": float(mw),
                "note": "class of M2 kept in m2_class; the group is a reading aid",
            }
        )
    return _frame(rows, CoverageRow)
