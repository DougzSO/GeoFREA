"""F6 lcoe_modeling end to end for one country: the deterministic cost scenarios, their summaries and the nominal supply curves per technology.

Reads, per technology, `potential_<tech>__central.parquet` (F5), `candidates_<tech>__central.parquet` (F3: the real distances),
`forcing.parquet` and `members.yaml` (F4); writes under `outputs/<ISO3>/lcoe_modeling/data/`:

  - `lcoe_scenarios_<tech>.parquet`: the cost scenarios (S00 nominal, the one-at-a-time rows, the corners S15 and S16), each with its full parameter vector
    (M-F6-13);
  - `lcoe_summary_<tech>.parquet`: per (cell, member), the nominal LCOE, the deterministic envelope `[S15, S16]`, the eight individual swings and the
    interaction residual (M-F6-06);
  - `lcoe_cf_sensitivity_<tech>.parquet`: per (cell, member), the LCOE at the two ends of the range of `gamma` or `eta_loss`, separate from the cost envelope;
  - `supply_curve_<tech>.parquet`: per member, the cells in increasing nominal LCOE with cumulative capacity and energy (M-F6-06);
  - `lcoe_nominal_<tech>__<scenario>.parquet`, for the restrictive and permissive land scenarios: the nominal LCOE per cell and member (D-F6-018).

Nothing is read before every parameter, range and price year is checked and the monotonicity conditions of the envelope hold: a missing or failing one
raises `LcoeMissingInputError` listing all of them (A-09). Members are the outer loop and cells are processed in blocks of every scenario, so the memory
stays under `memory.max_batch_gb` (A-10, D-F6-005). Nothing is drawn: the run is deterministic. See docs/phases/F6_lcoe_modeling.md for the decisions.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.climate_forcing.members import REFERENCE_MEMBER_ID, required_channels
from geofrea.config_models.land_availability import ELEVATION_COLUMN
from geofrea.core import paths as core_paths
from geofrea.core.cache_key import file_sha256
from geofrea.core.checkpoint import CheckpointStore, make_key
from geofrea.core.code_fingerprint import cached_code_fingerprint
from geofrea.core.config_schemas import TechnologiesFile
from geofrea.core.constants import PRICE_BASE_YEAR_USD
from geofrea.core.run_logging import PeriodicProgress
from geofrea.core.scale import scaled_name
from geofrea.core.schemas import CountryParams
from geofrea.core.tables import TableWriter, write_table
from geofrea.land_eligibility.scenarios import LAND_SCENARIOS
from geofrea.lcoe_modeling.inputs import (
    LcoeInputError,
    ResolvedLcoe,
    cells_per_block,
    read_member_ids,
    read_member_inputs,
    resolve_all,
)
from geofrea.lcoe_modeling.kernel import (
    ENERGY_PARAMETER_KEY,
    KERNEL_PARAMETER_KEYS,
    KERNEL_VERSION,
    CellInputs,
    SampleInputs,
    lcoe_block,
)
from geofrea.lcoe_modeling.scenarios import (
    SCENARIO_KEYS,
    SWING_COLUMNS,
    ScenarioSummary,
    build_scenarios,
    samples_from_scenarios,
    summarize_scenarios,
)
from geofrea.lcoe_modeling.supply_curve import supply_curve
from geofrea.lcoe_modeling.table_schemas import (
    LCOE_TABLE_SCHEMA_VERSION,
    LcoeCfSensitivityRow,
    LcoeNominalRow,
    LcoeScenarioRow,
    LcoeSummaryRow,
    SupplyCurveRow,
)

logger = logging.getLogger("geofrea.lcoe_modeling.pipeline")

PROVENANCE_KEY = "geofrea_lcoe_provenance"
CENTRAL_SCENARIO = LAND_SCENARIOS[0]
OTHER_SCENARIOS = LAND_SCENARIOS[1:]  # nominal LCOE only (D-F6-018)


class TechLcoe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    technology: str
    n_scenarios: int
    cells_per_block: int
    n_cells: int
    n_members: int
    n_rows: int
    n_nonfinite_nominal: int
    n_nonfinite_scenarios: int  # scenario entries that are not finite, over every cell-member
    lcoe_nominal_m0_min: float | None
    lcoe_nominal_m0_median: float | None
    n_excluded_cell_members: int = 0  # left out because the distance or the PV zone is missing (never given a zero cost)
    long_distance_share_of_capacity: float | None = None  # share of the reference member's capacity beyond `long_distance_flag_km` of a substation
    lcoe_summary: Path
    lcoe_scenarios: Path
    lcoe_cf_sensitivity: Path
    envelope_conditions: dict[str, object]
    supply_curve: Path
    supply_curve_below_elevation_sensitivity: Path | None = (
        None  # OQ-058: the curve without the cells above the sensitivity altitude
    )
    lcoe_nominal_scenarios: dict[str, Path]


class LcoeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    technologies: dict[str, TechLcoe]


def lcoe_dir(iso: str) -> Path:
    path = core_paths.output_dir(iso, "lcoe_modeling", "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


def iter_member_blocks(
    cells: CellInputs,
    scenario_samples: SampleInputs,
    cf_samples: SampleInputs,
    block_cells: int,
) -> Iterator[tuple[slice, np.ndarray, np.ndarray]]:
    """For each block of at most `block_cells` cells: the slice, the LCOE of every scenario `(C, S)` and the LCOE at the CF sensitivity ends `(C, 3)`.

    Implements: A-10.

    Only one block is alive at a time, so the peak is bounded by the block size and not by the number of cells.
    """
    for start in range(0, len(cells), block_cells):
        window = slice(start, min(start + block_cells, len(cells)))
        part = cells.take(window)
        yield window, lcoe_block(part, scenario_samples), lcoe_block(part, cf_samples)


def _check_summary(summary: ScenarioSummary, member: str) -> None:
    """V-03: positive costs, an envelope that brackets the nominal LCOE, non-negative individual effects."""
    tol = 1e-9
    swings = np.column_stack([summary.swings[c] for c in SWING_COLUMNS])
    with np.errstate(invalid="ignore"):
        broken = (
            (summary.nominal < 0).any()
            or (summary.envelope_low > summary.nominal * (1 + tol) + tol).any()
            or (summary.nominal > summary.envelope_high * (1 + tol) + tol).any()
            or (swings[np.isfinite(swings)] < -tol * max(1.0, float(np.nanmax(np.abs(swings)) if np.isfinite(swings).any() else 1.0))).any()
        )
    if broken:
        raise LcoeInputError(f"member {member}: a summary breaks its invariants (V-03)")


def _provenance(
    resolved: ResolvedLcoe,
    scenario_ids: Sequence[str],
    block_cells: int,
    max_batch_gb: float,
    production: bool,
) -> dict[str, str]:
    payload = {
        "technology": resolved.technology,
        "cf_model": resolved.cf_model_name,
        "nominal_parameters": dict(resolved.nominal),
        "ranges": {r.name: [r.low, r.nominal, r.high] for r in resolved.ranges},
        "scenario_parameters": list(SCENARIO_KEYS),
        "scenarios": list(scenario_ids),
        "energy_parameter": resolved.energy_key,
        "envelope": "deterministic: S15 (every parameter at its favorable limit) to S16 (every parameter at its adverse limit); not a percentile or an interval",
        "envelope_conditions": resolved.envelope,
        "technology_tag": resolved.technology,
        "kernel_version": KERNEL_VERSION,
        "price_base_year_usd": PRICE_BASE_YEAR_USD,
        "cells_per_block": block_cells,
        "max_batch_gb": max_batch_gb,
        "c3_applied": False,
        "production": production,
        "group3": None
        if resolved.group3 is None
        else {
            "boundary": "radial connection only: line, bay at the receiving substation and access road, divided by reference_project_mw; no network reinforcement",
            "long_distance_flag_km": resolved.group3.long_distance_flag_km,
            "degradation": "by PVCZ thermal zone (median to mean)"
            if resolved.group3.degradation.by_zone is not None
            else "reference turbine vintages (range)",
            "currency": "constant 2024 USD (World Bank GDP deflator and 2024 average exchange rate)",
            "road_cost_excluded": resolved.group3.road_cost_excluded,
            "warning": "the access road is not billed (no sourced road cost): the LCOE is a lower bound; sensitivity road_cost_high"
            if resolved.group3.road_cost_excluded
            else None,
        },
    }
    return {PROVENANCE_KEY: json.dumps(payload, sort_keys=True)}


def _empty_summary_frame() -> pd.DataFrame:
    columns = {"cell_id": "int64", "member": "object", "lcoe_nominal": "float64", "lcoe_envelope_low": "float64", "lcoe_envelope_high": "float64"}
    columns.update({c: "float64" for c in SWING_COLUMNS})
    columns.update({"interaction_residual": "float64", "n_nonfinite": "int64"})
    return pd.DataFrame({name: pd.Series(dtype=dtype) for name, dtype in columns.items()})


def _empty_cf_frame() -> pd.DataFrame:
    columns = {"cell_id": "int64", "member": "object"}
    columns.update({c: "float64" for c in ("lcoe_nominal", "cf_nominal", "cf_at_x_min", "cf_at_x_max", "lcoe_at_x_min", "lcoe_at_x_max")})
    return pd.DataFrame({name: pd.Series(dtype=dtype) for name, dtype in columns.items()})


def _empty_supply_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "member": pd.Series(dtype="object"),
            "rank": pd.Series(dtype="int64"),
            "cell_id": pd.Series(dtype="int64"),
            "lcoe_nominal": pd.Series(dtype="float64"),
            "cum_P_GW": pd.Series(dtype="float64"),
            "cum_E_TWh": pd.Series(dtype="float64"),
        }
    )


def _save_member(store: CheckpointStore, result: dict) -> None:
    """Store a finished member: its frames first and the record with its totals last, so a member is whole in the store or absent from it."""
    name = result["member"]
    stored = store.save_frame(f"{name}_summary", result["summary"]) if result["summary"] is not None else True
    stored = (store.save_frame(f"{name}_cf", result["cf"]) if result["cf"] is not None else True) and stored
    stored = store.save_frame(f"{name}_supply", result["supply"]) and stored
    if result["below"] is not None:
        stored = store.save_frame(f"{name}_below", result["below"]) and stored
    if not stored:
        return  # the disk bound stopped it: this member is computed again after an interruption
    arrays = {"cell_id": result["cell_id"]}
    if result["nominal_all"] is not None:
        arrays["nominal_all"] = result["nominal_all"]
    meta = {
        key: result[key]
        for key in ("n_rows", "n_nonfinite", "n_scenario_nonfinite", "n_excluded", "long_distance_share", "is_reference")
    }
    meta["has_summary"] = result["summary"] is not None
    meta["has_below"] = result["below"] is not None
    store.save_arrays(f"{name}_meta", arrays, meta)


def _member_stored(store: CheckpointStore, member: str) -> bool:
    return store.exists(f"{member}_meta")


def _load_member(store: CheckpointStore, member: str) -> dict | None:
    """The stored result of a member, or None when any of its units is absent or unreadable (the member is then computed)."""
    stored = store.load_arrays(f"{member}_meta")
    if stored is None:
        return None
    arrays, meta = stored
    summary = store.load_frame(f"{member}_summary") if meta["has_summary"] else None
    cf = store.load_frame(f"{member}_cf") if meta["has_summary"] else None
    supply = store.load_frame(f"{member}_supply")
    below = store.load_frame(f"{member}_below") if meta["has_below"] else None
    if (meta["has_summary"] and (summary is None or cf is None)) or supply is None or (meta["has_below"] and below is None):
        return None
    return {
        "member": member,
        "cell_id": arrays["cell_id"],
        "summary": summary,
        "cf": cf,
        "supply": supply,
        "below": below,
        "nominal_all": arrays.get("nominal_all"),
        **{key: meta[key] for key in ("n_rows", "n_nonfinite", "n_scenario_nonfinite", "n_excluded", "long_distance_share", "is_reference")},
    }


def build_scenario_nominal(
    resolved: ResolvedLcoe,
    nominal_samples: SampleInputs,
    x_range: tuple[float, float],
    *,
    potential_path: Path,
    candidates_path: Path,
    forcing_path: Path,
    members: Sequence[str],
    out_path: Path,
    provenance: dict[str, str],
) -> Path:
    """The nominal LCOE per cell and member of one land scenario, with no draws.

    Implements: M-F6-06, D-F6-018.

    Raises:
        LcoeInputError: an input table breaks its contract (as for the central scenario).
    """
    with TableWriter(
        out_path,
        schema_version=LCOE_TABLE_SCHEMA_VERSION,
        row_model=LcoeNominalRow,
        compression="zstd",
        extra_metadata=provenance,
        empty_frame=pd.DataFrame(
            {
                "cell_id": pd.Series(dtype="int64"),
                "member": pd.Series(dtype="object"),
                "lcoe_nominal": pd.Series(dtype="float64"),
            }
        ),
    ) as writer:
        for item in read_member_inputs(
            resolved,
            potential_path=potential_path,
            candidates_path=candidates_path,
            forcing_path=forcing_path,
            members=members,
            x_range=x_range,
        ):
            writer.write(
                pd.DataFrame(
                    {
                        "cell_id": item.cell_id,
                        "member": np.full(len(item.cell_id), item.member, dtype=object),
                        "lcoe_nominal": lcoe_block(item.cells, nominal_samples)[:, 0],
                    }
                )
            )
    return out_path


def build_technology_lcoe(
    iso: str,
    resolved: ResolvedLcoe,
    *,
    potential_path: Path,
    candidates_path: Path,
    forcing_path: Path,
    members: Sequence[str],
    out_dir: Path,
    max_batch_gb: float,
    production: bool = False,
    other_scenarios: Mapping[str, tuple[Path, Path]] | None = None,
    elevation_sensitivity_m: float | None = None,
) -> TechLcoe:
    """Scenarios, summary, capacity-factor sensitivity and supply curve of one technology.

    Implements: M-F6-01, M-F6-05, M-F6-06, M-F6-13.

    With `elevation_sensitivity_m` (OQ-058) a second supply curve is written without the candidates above that altitude
    (`supply_curve_<tech>__below_<N>m.parquet`); the summary and the central curve keep every candidate.

    Raises:
        LcoeInputError: an input table breaks its contract.
        KernelInputError: a sample or cell is outside the domain of the kernel.
    """
    tech = resolved.technology
    by_name = {r.name: r for r in resolved.ranges}
    scenarios = build_scenarios({k: by_name[k] for k in SCENARIO_KEYS}, resolved.nominal, resolved.energy_key)
    scenario_samples = samples_from_scenarios(scenarios)
    nominal_samples = scenario_samples.take(slice(0, 1))
    energy_range = by_name[resolved.energy_key]
    x_range = (energy_range.low, energy_range.high)
    # the capacity-factor sensitivity: the nominal vector with the energy parameter at the nominal value and at each end of its range
    cf_samples = SampleInputs.from_mapping(
        {
            **{k: float(resolved.nominal[k]) for k in KERNEL_PARAMETER_KEYS},
            ENERGY_PARAMETER_KEY: np.array([energy_range.nominal, energy_range.low, energy_range.high]),
        },
        3,
    )
    block_cells = cells_per_block(max_batch_gb, len(scenarios) + 3)
    out_dir = Path(out_dir)
    provenance = _provenance(resolved, list(scenarios['scenario_id']), block_cells, max_batch_gb, production)

    summary_path = out_dir / scaled_name("lcoe_modeling", f"lcoe_summary_{tech}.parquet")
    supply_path = out_dir / scaled_name("lcoe_modeling", f"supply_curve_{tech}.parquet")
    below_path = (
        None
        if elevation_sensitivity_m is None
        else out_dir / scaled_name("lcoe_modeling", f"supply_curve_{tech}__below_{elevation_sensitivity_m:.0f}m.parquet")
    )
    elevation_of = (
        None
        if below_path is None
        else pd.read_parquet(candidates_path, columns=["cell_id", ELEVATION_COLUMN]).set_index(
            "cell_id"
        )[ELEVATION_COLUMN]
    )
    scenarios_path = out_dir / scaled_name("lcoe_modeling", f"lcoe_scenarios_{tech}.parquet")
    cf_path = out_dir / scaled_name("lcoe_modeling", f"lcoe_cf_sensitivity_{tech}.parquet")
    cf_provenance = {
        **provenance,
        "geofrea_cf_sensitivity": json.dumps(
            {"energy_parameter": resolved.energy_key, "x_min": energy_range.low, "x_nominal": energy_range.nominal, "x_max": energy_range.high}, sort_keys=True
        ),
    }
    if resolved.group3 is not None and resolved.group3.road_cost_excluded:
        logger.warning(
            "%s %s: the access road is not billed (road_cost_excluded, no sourced cost): the LCOE is a lower bound; see sensitivity road_cost_high", iso, tech
        )
    progress = PeriodicProgress(logger, len(members), f"{iso} {tech} LCOE members", every=5)
    n_rows = n_nonfinite_nominal = n_scenario_nonfinite = n_excluded_total = 0
    long_distance_share: float | None = None
    seen_cells: set[int] = set()
    m0_nominal: np.ndarray | None = None
    # the finished members are kept in `interim/<ISO>/lcoe_modeling/<tech>_ckpt` (COMMAND 98): a member does not depend on another (nothing is drawn), so a run that starts again after an interruption takes them from the store, in the same order
    store = CheckpointStore(
        core_paths.interim(iso, "lcoe_modeling") / f"{tech}_ckpt",
        make_key(
            provenance=provenance[PROVENANCE_KEY],
            inputs=[file_sha256(path_) for path_ in (potential_path, candidates_path, forcing_path)],
            members=list(members),
            elevation_sensitivity_m=elevation_sensitivity_m,
            code=cached_code_fingerprint("lcoe_modeling"),
        ),
        label=f"{iso} {tech} LCOE members",
    )

    def read_members(names: Sequence[str]) -> Iterator:
        return read_member_inputs(
            resolved,
            potential_path=potential_path,
            candidates_path=candidates_path,
            forcing_path=forcing_path,
            members=names,
            x_range=x_range,
            known_members=members,
        )

    def compute_member(item) -> dict:
        """The summary, the supply curve and the totals of one member; stored at once."""
        nominal_all = np.empty(len(item.cells))
        frames = []
        cf_frames = []
        n_nonfinite = n_scenario_nonfinite_member = 0
        for window, block, cf_block in iter_member_blocks(item.cells, scenario_samples, cf_samples, block_cells):
            stats = summarize_scenarios(block, scenarios)
            _check_summary(stats, item.member)
            nominal_all[window] = stats.nominal
            n_nonfinite += int((~np.isfinite(stats.nominal)).sum())
            n_scenario_nonfinite_member += int(stats.n_nonfinite.sum())
            ids = item.cell_id[window]
            names = np.full(window.stop - window.start, item.member, dtype=object)
            frames.append(
                pd.DataFrame(
                    {
                        "cell_id": ids,
                        "member": names,
                        "lcoe_nominal": stats.nominal,
                        "lcoe_envelope_low": stats.envelope_low,
                        "lcoe_envelope_high": stats.envelope_high,
                        **{column: stats.swings[column] for column in SWING_COLUMNS},
                        "interaction_residual": stats.interaction_residual,
                        "n_nonfinite": stats.n_nonfinite,
                    }
                )
            )
            cells_here = item.cells.take(window)
            factor = cells_here.energy_offset[:, None] + cells_here.energy_slope[:, None] * np.array([[energy_range.nominal, energy_range.low, energy_range.high]])
            cf_here = item.cf[window]
            cf_frames.append(
                pd.DataFrame(
                    {
                        "cell_id": ids,
                        "member": names,
                        "lcoe_nominal": cf_block[:, 0],
                        "cf_nominal": cf_here,
                        "cf_at_x_min": cf_here * factor[:, 1],
                        "cf_at_x_max": cf_here * factor[:, 2],
                        "lcoe_at_x_min": cf_block[:, 1],
                        "lcoe_at_x_max": cf_block[:, 2],
                    }
                )
            )
        is_reference = item.member == REFERENCE_MEMBER_ID
        share = None
        if is_reference:
            capacity = float(item.cells.p_mw.sum())
            flag_km = resolved.group3.long_distance_flag_km if resolved.group3 else None
            if capacity > 0 and flag_km is not None:
                share = float(item.cells.p_mw[item.cells.dist_sub_km > flag_km].sum() / capacity)
        below = None
        if below_path is not None:
            keep = elevation_of.reindex(item.cell_id).to_numpy(dtype="float64") <= elevation_sensitivity_m
            below = supply_curve(
                item.member, item.cell_id[keep], nominal_all[keep], item.cells.p_mw[keep], item.cells.energy_mwh[keep]
            )
        result = {
            "member": item.member,
            "cell_id": item.cell_id,
            "summary": pd.concat(frames, ignore_index=True) if frames else None,
            "cf": pd.concat(cf_frames, ignore_index=True) if cf_frames else None,
            "supply": supply_curve(item.member, item.cell_id, nominal_all, item.cells.p_mw, item.cells.energy_mwh),
            "below": below,
            "nominal_all": nominal_all if is_reference else None,
            "n_rows": len(item.cells),
            "n_nonfinite": n_nonfinite,
            "n_scenario_nonfinite": n_scenario_nonfinite_member,
            "n_excluded": item.n_excluded,
            "long_distance_share": share,
            "is_reference": is_reference,
        }
        _save_member(store, result)
        return result

    with (
        TableWriter(
            summary_path,
            schema_version=LCOE_TABLE_SCHEMA_VERSION,
            row_model=LcoeSummaryRow,
            compression="zstd",
            extra_metadata=provenance,
            empty_frame=_empty_summary_frame(),
        ) as summary_writer,
        TableWriter(
            cf_path,
            schema_version=LCOE_TABLE_SCHEMA_VERSION,
            row_model=LcoeCfSensitivityRow,
            compression="zstd",
            extra_metadata=cf_provenance,
            empty_frame=_empty_cf_frame(),
        ) as cf_writer,
        TableWriter(
            supply_path,
            schema_version=LCOE_TABLE_SCHEMA_VERSION,
            row_model=SupplyCurveRow,
            compression="zstd",
            extra_metadata=provenance,
            empty_frame=_empty_supply_frame(),
        ) as supply_writer,
        (
            nullcontext()
            if below_path is None
            else TableWriter(
                below_path,
                schema_version=LCOE_TABLE_SCHEMA_VERSION,
                row_model=SupplyCurveRow,
                compression="zstd",
                extra_metadata=provenance,
                empty_frame=_empty_supply_frame(),
            )
        ) as below_writer,
    ):
        stored = {m for m in members if _member_stored(store, m)}
        todo = [m for m in members if m not in stored]
        generator = read_members(todo) if todo else iter(())  # nothing is read while every member is stored
        ahead = next(generator, None)
        for member in members:
            result = None
            if member in stored:
                result = _load_member(store, member)
                if result is None:  # a unit went bad after it was seen: this member is computed now, on its own
                    item = next(read_members([member]), None)
                    result = None if item is None else compute_member(item)
            elif ahead is not None and ahead.member == member:
                item, ahead = ahead, next(generator, None)
                result = compute_member(item)
            if result is None:
                continue  # a member with no F5 rows yields nothing
            if result["summary"] is not None:
                summary_writer.write(result["summary"])
                cf_writer.write(result["cf"])
            n_rows += result["n_rows"]
            n_nonfinite_nominal += result["n_nonfinite"]
            n_scenario_nonfinite += result["n_scenario_nonfinite"]
            seen_cells.update(result["cell_id"].tolist())
            supply_writer.write(result["supply"])
            if below_writer is not None:
                below_writer.write(result["below"])
            n_excluded_total += result["n_excluded"]
            if result["is_reference"]:
                m0_nominal = result["nominal_all"]
                long_distance_share = result["long_distance_share"]
            progress.step()
    store.clear()  # the tables are written and closed: nothing is left to resume
    write_table(
        scenarios,
        scenarios_path,
        schema_version=LCOE_TABLE_SCHEMA_VERSION,
        row_model=LcoeScenarioRow,
        extra_metadata=provenance,
    )
    scenario_tables = {
        scenario: build_scenario_nominal(
            resolved,
            nominal_samples,
            x_range,
            potential_path=potential,
            candidates_path=candidates,
            forcing_path=forcing_path,
            members=members,
            out_path=out_dir / scaled_name("lcoe_modeling", f"lcoe_nominal_{tech}__{scenario}.parquet"),
            provenance=provenance,
        )
        for scenario, (potential, candidates) in (other_scenarios or {}).items()
    }
    finite_m0 = m0_nominal[np.isfinite(m0_nominal)] if m0_nominal is not None else np.array([])
    result = TechLcoe(
        technology=tech,
        n_scenarios=len(scenarios),
        cells_per_block=block_cells,
        n_cells=len(seen_cells),
        n_members=len(members),
        n_rows=n_rows,
        n_nonfinite_nominal=n_nonfinite_nominal,
        n_nonfinite_scenarios=n_scenario_nonfinite,
        lcoe_nominal_m0_min=float(finite_m0.min()) if finite_m0.size else None,
        lcoe_nominal_m0_median=float(np.median(finite_m0)) if finite_m0.size else None,
        n_excluded_cell_members=n_excluded_total,
        long_distance_share_of_capacity=long_distance_share,
        lcoe_summary=summary_path,
        lcoe_scenarios=scenarios_path,
        lcoe_cf_sensitivity=cf_path,
        envelope_conditions=dict(resolved.envelope or {}),
        supply_curve=supply_path,
        supply_curve_below_elevation_sensitivity=below_path,
        lcoe_nominal_scenarios=scenario_tables,
    )
    logger.info(
        "%s %s: %d cell-members, %d scenarios, %d cells per block, nominal LCOE at m0 min %s median %s USD/MWh, %d non-finite scenario entries, "
        "%d cell-members excluded (missing distance or zone), %s of the capacity beyond the long-distance flag",
        iso,
        tech,
        n_rows,
        len(scenarios),
        block_cells,
        result.lcoe_nominal_m0_min,
        result.lcoe_nominal_m0_median,
        n_scenario_nonfinite,
        n_excluded_total,
        "n/a" if long_distance_share is None else f"{long_distance_share:.1%}",
    )
    return result


def build_lcoe(
    iso: str,
    technologies: TechnologiesFile,
    country_params: CountryParams,
    run_technologies: Sequence[str],
    *,
    max_batch_gb: float,
    production: bool = False,
    potential_dir: Path | None = None,
    candidates_dir: Path | None = None,
    climate_dir: Path | None = None,
    out_dir: Path | None = None,
    elevation_sensitivity: Mapping[str, float | None] | None = None,
) -> LcoeSummary:
    """F6 for `iso` and the technologies of the run, on the central land scenario and every member.

    Implements: M-F6-01 to M-F6-06.

    Raises:
        LcoeMissingInputError: any technology lacks a parameter, range or price year; raised before any input is read.
        FileNotFoundError: an F3, F4 or F5 input is absent.
    """
    resolved = resolve_all(iso, technologies, country_params, run_technologies)
    potential_dir = potential_dir or core_paths.output_dir(iso, "technical_potential", "data")
    candidates_dir = candidates_dir or core_paths.output_dir(iso, "land_eligibility", "data")
    climate_dir = climate_dir or core_paths.output_dir(iso, "climate_forcing", "data")
    out_dir = out_dir or lcoe_dir(iso)
    members_file = Path(climate_dir) / scaled_name("climate_forcing", "members.yaml")
    forcing_path = Path(climate_dir) / scaled_name("climate_forcing", "forcing.parquet")
    needed = [members_file, forcing_path]
    for tech in resolved:
        for scenario in (CENTRAL_SCENARIO, *OTHER_SCENARIOS):
            needed.append(Path(potential_dir) / scaled_name("technical_potential", f"potential_{tech}__{scenario}.parquet"))
            needed.append(Path(candidates_dir) / scaled_name("land_eligibility", f"candidates_{tech}__{scenario}.parquet"))
    absent = [str(p) for p in needed if not p.is_file()]
    if absent:
        raise FileNotFoundError(f"F6 input missing (F3, F4 and F5 must have run): {absent}")
    result = {
        tech: build_technology_lcoe(
            iso,
            res,
            potential_path=Path(potential_dir) / scaled_name("technical_potential", f"potential_{tech}__central.parquet"),
            candidates_path=Path(candidates_dir) / scaled_name("land_eligibility", f"candidates_{tech}__central.parquet"),
            forcing_path=forcing_path,
            members=read_member_ids(
                members_file, required_channels(technologies.technologies[tech].cf_model)
            ),
            out_dir=Path(out_dir),
            max_batch_gb=max_batch_gb,
            production=production,
            elevation_sensitivity_m=(elevation_sensitivity or {}).get(tech),
            other_scenarios={
                scenario: (
                    Path(potential_dir) / scaled_name("technical_potential", f"potential_{tech}__{scenario}.parquet"),
                    Path(candidates_dir) / scaled_name("land_eligibility", f"candidates_{tech}__{scenario}.parquet"),
                )
                for scenario in OTHER_SCENARIOS
            },
        )
        for tech, res in resolved.items()
    }
    return LcoeSummary(country_code=iso, technologies=result)
