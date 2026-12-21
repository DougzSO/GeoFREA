"""F7 (M-F7-01): one long table of the metrics of F5, M1, M2 and M3 by climate member, and its summary over the members.

The phase reads persisted tables and recomputes nothing. It fails, and writes nothing, when a table or a column is missing, when an M3 table is not the one
its provenance records, when a key is not unique or when a combination of the axes of a metric does not hold the whole member matrix.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel

from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name
from geofrea.core.tables import write_table
from geofrea.fleet_risk.sampling import parse_member

from .config import ClimateEvaluationConfig, Metric
from .contracts import (
    AXES,
    MEMBER_AXES,
    NATIONAL,
    NOT_APPLICABLE,
    PHASE,
    PROVENANCE_STEM,
    REFERENCE,
    SCHEMA_VERSION,
    STATE_EVALUATED,
    STATE_NO_VALUE,
    SUMMARY_NO_VALID,
    SUMMARY_NOT_COMPARABLE,
    SUMMARY_OK,
    TABLE_CATALOG,
    TABLE_ENSEMBLE,
    TABLE_MEMBERS,
    TABLE_STATES,
    CatalogRow,
    EnsembleRow,
    MemberValueRow,
    StateRow,
)

LOG = logging.getLogger(__name__)

TECHNOLOGIES_F5 = ("solar", "wind")
M3_PROVENANCE = "m3_provenance"
ALL_TYPES = "all"


class ClimateEvaluationError(RuntimeError):
    """An input of F7 is missing, is not the recorded one or does not hold the member matrix."""


class ClimateEvaluationSummary(BaseModel):
    country_code: str
    n_metrics: int
    n_member_rows: int
    n_summaries: int
    n_not_comparable: int
    climate_evaluation: Path


@dataclass
class _Source:
    frame: pd.DataFrame
    path: Path


def data_dir(iso: str, root: Path | None = None) -> Path:
    return core_paths.output_dir(iso, PHASE, "data", outputs=root)


def _content_digest(df: pd.DataFrame) -> str:
    """The content hash M3 records for its tables (independent of the row and column order)."""
    cols = sorted(df.columns)
    d = df[cols].sort_values(cols, kind="mergesort", na_position="last").reset_index(drop=True)
    return hashlib.sha256(d.to_csv(index=False).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _read(path: Path) -> _Source:
    if not path.is_file():
        raise ClimateEvaluationError(f"input table is missing: {path}")
    return _Source(pd.read_parquet(path), path)


def _load_sources(iso: str, cfg: ClimateEvaluationConfig, root: Path | None) -> tuple[dict[str, list[_Source]], dict]:
    sources: dict[str, list[_Source]] = {}
    wanted = {(m.source, m.table) for m in cfg.metrics} | {("fleet_risk", "fleet_risk_components"), ("supply_gap", "supply_gap_country")}
    for phase, table in sorted(wanted):
        folder = core_paths.output_dir(iso, phase, "data", outputs=root)
        if phase == "technical_potential":
            found = []
            for tech in TECHNOLOGIES_F5:
                source = _read(folder / scaled_name(phase, f"{table}_{tech}.parquet"))
                source.frame = source.frame.assign(technology=tech)
                found.append(source)
            sources[table] = found
        else:
            sources[table] = [_read(folder / f"{table}_{iso}.parquet")]
    record = core_paths.output_dir(iso, "adaptive_expansion", "data", outputs=root) / f"{M3_PROVENANCE}_{iso}.json"
    if not record.is_file():
        raise ClimateEvaluationError(f"the provenance of M3 is missing: {record}")
    provenance = json.loads(record.read_text(encoding="utf-8"))
    for table, found in sources.items():
        if table.startswith("m3_"):
            expected = provenance.get("output_digests", {}).get(table)
            if _content_digest(found[0].frame) != expected:
                raise ClimateEvaluationError(f"{found[0].path.name} is not the table recorded in {record.name}")
    return sources, provenance


def _require(df: pd.DataFrame, columns: list[str], what: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ClimateEvaluationError(f"{what}: missing column(s) {', '.join(missing)}")


def _text(df: pd.DataFrame, column: str, default: str = NOT_APPLICABLE) -> pd.Series:
    if column not in df.columns:
        return pd.Series(default, index=df.index, dtype=object)
    return df[column].astype(object).where(df[column].notna(), default)


def _members_of(df: pd.DataFrame, cfg: ClimateEvaluationConfig, what: str) -> pd.DataFrame:
    """`ghm`, `gcm` and `ssp` of every row, from the member id or from the columns; `m0` stays apart."""
    out = pd.DataFrame(index=df.index)
    if "member" in df.columns:
        pairs = {m: ((REFERENCE, NOT_APPLICABLE) if m == cfg.reference_member else parse_member(m)) for m in df["member"].unique()}
        out["gcm"] = df["member"].map(lambda m: pairs[m][0])
        out["ssp"] = df["member"].map(lambda m: pairs[m][1])
    else:
        _require(df, ["gcm", "ssp"], what)
        out["gcm"], out["ssp"] = df["gcm"].astype(str), df["ssp"].astype(str)
    out["gcm"] = out["gcm"].str.split("_").str[0]  # the ensemble member of the run (`_r1i1p1f1`) is not an axis
    out["ghm"] = _text(df, "ghm")
    return out


def _metric_rows(iso: str, metric: Metric, sources: list[_Source], cfg: ClimateEvaluationConfig) -> pd.DataFrame:
    parts = []
    for source in sources:
        df = source.frame
        if "row_kind" in df.columns:
            df = df[df["row_kind"].eq("member")]
        if "hydro_typology" in df.columns:
            df = df[df["hydro_typology"].eq(ALL_TYPES)]
        if metric.table == "m3_h5":
            df = df[df["member"].ne("ensemble")]  # the hydro prevalence is a state of the ensemble, not a member
        if df.empty:
            continue
        needed = [metric.value, *(c for c in (metric.denominator, metric.target) if c)]
        _require(df, needed, f"{metric.id} ({source.path.name})")
        out = _members_of(df, cfg, f"{metric.id} ({source.path.name})")
        for axis in AXES:
            out[axis] = _text(df, axis)
        if metric.source == "technical_potential":
            out["land_scenario"] = df["scenario"]
        elif "scenario" in df.columns:
            out["fleet_scenario"] = df["scenario"]
        if "region_gid" in df.columns:
            out["region"] = _text(df, "region_gid", _text(df, "region", NATIONAL) if "region" in df.columns else NATIONAL)
        elif "region" in df.columns:
            out["region"] = df["region"]
        out["value"] = pd.to_numeric(df[metric.value], errors="coerce").astype(float)
        out["unit"] = df["unit"] if metric.unit == "from_row" else metric.unit
        if "status" in df.columns:
            out["state"] = df["status"]
        else:
            out["state"] = np.where(np.isfinite(out["value"]), STATE_EVALUATED, STATE_NO_VALUE)
        out["denominator"] = pd.to_numeric(df[metric.denominator], errors="coerce").astype(float) if metric.denominator else np.nan
        out["target"] = pd.to_numeric(df[metric.target], errors="coerce").astype(float) if metric.target else np.nan
        out["source_table"] = source.path.name
        out["source_field"] = metric.value
        parts.append(out)
    if not parts:
        raise ClimateEvaluationError(f"{metric.id}: the source table has no member row")
    rows = pd.concat(parts, ignore_index=True)
    rows.loc[~np.isfinite(rows["value"]), "value"] = np.nan
    rows["country_code"] = iso
    rows["metric_id"] = metric.id
    key = [*AXES, *MEMBER_AXES]
    if rows.duplicated(key).any():
        first = rows.loc[rows.duplicated(key), key].iloc[0].to_dict()
        raise ClimateEvaluationError(f"{metric.id}: a key is not unique: {first}")
    return rows


def _check_matrix(rows: pd.DataFrame, metric: Metric, cfg: ClimateEvaluationConfig) -> None:
    """Every combination of the axes holds exactly gcm x ssp, or ghm x gcm x ssp where it has a hydrological model."""
    future = rows[rows["gcm"].ne(REFERENCE)]
    unknown = (set(future["gcm"]) - set(cfg.gcms)) | (set(future["ssp"]) - set(cfg.ssps)) | (set(future["ghm"]) - set(cfg.ghms) - {NOT_APPLICABLE})
    if unknown:
        raise ClimateEvaluationError(f"{metric.id}: member axis values outside the registered matrix: {sorted(unknown)}")
    base = len(cfg.gcms) * len(cfg.ssps)
    groups = future.assign(hydro=future["ghm"].ne(NOT_APPLICABLE)).groupby(list(AXES), sort=False)
    counts = groups.agg(n=("gcm", "size"), hydro=("hydro", "max"))
    expected = np.where(counts["hydro"], base * len(cfg.ghms), base)
    short = counts[counts["n"].to_numpy() != expected]
    if len(short):
        where = dict(zip(AXES, short.index[0], strict=True))
        raise ClimateEvaluationError(f"{metric.id}: {int(short['n'].iloc[0])} members instead of the whole matrix in {where} ({len(short)} combinations)")


def _summarise(iso: str, metric: Metric, rows: pd.DataFrame, cfg: ClimateEvaluationConfig) -> list[dict]:
    future = rows[rows["gcm"].ne(REFERENCE)]
    out = []
    for axes, group in future.groupby(list(AXES), sort=True):
        group = group.sort_values(list(MEMBER_AXES))
        valid = group[group["state"].isin(metric.valid) & group["value"].notna()]
        values = valid["value"].to_numpy(dtype=float)
        states = group["state"].value_counts().sort_index()
        row = {
            "country_code": iso,
            "metric_id": metric.id,
            **dict(zip(AXES, axes, strict=True)),
            "unit": str(group["unit"].iloc[0]),
            "n_expected": len(group),
            "n_present": len(group),
            "n_valid": len(valid),
            "n_excluded": len(group) - len(valid),
            "state_counts": ";".join(f"{s}={n}" for s, n in states.items()),
            "summary_status": SUMMARY_OK if len(valid) else SUMMARY_NO_VALID,
            "median": None,
            "min": None,
            "max": None,
            "range": None,
            "n_positive": int((values > 0).sum()),
            "n_negative": int((values < 0).sum()),
            "n_zero": int((values == 0).sum()),
            "adverse_direction": metric.adverse,
            "worst_value": None,
            "worst_member": None,
            "worst_excludes_unavailable": len(valid) < len(group),
        }
        if len(valid) and metric.target:
            target = valid["target"].to_numpy(dtype=float)
            same = np.isfinite(target).all() and np.ptp(target) <= cfg.numeric_tolerance * max(1.0, float(np.abs(target).max()))
            if not same:
                row["summary_status"] = SUMMARY_NOT_COMPARABLE
        if row["summary_status"] == SUMMARY_NOT_COMPARABLE:
            row.update(n_positive=None, n_negative=None, n_zero=None)
        if row["summary_status"] == SUMMARY_OK:
            row.update(median=float(np.median(values)), min=float(values.min()), max=float(values.max()), range=float(np.ptp(values)))
            if metric.adverse != "none":
                i = int(values.argmin() if metric.adverse == "low" else values.argmax())
                worst = valid.iloc[i]
                row["worst_value"] = float(values[i])
                row["worst_member"] = "|".join(str(worst[a]) for a in MEMBER_AXES if worst[a] != NOT_APPLICABLE)
        out.append(row)
    return out


def _states(iso: str, sources: dict[str, list[_Source]]) -> pd.DataFrame:
    """H1 and H2 decisions, the component status of M1, the technology status of M2 and the hydro row of H5, copied as written."""
    rows: list[dict] = []

    def add(source: _Source, technology, scenario, item, value, reason=None):
        rows.append(
            {
                "country_code": iso,
                "source_table": source.path.name,
                "technology": str(technology),
                "scenario": str(scenario),
                "item": item,
                "value": str(value),
                "reason": None if reason is None or pd.isna(reason) else str(reason),
            }
        )

    m1 = sources["fleet_risk_components"][0]
    _require(m1.frame, ["technology", "status", "reason", "h1_decision", "h2_decision"], m1.path.name)
    for r in m1.frame.to_dict("records"):
        add(m1, r["technology"], NOT_APPLICABLE, "component_status", r["status"], r["reason"])
        add(m1, r["technology"], NOT_APPLICABLE, "h1_decision", r["h1_decision"])
        add(m1, r["technology"], NOT_APPLICABLE, "h2_decision", r["h2_decision"])
    m2 = sources["supply_gap_country"][0]
    _require(m2.frame, ["technology", "scenario", "status", "reason"], m2.path.name)
    for r in m2.frame.to_dict("records"):
        add(m2, r["technology"], r["scenario"], "technology_status", r["status"], r["reason"])
    h5 = sources["m3_h5"][0]
    for r in h5.frame[h5.frame["member"].eq("ensemble")].to_dict("records"):
        add(h5, r["technology"], r["fleet_scenario"], r["component"], r["value"], r["status"])
    return pd.DataFrame(rows, columns=list(StateRow.model_fields))


def build_climate_evaluation(iso: str, *, cfg: ClimateEvaluationConfig, root: Path | None = None) -> ClimateEvaluationSummary:
    """Write the F7 tables of one country from the tables of F5, M1, M2 and M3 under `root`.

    Implements: M-F7-01.
    """
    sources, m3_provenance = _load_sources(iso, cfg, root)
    members, summaries = [], []
    for metric in cfg.metrics:
        rows = _metric_rows(iso, metric, sources[metric.table], cfg)
        _check_matrix(rows, metric, cfg)
        members.append(rows)
        summaries += _summarise(iso, metric, rows, cfg)
    members_df = pd.concat(members, ignore_index=True)
    members_df = members_df.sort_values(["metric_id", *AXES, *MEMBER_AXES], kind="mergesort").reset_index(drop=True)
    members_df = members_df[list(MemberValueRow.model_fields)]
    ensemble_df = pd.DataFrame(summaries, columns=list(EnsembleRow.model_fields))
    ensemble_df = ensemble_df.astype({c: "Int64" for c in ("n_positive", "n_negative", "n_zero")})
    catalog_df = pd.DataFrame(
        [
            {
                "metric_id": m.id,
                "source_phase": m.source,
                "source_table": m.table,
                "source_field": m.value,
                "unit": m.unit,
                "denominator": m.denominator,
                "adverse_direction": m.adverse,
                "justification": m.why,
                "valid_states": ";".join(m.valid),
                "coverage_target": m.target,
            }
            for m in cfg.metrics
        ]
    )
    tables = {
        TABLE_MEMBERS: (members_df, MemberValueRow),
        TABLE_ENSEMBLE: (ensemble_df, EnsembleRow),
        TABLE_CATALOG: (catalog_df, CatalogRow),
        TABLE_STATES: (_states(iso, sources), StateRow),
    }
    out_dir = data_dir(iso, root)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stem, (df, model) in tables.items():
        write_table(df, out_dir / f"{stem}_{iso}.parquet", schema_version=SCHEMA_VERSION, row_model=model)
    record = {
        "schema_version": SCHEMA_VERSION,
        "phase": PHASE,
        "official_eligible": False,  # only the copy the finalizer of a round writes is official (M-F7-13)
        "status": "provisional",
        "country": iso,
        "member_matrix": {"gcms": cfg.gcms, "ssps": cfg.ssps, "ghms": cfg.ghms},
        "ensemble": "ensemble of opportunity: counts, median and extremes; no probability and no interval",
        "sources": {s.path.name: _file_sha256(s.path) for found in sources.values() for s in found},
        "verified_against_producer_record": sorted(t for t in sources if t.startswith("m3_")),
        "m3_inputs": m3_provenance.get("inputs", {}),  # the cost of F6 enters here (M-F7-01)
        "row_counts": {stem: len(df) for stem, (df, _) in tables.items()},
    }
    (out_dir / f"{PROVENANCE_STEM}_{iso}.json").write_text(json.dumps(record, indent=1, default=str), encoding="utf-8")
    return ClimateEvaluationSummary(
        country_code=iso,
        n_metrics=len(cfg.metrics),
        n_member_rows=len(members_df),
        n_summaries=len(ensemble_df),
        n_not_comparable=int(ensemble_df["summary_status"].eq(SUMMARY_NOT_COMPARABLE).sum()),
        climate_evaluation=out_dir / f"{TABLE_MEMBERS}_{iso}.parquet",
    )
