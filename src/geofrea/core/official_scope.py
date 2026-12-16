"""The official round: its scope, its finalizer and its declaration (METHODOLOGY M-F7-13; `config/official_scope.yaml`).

A partial execution is allowed (development, debugging, recovery of a phase) and is never an official round. Every run of a real country first writes
`official_round.json` with `complete: false`, so an earlier declaration never outlives a later or an interrupted invocation. Only `finalize_round`, at
the end of an invocation, writes `complete: true`, and only when:

- the invocation was official, on the registered scale, forcing chain and technologies, and ended with no error and no refusal;
- every phase of the scope succeeded, executed or resumed, in every country of the scope;
- the live pre-registered subset of each country is the one of the tag;
- each manifest entry of those phases records its fingerprints and each of its artifacts has the recorded SHA-256 today;
- the F7 table of each country holds the whole member and scenario matrix, and the hydro component is as the scope declares for the country: evaluated
  (three hydrological models) or explicitly not_evaluable with its reason, proven by the fleet records and not inferred from an absence.

The F7 tables of a run are working products (`official_eligible: false`). The official ones are the copy that the finalizer writes under
`official/<invocation_id>/`, with its own declaration: a later run, partial or not, never writes there again. A publication of official results
(F8) reads only such a directory whose declaration is complete.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from geofrea.core import paths as core_paths
from geofrea.core.atomic_io import write_text_atomic

SCOPE_FILE = Path(__file__).resolve().parents[3] / "config" / "official_scope.yaml"
ROUND_FILE = "official_round.json"
OFFICIAL_DIR = "official"
F7_PHASE = "climate_evaluation"
MEMORY_KEYS = ("invocation_id", "max_batch_gb", "memory_caps", "memory_budget_sha256")


def load_scope(path: Path = SCOPE_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def new_invocation_id() -> str:
    return f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def round_problems(
    scope: Mapping[str, Any],
    statuses: Mapping[str, Mapping[str, str]],
    *,
    official: bool,
    scale: str,
    f4_chain: str,
    technologies: tuple[str, ...],
    preregistration_error: Callable[[str], str | None],
    run_failed: bool = False,
) -> list[str]:
    """Why the invocation is not a complete official round, before the products are looked at; an empty list when nothing is against it.

    Args:
        scope: The content of `official_scope.yaml`.
        statuses: Country -> phase -> status of the phase in this invocation (executed or resumed); a refused country is absent.
        official: Whether the invocation was official (`--official` or `--real-run`).
        scale: The cell scale of the run.
        f4_chain: The forcing chain requested: `v1`, `v2` or `auto` (v2 on a real country).
        technologies: The technologies of the run.
        preregistration_error: Country -> why its live subset is not the registered one, or None.
        run_failed: Whether any part of the invocation ended with an error.
    """
    problems: list[str] = []
    if not official:
        problems.append("the invocation is not official (--official or --real-run)")
    if scale != scope["scale"]:
        problems.append(f"scale {scale} is not the official {scope['scale']}")
    if f4_chain not in ("auto", scope["f4_chain"]):
        problems.append(f"forcing chain {f4_chain} is not the official {scope['f4_chain']}")
    if sorted(technologies) != sorted(scope["technologies"]):
        problems.append(f"technologies {sorted(technologies)} are not the official {sorted(scope['technologies'])}")
    if run_failed:
        problems.append("the invocation ended with an error or a refusal")
    for iso in scope["countries"]:
        phases = statuses.get(iso)
        if phases is None:
            problems.append(f"{iso}: not run in this invocation")
            continue
        missing = [p for p in scope["phases"] if phases.get(p) != "success"]
        if missing:
            problems.append(f"{iso}: phases without success: {', '.join(missing)}")
            continue
        error = preregistration_error(iso)
        if error:
            problems.append(f"{iso}: {error}")
    return problems


def manifest_problems(scope: Mapping[str, Any], manifests: Mapping[str, Any]) -> list[str]:
    """Phases of the scope whose manifest entry lacks a fingerprint, or whose artifacts are not the recorded files."""
    problems: list[str] = []
    for iso in scope["countries"]:
        manifest = manifests.get(iso)
        if manifest is None:
            problems.append(f"{iso}: no manifest")
            continue
        for phase in scope["phases"]:
            entry = manifest.phases.get(phase)
            if entry is None or entry.status != "success":
                problems.append(f"{iso}: {phase} has no successful manifest entry")
            elif entry.config_fingerprint is None or entry.code_fingerprint is None:
                problems.append(f"{iso}: {phase} records no configuration or code fingerprint")
        for key, artifact in sorted(manifest.artifacts.items()):
            if artifact.phase not in scope["phases"]:
                continue
            path = artifact.path.resolve()
            if not path.is_file() or _sha256(path) != artifact.sha256:
                problems.append(f"{iso}: artifact {key} of {artifact.phase} is absent or is not the recorded file")
    return problems


def _f7_dir(iso: str, outputs: Path) -> Path:
    return core_paths.output_dir(iso, F7_PHASE, "data", outputs=outputs)


HYDRO_EVALUATED, HYDRO_NOT_EVALUABLE = "evaluable", "not_evaluable"
NOT_APPLICABLE = "not_applicable"


def _read(path: Path, columns: list[str] | None = None) -> pd.DataFrame | None:
    return pd.read_parquet(path, columns=columns) if path.is_file() else None


def hydro_applicability_problems(scope: Mapping[str, Any], outputs: Path, iso: str) -> list[str]:
    """The hydro component of a country must be as the scope declares it, in the three records that carry its state; nothing is inferred from an absence."""
    rules = scope.get("hydro_applicability", {})
    rule = rules.get(iso)
    if rule is None or rule.get("fleet_hydro") not in (HYDRO_EVALUATED, HYDRO_NOT_EVALUABLE):
        return [f"{iso}: the scope declares no valid hydro applicability"]
    expected, reason = rule["fleet_hydro"], rule.get("reason")
    if expected == HYDRO_NOT_EVALUABLE and not reason:
        return [f"{iso}: hydro not_evaluable without a registered reason"]
    problems: list[str] = []
    risk = core_paths.output_dir(iso, "fleet_risk", "data", outputs=outputs)
    states = _read(_f7_dir(iso, outputs) / f"f7_hypothesis_states_{iso}.parquet")
    components = _read(risk / f"fleet_risk_components_{iso}.parquet")
    coverage = _read(risk / f"fleet_risk_coverage_{iso}.parquet")
    for name, table in (("f7_hypothesis_states", states), ("fleet_risk_components", components), ("fleet_risk_coverage", coverage)):
        if table is None:
            problems.append(f"{iso}: no {name} table to prove the hydro state")
    if problems:
        return problems
    hydro = states[(states["technology"] == "hydro") & (states["item"] == "component_status")]
    got = sorted(set(hydro["value"]))
    if got != [expected]:
        problems.append(f"{iso}: F7 records hydro component_status {got or 'nothing'}, the scope declares {expected}")
    comp = components[components["technology"] == "hydro"]
    if len(comp) != 1 or comp["status"].iloc[0] != expected:
        problems.append(f"{iso}: fleet_risk_components hydro is not {expected}")
    if expected == HYDRO_NOT_EVALUABLE:
        if not hydro.empty and set(hydro["reason"].dropna()) != {reason}:
            problems.append(f"{iso}: F7 hydro reason is not {reason}")
        if len(comp) == 1 and comp["reason"].iloc[0] != reason:
            problems.append(f"{iso}: fleet_risk_components hydro reason is not {reason}")
        cov = coverage[coverage["technology"] == "hydro"]
        total, eligible = cov["n_total"].max() if len(cov) else 0, cov.loc[cov["coverage_class"] == "eligible", "n"].sum()
        if not total or eligible != 0:
            problems.append(f"{iso}: fleet_risk_coverage does not show a hydro fleet with no eligible plant (total {total}, eligible {eligible})")
        else:
            held = cov.loc[cov["coverage_class"] == reason, "n"].sum()
            if held != total:
                problems.append(f"{iso}: {total - held} hydro plants are not in the coverage class {reason}")
    return problems


def matrix_problems(scope: Mapping[str, Any], outputs: Path) -> list[str]:
    """Members and scenarios of the registered matrix that the F7 table of a country does not hold, by the hydro applicability of the country.

    Solar and wind: gcm, ssp, land scenario and fleet scenario in every country. Hydrological models: required where the hydro fleet is evaluated; where
    it is not, F7 must hold none (`not_applicable` only) and the not_evaluable state must be proven by `hydro_applicability_problems`.
    """
    matrix = scope["matrix"]
    wanted = {
        "gcm": [*matrix["gcms"], matrix["reference_member"]],
        "ssp": matrix["ssps"],
        "land_scenario": matrix["land_scenarios"],
        "fleet_scenario": matrix["fleet_scenarios"],
    }
    problems: list[str] = []
    for iso in scope["countries"]:
        path = _f7_dir(iso, outputs) / f"f7_members_{iso}.parquet"
        if not path.is_file():
            problems.append(f"{iso}: no F7 member table")
            continue
        table = pd.read_parquet(path, columns=[*wanted, "ghm"])
        for column, values in wanted.items():
            absent = sorted(set(values) - set(table[column]))
            if absent:
                problems.append(f"{iso}: F7 holds no {column} {', '.join(absent)}")
        problems.extend(hydro_applicability_problems(scope, outputs, iso))
        rule = scope.get("hydro_applicability", {}).get(iso, {}).get("fleet_hydro")
        present = set(table["ghm"]) - {NOT_APPLICABLE}
        if rule == HYDRO_EVALUATED:
            absent = sorted(set(matrix["ghms"]) - present)
            if absent:
                problems.append(f"{iso}: F7 holds no ghm {', '.join(absent)}")
        elif rule == HYDRO_NOT_EVALUABLE and present:
            problems.append(f"{iso}: hydro is not_evaluable but F7 holds hydrological members {', '.join(sorted(present))}")
    return problems


def execution_record(scope: Mapping[str, Any], manifests: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Country -> phase -> when and with what memory it was executed. A resumed phase keeps the record of its own execution."""
    out: dict[str, dict[str, Any]] = {}
    for iso, manifest in manifests.items():
        out[iso] = {}
        for phase in scope["phases"]:
            entry = manifest.phases.get(phase)
            if entry is None:
                continue
            out[iso][phase] = {
                "run_ids": sorted({a.run_id for a in manifest.artifacts.values() if a.phase == phase}),
                "started_at": entry.started_at,
                "finished_at": entry.finished_at,
                "peak_rss_mb": entry.peak_rss_mb,
                "memory_cap_mb": entry.memory_cap_mb,
                "peak_over_cap": entry.peak_over_cap,
                **{key: entry.environment.get(key) for key in MEMORY_KEYS},
            }
    return out


def memory_record(max_batch_gb: float, memory_caps: bool, budget_file: Path) -> dict[str, Any]:
    """The memory values in force in a run, for its provenance (they are not part of the digest)."""
    text = budget_file.read_text(encoding="utf-8").replace("\r\n", "\n")
    budget = json.loads(text)
    return {
        "max_batch_gb": max_batch_gb,
        "memory_caps": memory_caps,
        "memory_budget_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "cap_mb": budget.get("cap_mb"),
        "phase_caps_mb": {k: v.get("cap_mb") for k, v in budget.get("phase_caps", {}).get("phases", {}).items()},
    }


def stamp_f7(outputs: Path, statuses: Mapping[str, Mapping[str, str]], provenance: Mapping[str, Any]) -> None:
    """Mark the F7 products of this invocation as provisional and record which invocation, countries and phases stand behind them."""
    for iso, phases in statuses.items():
        if phases.get(F7_PHASE) != "success":
            continue
        path = _f7_dir(iso, outputs) / f"f7_provenance_{iso}.json"
        if not path.is_file():
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(
            official_eligible=False,
            status="provisional",
            round={
                "invocation_id": provenance.get("invocation_id"),
                "countries": sorted(statuses),
                "phases_succeeded": sorted(p for p, s in phases.items() if s == "success"),
                "state": "see official_round.json",
            },
        )
        write_text_atomic(path, json.dumps(record, indent=1) + "\n")


def _publish(scope: Mapping[str, Any], outputs: Path, invocation_id: str) -> dict[str, str]:
    """Copy the F7 products of every country to the directory of this round, marked official; return relative path -> SHA-256."""
    root = outputs / OFFICIAL_DIR / invocation_id
    root.mkdir(parents=True, exist_ok=False)
    files: dict[str, str] = {}
    for iso in scope["countries"]:
        target = root / iso / F7_PHASE
        target.mkdir(parents=True)
        for source in sorted(_f7_dir(iso, outputs).glob("f7_*")):
            copy = target / source.name
            if source.suffix == ".json":
                record = json.loads(source.read_text(encoding="utf-8"))
                record.update(official_eligible=True, status="official")
                write_text_atomic(copy, json.dumps(record, indent=1) + "\n")
            else:
                shutil.copy2(source, copy)
            files[copy.relative_to(outputs).as_posix()] = _sha256(copy)
    return files


def write_round(outputs: Path, problems: list[str], provenance: Mapping[str, Any], path: Path | None = None) -> Path:
    """Write the declaration of the round (under `outputs`, or at `path`) and return its path."""
    path = path or Path(outputs) / ROUND_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, json.dumps({"complete": not problems, "problems": problems, **provenance}, indent=2, sort_keys=True) + "\n")
    return path


def finalize_round(
    scope: Mapping[str, Any],
    outputs: Path,
    statuses: Mapping[str, Mapping[str, str]],
    manifests: Mapping[str, Any],
    provenance: Mapping[str, Any],
    **checks: Any,
) -> tuple[list[str], Path]:
    """The only place that declares a round complete. `checks` are the keyword arguments of `round_problems`.

    Returns:
        The problems (empty when the round is complete) and the path of the declaration under `outputs`.
    """
    outputs = Path(outputs)
    stamp_f7(outputs, statuses, provenance)
    problems = round_problems(scope, statuses, **checks)
    if not problems:  # the products are read and hashed only when nothing else is against the round
        problems = manifest_problems(scope, manifests) or matrix_problems(scope, outputs)
    record = {**provenance, "execution": execution_record(scope, manifests)}
    if not problems:
        record["official_products"] = _publish(scope, outputs, provenance["invocation_id"])
        write_round(outputs, problems, record, outputs / OFFICIAL_DIR / provenance["invocation_id"] / ROUND_FILE)
    return problems, write_round(outputs, problems, record)
