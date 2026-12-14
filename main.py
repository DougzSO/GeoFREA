"""main.py — GeoFREA entry point.

Loads config/parameters.json + config/settings.yaml, resolves which
countries to run (RunConfig.countries empty = every country present in
parameters.json), and runs the orchestrator's registered phases for
each. The orchestrator itself (src/geofrea/core/orchestrator.py) is
generic and does not need redesigning as phases are added.

data_acquisition -> data_quality_audit wiring (2026-08-25, see
DECISIONS.md same date - data_acquisition activation): the audit
PhaseSpec's `run` is now a per-context closure (_audit_run below), not
a functools.partial with a hardcoded AuditInputs() — it reads
context.prior_results["data_acquisition"].output at call time (a
partial can't do this: it binds `inputs` before any phase has run) and
converts it via geofrea.data_acquisition.adapter's
acquisition_result_to_audit_inputs(). When data_acquisition did not run
this pipeline (disabled in settings.yaml, standalone audit run),
_build_audit_inputs() falls back to AuditInputs() empty, unchanged from
the prior skeleton-stage behavior.

UnwiredPhasesError, which used to block enabling data_acquisition and
data_quality_audit together, was REMOVED this same stage (not relaxed
to a warning, not kept) — see DECISIONS.md 2026-08-25 for the full
rationale. Summary: its only justification was that audit would
silently run against a hardcoded-empty AuditInputs regardless of what
data_acquisition produced; now that the two are genuinely wired, that
is no longer true — layers without a real fetch yet correctly surface
as `None`/missing in the audit report (inspect_raster()/
inspect_vector_layer() already handle that gracefully), which is the
audit doing its job, not a misleading run.

grid_alignment wiring (2026-09-08, see DECISIONS.md same date - grid_
alignment orchestrator wiring): registered as the THIRD PhaseSpec, but
its `run` closure reads ONLY context.prior_results["data_acquisition"]
— never data_quality_audit's. This was a deliberate design decision
closed in an earlier stage of this same session (Passo 1 of the
grid_alignment port): grid_alignment must keep working with
data_quality_audit disabled in settings.yaml, paying at most a cold
clip-cache cost, never failing outright. List position (third, after
data_quality_audit) is about readable pipeline ordering only — it does
NOT imply a data dependency the same way data_acquisition ->
data_quality_audit's position does. Same per-context-closure pattern as
_audit_run below, not a functools.partial with eagerly-bound inputs —
that eager-binding shape is exactly what UnwiredPhasesError was
protecting against in 2026-08-25 (see that DECISIONS.md entry): a
partial can only bind inputs that already exist when
_build_phase_specs() runs, before ANY phase has executed, which is
correct for data_acquisition (no phase-specific inputs at all) but
would be wrong here — grid_alignment's inputs (AcquisitionResult) only
exist once the orchestrator has actually run that phase for this
country.

Usage:
    python main.py PRT              # one country, every phase in settings.yaml's target_phases
    python main.py PRT BRA IND      # several, one after the other
    python main.py BRA --phases grid_alignment --rerun grid_alignment
    python main.py                  # run.countries from settings.yaml, else every thesis country
    python main.py BRA --phases lcoe_modeling --real-run   # F6 onwards on a real country needs --real-run
    python main.py BRA --phases lcoe_modeling --plan       # what the invocation would do; runs nothing, writes no manifest
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

from geofrea.adaptive_expansion.pipeline import AdaptiveExpansionSummary
from geofrea.climate_evaluation.pipeline import ClimateEvaluationSummary
from geofrea.climate_forcing.external_inputs import ExternalInputsReport, check_external_inputs
from geofrea.climate_forcing.maps import MapsSummary, build_maps
from geofrea.climate_forcing.members import load_ensemble
from geofrea.climate_forcing.pipeline import (
    ForcingSummary,
    HazardSummary,
    build_forcing,
    build_hazard_context,
)
from geofrea.climate_forcing_v2.pipeline import ForcingSummaryV2, HazardSummaryV2
from geofrea.config_models.audit import AuditConfig, AuditInputs
from geofrea.config_models.land_availability import (
    elevation_sensitivity_m,
    load_land_availability,
)
from geofrea.core.artifact_json import dump_artifact
from geofrea.core.atomic_io import write_text_atomic
from geofrea.core.code_fingerprint import cached_code_fingerprint
from geofrea.core.config_fingerprint import DiskConfigSource, config_fingerprint
from geofrea.core.config_loader import (
    load_audit_config,
    load_countries,
    load_experiments,
    load_parameters,
    load_settings,
    load_technologies,
)
from geofrea.core.country_guard import (
    AntimeridianCountryError,
    CountryConfigError,
    refuse_antimeridian_countries,
    validate_countries_config,
    validate_country_names,
)
from geofrea.core.deferred_check import PublicationRefused, publish_with_gate
from geofrea.core.deferred_check import for_country as deferred_check_for
from geofrea.core.deferred_check import load_store as reference_store_for
from geofrea.core.geo_utils import load_mainland_boundary
from geofrea.core.input_integrity import (
    InputGateError,
    gated_phases,
    shared_verifier,
)
from geofrea.core.memory_guard import EXIT_NOT_STARTED, cold_start_shortfall
from geofrea.core.official_scope import (
    MEMORY_KEYS,
    finalize_round,
    load_scope,
    memory_record,
    new_invocation_id,
    write_round,
)
from geofrea.core.orchestrator import (
    Orchestrator,
    PhaseContext,
    PhaseSpec,
    RunManifest,
    compute_dirty,
    compute_git_commit,
    compute_run_id,
    phase_graph,
)
from geofrea.core.paths import (
    data_root,
    interim,
    log_path,
    manifest_path,
    output_dir,
    output_path,
    outputs_dir,
    summary_path,
)
from geofrea.core.phase_registry import phase_label, validate_against
from geofrea.core.power import keep_awake
from geofrea.core.preregistration import PreregistrationError
from geofrea.core.preregistration import verify as verify_preregistration
from geofrea.core.production import (
    ConfigConsistencyError,
    ProductionRunError,
    audit_parameters,
    enforce_production,
    validate_registry,
    validate_run_technologies,
)
from geofrea.core.pv_zones import ZoneSource
from geofrea.core.run_logging import configure_logging, render_run_table
from geofrea.core.scale import DEFAULT_SCALE, SCALES, active_scale, scaled_name, use_scale
from geofrea.core.schemas import ResolutionsConfig, SettingsFile
from geofrea.data_acquisition.adapter import acquisition_result_to_audit_inputs
from geofrea.data_acquisition.fetchers.wind import GWA_HEIGHTS_M, GWA_PRODUCTS
from geofrea.data_acquisition.phase import DataAcquisitionLayerFailedError, run_acquisition_phase
from geofrea.data_acquisition.schemas import AcquisitionResult, resolved_path
from geofrea.data_quality_audit.audit import run_audit_phase
from geofrea.data_quality_audit.schemas import AuditResult
from geofrea.external_validation.pipeline import (
    TABLES as VALIDATION_TABLES,
)
from geofrea.external_validation.pipeline import (
    ValidationSummary,
    build_external_validation,
)
from geofrea.external_validation.table_schemas import VALIDATION_TABLE_SCHEMA_VERSION
from geofrea.fleet_risk.pipeline import FleetRiskSummary
from geofrea.grid_alignment.adapter import (
    GridAlignmentRequiresBordersError,
    acquisition_result_to_grid_alignment_inputs,
)
from geofrea.grid_alignment.alignment import run_grid_alignment_phase
from geofrea.grid_alignment.reference_grid import write_reference_grid_artifact
from geofrea.grid_alignment.schemas import GridAlignmentInputs, GridAlignmentResult
from geofrea.hydrology_forcing.pipeline import HydrologySummary
from geofrea.land_eligibility.admin1 import read_units
from geofrea.land_eligibility.cells import eligible_fraction_file
from geofrea.land_eligibility.pipeline import (
    EligibilitySummary,
    MissingRequiredLayerError,
    artifacts_dir,
    build_eligibility,
)
from geofrea.land_eligibility.scenarios import LAND_SCENARIOS
from geofrea.land_eligibility.table_schemas import LAND_ELIGIBILITY_TABLE_SCHEMA_VERSION
from geofrea.lcoe_modeling.maps import LcoeMapsSummary, build_lcoe_maps
from geofrea.lcoe_modeling.maps import slug as ssp_slug
from geofrea.lcoe_modeling.pipeline import LcoeSummary, build_lcoe
from geofrea.lcoe_modeling.table_schemas import LCOE_TABLE_SCHEMA_VERSION
from geofrea.overview.figures import OverviewSummary, build_overview
from geofrea.results_synthesis.runner import ThesisSummary, build_thesis
from geofrea.siting_layers.physical_layers import (
    LAYER_SPECS,
    SitingLayersResult,
    build_physical_layers,
)
from geofrea.supply_gap.pipeline import SupplyGapSummary
from geofrea.technical_potential.cf_models import MissingParameterError
from geofrea.technical_potential.maps import PotentialMapsSummary, build_potential_maps
from geofrea.technical_potential.pipeline import (
    PotentialSummary,
    build_potential,
    resolve_technology,
)
from geofrea.technical_potential.question_figures import build_comparison
from geofrea.technical_potential.table_schemas import (
    CLASS_FLAG_TABLE_SCHEMA_VERSION,
    ENSEMBLE_TABLE_SCHEMA_VERSION,
    POTENTIAL_TABLE_SCHEMA_VERSION,
)
from geofrea.viz.figure_table import artifact_keys

logger = logging.getLogger("geofrea.main")

REPO_ROOT = Path(__file__).resolve().parent

# Loaded before any geofrea.core.paths helper can run (those raise
# MissingPathEnvironmentError if their variable isn't set yet).
# override=False: a variable already set in the process environment
# wins over .env, so an operator can still override per-invocation.
load_dotenv(REPO_ROOT / ".env", override=False)

COUNTRIES_YAML = REPO_ROOT / "config" / "countries.yaml"
COUNTRY_NAMES_YAML = REPO_ROOT / "config" / "country_names.yaml"
DEFERRED_CHECKS_YAML = (
    REPO_ROOT / "config" / "deferred_checks.yaml"
)  # D-core-050: content check against a reference manifest, per country
MEMORY_BUDGET_JSON = REPO_ROOT / "config" / "memory_budget.json"
EXECUTION_SETTINGS: dict[str, str] = {}  # set by `_main`, read when the orchestrator of a country is built
PARAMETERS_JSON = REPO_ROOT / "config" / "parameters.json"
SETTINGS_YAML = REPO_ROOT / "config" / "settings.yaml"
AUDIT_YAML = REPO_ROOT / "config" / "audit.yaml"
EXPERIMENTS_YAML = REPO_ROOT / "config" / "experiments.yaml"
FLEET_RISK_YAML = REPO_ROOT / "config" / "fleet_risk.yaml"
SUPPLY_GAP_YAML = REPO_ROOT / "config" / "supply_gap.yaml"
ADAPTIVE_EXPANSION_YAML = REPO_ROOT / "config" / "adaptive_expansion.yaml"
CLIMATE_EVALUATION_YAML = REPO_ROOT / "config" / "climate_evaluation.yaml"
CLIMATE_ACQUISITION_YAML = REPO_ROOT / "config" / "climate_acquisition.yaml"
TECHNOLOGIES_YAML = REPO_ROOT / "config" / "technologies.yaml"
PUBLISHED_POTENTIAL_YAML = REPO_ROOT / "config" / "published_potential.yaml"
POWER_CURVES_DIR = REPO_ROOT / "config" / "turbines"  # reference turbine curves (M-F5-03)
METHODOLOGY_MD = REPO_ROOT / "docs" / "METHODOLOGY.md"

_METHODOLOGY_VERSION_RE = re.compile(r"^\|\s*Version\s*\|\s*([0-9.]+)\s*\|\s*$", re.MULTILINE)


def _read_methodology_version(path: Path) -> str:
    """Parse the `| Version | x.y.z |` row from METHODOLOGY.md's header table."""
    match = _METHODOLOGY_VERSION_RE.search(path.read_text(encoding="utf-8"))
    if match is None:
        raise RuntimeError(f"Could not find a Version row in {path}.")
    return match.group(1)


# the phase of a summary whose artifact key is not the name of its phase
_SUMMARY_PHASES = {
    "layer_registry": "data_acquisition",
    "audit_report": "data_quality_audit",
    "aligned_rasters": "grid_alignment",
}


def _register_json_artifact(
    context: PhaseContext, key: str, output: BaseModel, schema_version: str = "1.0"
) -> None:
    """Dump `output` as JSON and register it as the artifact identified by `key`.

    Each migrated phase's real outputs already exist on disk as
    individual rasters/vectors, written by that phase's own code
    (unchanged here). This JSON dump is a single, hashable, resumable
    artifact file representing the whole phase output for the artifact
    registry (METHODOLOGY A-02) — it does not replace or duplicate the
    underlying raster/vector writers.
    """
    path = summary_path(
        context.country_code, _SUMMARY_PHASES.get(key, key), outputs=context.outputs_dir
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(
        path, dump_artifact(output)
    )  # deterministic: the volatile fields stay in the manifest entry; whole or absent (COMMAND 98)
    context.register_artifact(key, path, schema_version)


def siting_artifact_keys() -> frozenset[str]:
    """Keys of the F2b files, one per physical-unit layer (`siting/<layer>`), registered with their canonical content hash (manifest 2.7)."""
    return frozenset(f"siting/{spec.name}" for spec in LAYER_SPECS)


def eligibility_artifact_files(
    technologies: Iterable[str], *, default_scale: bool
) -> dict[str, str]:
    """Key -> file name under the F3 artifacts directory, for every file F3 writes (`eligibility/<stem>`), manifest 2.7.

    The 0.1 degree check tables exist only at the default scale (`land_eligibility/pipeline.py`).
    """

    def table(stem: str) -> str:
        return scaled_name("land_eligibility", f"{stem}.parquet")

    files = {"eligibility/admin1_units": table("admin1_units")}
    for tech in sorted(technologies):
        stems = [f"candidate_stability_{tech}"]
        for scenario in LAND_SCENARIOS:
            stems += [f"cells_{tech}__{scenario}", f"candidates_{tech}__{scenario}"]
        if default_scale:
            stems.append(f"cells_0p1deg_{tech}")
        files.update({f"eligibility/{stem}": table(stem) for stem in stems})
        files[f"eligibility/eligible_fraction_{tech}"] = eligible_fraction_file(tech, "central")
        for raster in ("eligible_area_km2", "dominant_exclusion"):
            files[f"eligibility/{raster}_{tech}"] = scaled_name(
                "land_eligibility", f"{raster}_{tech}.tif"
            )
        for scenario in LAND_SCENARIOS:
            if scenario != "central":
                files[f"eligibility/eligible_fraction_{tech}__{scenario}"] = eligible_fraction_file(
                    tech, scenario
                )
    return files


def eligibility_artifact_keys(
    technologies: Iterable[str], *, default_scale: bool
) -> frozenset[str]:
    """Keys of the F3 files, with the summary `land_eligibility`: what a consumer of F3 requires."""
    return (
        frozenset({"land_eligibility"})
        | eligibility_artifact_files(technologies, default_scale=default_scale).keys()
    )


def _summarize_acquisition(output: AcquisitionResult) -> str:
    """F1 completion summary: layer counts by resolution_status (COMMAND ADJ-7 action 3)."""
    counts = Counter(layer.resolution_status for layer in output.layers)
    return ", ".join(f"{status}={count}" for status, count in sorted(counts.items()))


def _summarize_audit(output: AuditResult) -> str:
    """F1b completion summary: audited/not_audited counts, alerts named (COMMAND ADJ-7 action 3)."""
    n_layers = len(output.rasters) + len(output.vectors)
    n_not_audited = len(output.not_audited)
    n_audited = n_layers - n_not_audited
    alerts_part = f"; alerts: {output.alerts}" if output.alerts else "; no alerts"
    return f"{n_audited} audited, {n_not_audited} not_audited{alerts_part}"


def _summarize_grid_alignment(output: GridAlignmentResult) -> str:
    """F2a completion summary: raster dimensions and grid origin (COMMAND ADJ-7 action 3)."""
    meta = output.grid_metadata
    origin_x, origin_y = meta.transform[2], meta.transform[5]
    return (
        f"{meta.width}x{meta.height} px, resolution {meta.resolution_deg} deg, "
        f"origin ({origin_x:.4f}, {origin_y:.4f}), crs {meta.crs}"
    )


def _config_source() -> DiskConfigSource:
    """The config files of this repository as the run reads them."""
    return DiskConfigSource(
        {
            "experiments": EXPERIMENTS_YAML,
            "parameters": PARAMETERS_JSON,
            "audit": AUDIT_YAML,
            "technologies": TECHNOLOGIES_YAML,
            "settings": SETTINGS_YAML,
            "countries": COUNTRIES_YAML,
            "published_potential": PUBLISHED_POTENTIAL_YAML,
            "fleet_risk": FLEET_RISK_YAML,
            "supply_gap": SUPPLY_GAP_YAML,
            "adaptive_expansion": ADAPTIVE_EXPANSION_YAML,
            "climate_evaluation": CLIMATE_EVALUATION_YAML,
            "climate_acquisition": CLIMATE_ACQUISITION_YAML,
        },
        POWER_CURVES_DIR,
    )


def _build_audit_inputs(context: PhaseContext) -> AuditInputs:
    """Build AuditInputs from data_acquisition's output, if it ran this pipeline.

    data_quality_audit can also run standalone (data_acquisition
    disabled in settings.yaml) — e.g. an ad hoc audit of manually
    placed local files. In that case there is nothing in
    context.prior_results to adapt, so this falls back to AuditInputs()
    empty, exactly as main.py behaved before data_acquisition had any
    real fetch logic.

    Args:
        context: The audit phase's PhaseContext, as passed by
            Orchestrator.run() — prior_results contains every
            successfully-completed earlier phase's PhaseResult
            (resumed-from-manifest or freshly run, no distinction here).

    Returns:
        Real AuditInputs adapted from data_acquisition's output, or
        AuditInputs() empty if data_acquisition did not run.
    """
    acquisition_result = context.prior_results.get("data_acquisition")
    if acquisition_result is None or acquisition_result.output is None:
        return AuditInputs()
    return acquisition_result_to_audit_inputs(acquisition_result.output)


_AUDIT_REPORT_SCHEMA_VERSION = "2.1"  # bumped 2026-09-22: AuditResult gained
# the required `not_audited` field (M-F1b-01, config/audit.yaml — see
# docs/phases/F1b_data_quality_audit.md D-F1b-002). Previous bump,
# 2026-09-21: VectorLayerSummary.status gained read_error/
# processing_error, replacing the single "error" value (see
# docs/phases/core.md). An old "2.0" (or "1.0") audit_report entry
# cannot be reconstructed into the current AuditResult schema, so a
# stale one must be rejected on resume (StaleManifestEntryError via
# produces_schema_versions below), not silently misvalidated.


def _audit_run(context: PhaseContext, audit_config: AuditConfig) -> AuditResult:
    result = run_audit_phase(
        context, inputs=_build_audit_inputs(context), audit_config=audit_config
    )
    _register_json_artifact(context, "audit_report", result, _AUDIT_REPORT_SCHEMA_VERSION)
    return result


def _zone_source() -> ZoneSource:
    """The PVCZ points and the lookup distance of `settings.yaml` (Group 3): the thermal zone of each cell, a column of the F3 tables."""
    geospatial = load_settings(SETTINGS_YAML).geospatial
    return ZoneSource(
        csv_path=data_root() / geospatial.pvcz_csv, max_distance_km=geospatial.pvcz_max_distance_km
    )


def _substation_source(pattern: str, iso: str) -> Path | None:
    """The substations file of the country if it was fetched, else None (the substations of the raw grid extract are used)."""
    path = data_root() / pattern.format(iso=iso)
    return path if path.is_file() else None


def _build_grid_alignment_inputs(
    context: PhaseContext, resolutions: ResolutionsConfig, distance_cap_km: float
) -> GridAlignmentInputs:
    """Build GridAlignmentInputs from data_acquisition's output.

    No RuntimeError guard here (removed 2026-09-21, see docs/phases/
    core.md D-core-001): grid_alignment's PhaseSpec declares
    requires={"layer_registry"}, produced only by data_acquisition, so
    the orchestrator's graph validation and dependency-skip logic
    (Orchestrator.run()) already guarantee data_acquisition succeeded
    before this closure is ever called — the DAG covers what the
    RuntimeError used to guard against.

    Args:
        context: The grid_alignment phase's PhaseContext, as passed by
            Orchestrator.run().
        resolutions: settings.yaml's `geospatial.resolutions` (see
            docs/DECISIONS.md 2026-09-09, grid_alignment Passo 4 item 3).

    Returns:
        Real GridAlignmentInputs adapted from data_acquisition's output.

    Raises:
        GridAlignmentRequiresBordersError: If data_acquisition ran but
            its AcquisitionResult has no usable `borders` layer (see
            grid_alignment/adapter.py).
    """
    acquisition_output = context.prior_results["data_acquisition"].output
    inputs = acquisition_result_to_grid_alignment_inputs(
        acquisition_output, resolutions, distance_cap_km
    )
    # Group 3: the substation threshold of the country (parameters.json), the tolerance and the road classes (settings.yaml)
    geospatial = load_settings(SETTINGS_YAML).geospatial
    connection = None if context.country_params is None else context.country_params.connection
    return inputs.model_copy(
        update={
            "poi_voltage_threshold_kv": None
            if connection is None
            else connection.poi_voltage_threshold_kv.value,
            "poi_sensitivity_threshold_kv": None
            if connection is None or connection.poi_sensitivity_threshold_kv is None
            else connection.poi_sensitivity_threshold_kv.value,
            "poi_line_tolerance_m": geospatial.poi_line_tolerance_m,
            "poi_substation_source": _substation_source(
                geospatial.poi_substations_geojson, context.country_code
            ),
            "road_classes": geospatial.road_classes,
            "warp_mem_limit_mb": geospatial.warp_mem_limit_mb,
        }
    )


_LAYER_REGISTRY_SCHEMA_VERSION = "1.1"  # bumped 2026-09-23: AcquiredLayer
# gained source_sha256/source_sha256_skipped_reason (docs/phases/core.md
# D-core-016, resolving OQ-024). Both are optional with a None default,
# so an existing "1.0" layer_registry.json still deserializes into the
# current AcquisitionResult without error — this bump does not reject
# old data on load, it only stops data_acquisition itself from being
# *resumed* against a "1.0"-recorded entry (StaleManifestEntryError,
# same mechanism as _AUDIT_REPORT_SCHEMA_VERSION above), forcing a real
# rerun next time so BRA/PRT/IND's existing manifests pick up real
# hashes instead of silently staying null forever.


def _data_acquisition_run(context: PhaseContext) -> AcquisitionResult:
    result = run_acquisition_phase(context)
    _register_json_artifact(context, "layer_registry", result, _LAYER_REGISTRY_SCHEMA_VERSION)
    failed_layer_names = [
        layer.layer_name for layer in result.layers if layer.resolution_status == "failed"
    ]
    if failed_layer_names:
        # Raised AFTER registering the artifact above: the orchestrator's
        # per-phase exception handling persists whatever's already
        # registered on the context before recording status="failed"
        # (see Orchestrator.run(), the except branch) — see
        # DataAcquisitionLayerFailedError's docstring for why this order
        # matters (A-02 registry vs. A-09 dependents-stop contract).
        raise DataAcquisitionLayerFailedError(context.country_code, failed_layer_names)
    return result


# GridAlignmentResult's raster fields registered individually (METHODOLOGY
# A-02, 2026-09-21 — see docs/phases/core.md D-core-003). All 11 fields,
# which real F1 data resolves for every country currently in scope (PRT,
# BRA; see docs/STATUS.md). The seismic hazard layer was removed
# entirely per METHODOLOGY S-08 (see docs/phases/core.md F6-2).
_ALIGNED_RASTER_LAYER_KEYS = (
    "elevation",
    "slope",
    "solar",
    "land_cover",
    "land_cover_counts",
    "slope_counts",
    "population",
    "settlements",
    "roads",
    "grid",
    "lakes",
    "rivers",
    "roads_distance_capped",
    "grid_distance_capped",
    "rivers_distance_capped",
    "poi",
    "poi_distance_capped",
)

# Layers a country has only when its parameters ask for them (COMMAND 86: IND 132 kV sensitivity): registered when present, not in `produces`
_OPTIONAL_ALIGNED_RASTER_LAYER_KEYS = ("poi_sensitivity", "poi_sensitivity_distance_capped")


# Per-height wind layers (M-F2a-04): "<product>_<height>m" for every GWA product and height; each aligned
# raster is its own artifact "aligned/wind_<product>_<height>m".
_WIND_LAYER_KEYS = tuple(f"{p}_{h}m" for p in GWA_PRODUCTS for h in GWA_HEIGHTS_M)


def _register_aligned_rasters(context: PhaseContext, result: GridAlignmentResult) -> None:
    """Register each of grid_alignment's raster outputs as its own artifact.

    A layer that resolved to None (no source data for this country) is
    not registered — see _ALIGNED_RASTER_LAYER_KEYS' docstring note for
    why this is safe for PRT/BRA today, and the known limitation this
    creates for a future country missing one of these layers (OQ-102 in
    docs/OPEN_QUESTIONS.md).
    """
    for layer_key in _ALIGNED_RASTER_LAYER_KEYS:
        path = getattr(result, layer_key)
        if path is not None:
            context.register_artifact(f"aligned/{layer_key}", path, "1.0")
    for layer_key in _OPTIONAL_ALIGNED_RASTER_LAYER_KEYS:
        path = getattr(result, layer_key)
        if path is not None:
            context.register_artifact(f"aligned/{layer_key}", path, "1.0")
    for wind_key, path in result.wind_layers.items():
        context.register_artifact(f"aligned/wind_{wind_key}", path, "1.0")
    # the grid definition, as its own artifact: F4 reads only the grid, so it requires this and not the aligned layers
    if (
        result.grid is not None
    ):  # absent only in a stub; the phase's `produces` makes a missing key fail loud
        grid_file = output_path(
            context.country_code,
            "grid_alignment",
            "data",
            "reference_grid.json",
            outputs=context.outputs_dir,
        )
        grid_file.parent.mkdir(parents=True, exist_ok=True)
        grid_definition = write_reference_grid_artifact(result.grid, grid_file)
        context.register_artifact("reference_grid", grid_definition, "1.0")


# The forcing chain requested on the command line (`--f4-version`): `auto` is ISIMIP3b (v2, the chain of the thesis, OQ-126) for a real country and
# CMIP6 (v1, legacy) for a synthetic fixture country, whose fixture has no ISIMIP3b atmosphere crops (L-269).
F4_VERSION_REQUEST = "auto"


def f4_chain(country_code: str | None) -> str:
    """`v1` or `v2`: the forcing chain the phases F4 of `country_code` run."""
    if F4_VERSION_REQUEST != "auto":
        return F4_VERSION_REQUEST
    synthetic = bool(
        country_code
        and load_countries(COUNTRIES_YAML).get(country_code, {}).get("synthetic_fixture_root")
    )
    return "v1" if synthetic else "v2"


def _build_phase_specs(
    resolutions: ResolutionsConfig,
    distance_cap_km: float,
    audit_config: AuditConfig,
    technologies: tuple[str, ...] = (),
    production: bool = False,
    figures: str = "all",
    max_batch_gb: float | None = None,
    country_code: str | None = None,
    wind_cf_integral: str = "exact",
    optional_aligned_keys: tuple[str, ...] = (),
) -> list[PhaseSpec]:
    """Registered phases, with their requires/produces artifact contracts.

    Execution order is no longer this list's order: the Orchestrator
    derives it from each PhaseSpec's requires/produces (METHODOLOGY
    A-01, docs/phases/core.md D-core-001). data_quality_audit and
    grid_alignment both require only "layer_registry" (data_acquisition's
    output) — neither requires the other's output, preserving the
    independence grid_alignment's own closure has always relied on (see
    _build_grid_alignment_inputs, which reads only
    context.prior_results["data_acquisition"]).

    grid_alignment registers one artifact per raster field
    ("aligned/<layer>", see _ALIGNED_RASTER_LAYER_KEYS) plus the
    "aligned_rasters" JSON summary of the whole GridAlignmentResult.
    data_acquisition and data_quality_audit still register only their
    own output-model summary ("layer_registry", "audit_report") — F1's
    AcquiredLayer entries have no per-layer content to hash beyond the
    resolved path itself (see OQ-024, docs/OPEN_QUESTIONS.md).

    Args:
        resolutions: settings.yaml's `geospatial.resolutions`, closed
            over by grid_alignment's run closure (2026-09-09, see
            docs/DECISIONS.md same date, grid_alignment Passo 4 item 3).
        audit_config: config/audit.yaml, closed over by
            data_quality_audit's run closure (M-F1b-01).
        technologies: settings.yaml's `run.technologies`, closed over by technical_potential
            (F5), whose `produces` names one artifact per technology and land scenario.
        production: whether this is a production run; F5 refuses a synthetic power curve in one.
        figures: settings.yaml's `figures` (A-08), closed over by potential_maps.
        max_batch_gb: settings.yaml's `memory.max_batch_gb` (A-10), closed over by lcoe_modeling; the phase raises
            if it is absent (no silent default).
        wind_cf_integral: settings.yaml's `technical_potential.wind_cf_integral` (D-F5-039), closed over by technical_potential and potential_maps.
        country_code: the country of the run; with it every spec carries the fingerprint of the configuration its phase reads
            (`core.config_fingerprint`), so that the manifest resumes a phase only while that configuration is unchanged.
            Without it the specs carry none (the graph alone is wanted).

    Returns:
        The registered PhaseSpecs.
    """
    # a technology with a design-class flag writes class_flag_<tech>__<scenario> (wind), so only it has the artifact in `produces`
    flagged_technologies = {
        tech: cfg.class_flag is not None
        for tech, cfg in load_technologies(TECHNOLOGIES_YAML).technologies.items()
    }

    # F2b and F3 register their files one by one (manifest 2.7); a consumer requires the files it reads, so that a changed layer or table
    # marks it stale by the canonical content hash, not only the summary of the phase
    siting_keys = frozenset({"siting_layers"}) | siting_artifact_keys()
    eligibility_keys = eligibility_artifact_keys(
        sorted(load_land_availability(EXPERIMENTS_YAML).technologies),
        default_scale=active_scale().is_default,
    )

    def data_quality_audit_run(context: PhaseContext) -> AuditResult:
        return _audit_run(context, audit_config)

    def grid_alignment_run(context: PhaseContext) -> GridAlignmentResult:
        result = run_grid_alignment_phase(
            context, inputs=_build_grid_alignment_inputs(context, resolutions, distance_cap_km)
        )
        _register_json_artifact(context, "aligned_rasters", result)
        _register_aligned_rasters(context, result)
        return result

    def siting_layers_run(context: PhaseContext) -> SitingLayersResult:
        """F2b (H-4): cost-driver and resource layers in physical units, from the aligned rasters."""
        grid_output = context.prior_results["grid_alignment"].output
        layers = build_physical_layers(
            grid_output, output_dir(context.country_code, "siting_layers", "data")
        )
        result = SitingLayersResult(country_code=context.country_code, layers=layers)
        for name, path in layers.items():
            context.register_artifact(f"siting/{name}", path, "1.0")
        _register_json_artifact(context, "siting_layers", result)
        return result

    def _project_area_km2(context: PhaseContext) -> dict[str, dict[str, float]]:
        """The area of the reference project per technology and land scenario, `P_ref / PD` (km2): the minimum cluster of the restrictive scenario (Group 6).

        `P_ref` is `connection.reference_project_mw` (Group 3) and PD the `power_density_mw_per_km2` of the scenario (Group 1, `scenario_values`), both of
        parameters.json and none of them copied. A technology whose density has no value, or a country with no connection block, is left out: F3 then
        refuses to run only if a scenario needs the area.
        """
        params = context.country_params
        if params is None or params.connection is None:
            return {}
        p_ref = params.connection.reference_project_mw.value
        areas: dict[str, dict[str, float]] = {}
        for tech in ("solar", "wind"):
            entry = getattr(params.technologies, tech).power_density_mw_per_km2
            if entry.value is None:
                continue
            areas[tech] = {
                s: float(p_ref)
                / float(
                    entry.value
                    if entry.scenario_values is None
                    else entry.scenario_values.for_scenario(s)
                )
                for s in LAND_SCENARIOS
            }
        return areas

    def land_eligibility_run(context: PhaseContext) -> EligibilitySummary:
        """F3: eligibility per technology, 0.05 degree cells, candidate tables (nominal land-availability parameters)."""
        acquisition = context.prior_results["data_acquisition"].output
        layers = {layer.layer_name: layer for layer in acquisition.layers}
        borders = resolved_path(layers.get("borders"))
        if borders is None:
            raise GridAlignmentRequiresBordersError(
                f"land_eligibility requires a resolved 'borders' layer for {context.country_code!r}"
            )
        result = build_eligibility(
            context.country_code,
            EXPERIMENTS_YAML,
            context.prior_results["grid_alignment"].output,
            context.prior_results["siting_layers"].output,
            load_mainland_boundary(borders),
            resolved_path(layers.get("protected")),
            resolved_path(layers.get("lakes")),
            resolved_path(layers.get("rivers")),
            resolved_path(layers.get("admin1")),
            zone_source=_zone_source(),
            project_area_km2=_project_area_km2(context),
        )
        out_dir = artifacts_dir(context.country_code)
        for key, name in eligibility_artifact_files(
            result.technologies, default_scale=active_scale().is_default
        ).items():
            path = out_dir / name
            if not path.is_file():
                raise MissingRequiredLayerError(f"land_eligibility did not write {path}")
            context.register_artifact(
                key,
                path,
                LAND_ELIGIBILITY_TABLE_SCHEMA_VERSION if name.endswith(".parquet") else "1.0",
            )
        _register_json_artifact(context, "land_eligibility", result)
        return result

    def external_inputs_run(context: PhaseContext) -> ExternalInputsReport:
        """Check the CMIP6, ISIMIP3b and ERA5 files acquired by scripts (registry, existence, hashes)."""
        report = check_external_inputs(context.country_code, EXPERIMENTS_YAML)
        _register_json_artifact(context, "external_inputs", report)
        return report

    use_v2 = f4_chain(country_code) == "v2"

    def climate_forcing_gate() -> int:
        from geofrea.climate_forcing_v2 import pipeline as v2

        manifest, root, cfg = v2.acquisition_manifest()
        return v2.verify_forcing_inputs(country_code, cfg, manifest, root)

    def hazard_context_gate() -> int:
        from geofrea.climate_forcing_v2 import pipeline as v2

        return v2.verify_hazard_context_inputs(country_code)

    def hydrology_forcing_gate() -> int:
        from geofrea.hydrology_forcing.pipeline import verify_hydrology_inputs

        return len(verify_hydrology_inputs(country_code))

    def climate_forcing_run(context: PhaseContext):
        """F4 (J-3): per-cell change factors for every member, the masked cell-members and members.yaml (ISIMIP3b chain, or CMIP6 with `--f4-version v1`)."""
        if use_v2:
            from geofrea.climate_forcing_v2 import pipeline as v2

            result = v2.forcing_summary(
                v2.build_forcing_v2(
                    context.country_code, EXPERIMENTS_YAML, root=context.outputs_dir
                )
            )
            context.register_artifact(
                "forcing_sensitivity_2071_2100", result.forcing_sensitivity, "1.0"
            )
            context.register_artifact(
                "members_sensitivity_2071_2100", result.members_sensitivity, "1.0"
            )
        else:
            result = build_forcing(context.country_code, EXPERIMENTS_YAML)
        context.register_artifact("forcing", result.forcing, "1.0")
        context.register_artifact("forcing_masked", result.forcing_masked, "1.0")
        context.register_artifact("members", result.members, "1.0")
        return result

    def hazard_context_run(context: PhaseContext):
        """F4 (J-4): hazard context indicators for the members that carry the hazard channel."""
        if use_v2:
            from geofrea.climate_forcing_v2 import pipeline as v2

            result = v2.hazard_summary(
                v2.build_hazard_context_v2(
                    context.country_code, EXPERIMENTS_YAML, root=context.outputs_dir
                )
            )
        else:
            result = build_hazard_context(context.country_code, EXPERIMENTS_YAML)
        context.register_artifact("hazard_context", result.hazard_context, "1.0")
        return result

    def hydrology_forcing_run(context: PhaseContext):
        """F4 (M-F4-03, OQ-119): `delta_dis` per cell for the GHM x GCM x SSP members of the 2015soc set (a sibling of climate_forcing, no solar or wind code)."""
        from geofrea.hydrology_forcing.pipeline import build_hydrology_forcing

        result = build_hydrology_forcing(context.country_code, root=context.outputs_dir)
        context.register_artifact("hydrology_forcing", result.hydrology_forcing, "1.0")
        return result

    def fleet_risk_run(context: PhaseContext):
        """M1 (M-M1-01 to M-M1-08): hydro, solar and wind components evaluated separately; refused on real data before `prereg-v2`."""
        from geofrea.fleet_risk.config import load_config
        from geofrea.fleet_risk.contracts import SCHEMA_VERSION as FLEET_RISK_SCHEMA_VERSION
        from geofrea.fleet_risk.inputs import atmosphere_inputs, run_country

        name = load_countries(COUNTRIES_YAML)[context.country_code].get("gem_country_name")
        if not name:
            raise ValueError(f"{context.country_code}: countries.yaml has no gem_country_name")
        cfg = load_config(FLEET_RISK_YAML)
        registry = load_technologies(TECHNOLOGIES_YAML)
        params = context.require_country_params("technologies")
        resolved = {}
        for tech in (
            "solar",
            "wind",
        ):  # a technology whose parameters are absent leaves its component not_evaluable, nothing is assumed
            try:
                resolved[tech] = resolve_technology(
                    context.country_code,
                    tech,
                    registry.technologies[tech],
                    getattr(params.technologies, tech),
                    POWER_CURVES_DIR,
                    production,
                    wind_cf_integral,
                )
            except MissingParameterError as exc:
                logger.warning("fleet_risk %s: %s", tech, exc)
                resolved[tech] = None
        atmosphere = atmosphere_inputs(
            context.country_code,
            climate_dir=output_dir(
                context.country_code, "climate_forcing", "data", outputs=context.outputs_dir
            ),
            siting_dir=output_dir(
                context.country_code, "siting_layers", "data", outputs=context.outputs_dir
            ),
            solar=resolved["solar"],
            wind=resolved["wind"],
        )
        result = run_country(
            context.country_code,
            cfg=cfg,
            country_name=name,
            root=context.outputs_dir,
            gadm_level0_sha256=load_countries(COUNTRIES_YAML)[context.country_code].get(
                "gadm_level0_sha256"
            ),
            atmosphere=atmosphere,
        )
        context.register_artifact("fleet_risk", result.fleet_risk, FLEET_RISK_SCHEMA_VERSION)
        return result

    def supply_gap_run(context: PhaseContext):
        """M2 (M-M2-01 to M-M2-06): the modelled reference energy and its variation under each member, by technology, region and nested fleet scenario; refused on
        real data before `prereg-v2`. It reads the tables of M1 and prepares the planned units with the same formulas; nothing is downloaded."""
        from geofrea.core import paths as core_paths
        from geofrea.fleet_risk.config import load_config as load_fleet_config
        from geofrea.fleet_risk.inputs import atmosphere_inputs
        from geofrea.fleet_risk.regions import read_region_polygons
        from geofrea.supply_gap.config import load_config as load_supply_config
        from geofrea.supply_gap.contracts import SCHEMA_VERSION as SUPPLY_GAP_SCHEMA_VERSION
        from geofrea.supply_gap.inputs import run_country as run_supply_gap

        countries = load_countries(COUNTRIES_YAML)[context.country_code]
        fleet_cfg = load_fleet_config(FLEET_RISK_YAML)
        if fleet_cfg.region_gadm_level is None:
            raise ValueError("fleet_risk.yaml has no region_gadm_level (the region of a unit is the GADM unit, DEC-117)")
        registry = load_technologies(TECHNOLOGIES_YAML)
        params = context.require_country_params("technologies")
        resolved = {}
        for tech in ("solar", "wind"):
            try:
                resolved[tech] = resolve_technology(
                    context.country_code, tech, registry.technologies[tech], getattr(params.technologies, tech),
                    POWER_CURVES_DIR, production, wind_cf_integral,
                )  # fmt: skip
            except MissingParameterError as exc:
                logger.warning("supply_gap %s: %s", tech, exc)
                resolved[tech] = None
        siting_dir = output_dir(context.country_code, "siting_layers", "data", outputs=context.outputs_dir)
        atmosphere = atmosphere_inputs(
            context.country_code,
            climate_dir=output_dir(context.country_code, "climate_forcing", "data", outputs=context.outputs_dir),
            siting_dir=siting_dir,
            solar=resolved["solar"],
            wind=resolved["wind"],
        )
        raw = core_paths.fetched_raw("gem", "").parent
        polygons = read_region_polygons(context.country_code, raw, fleet_cfg.region_gadm_level, countries.get("gadm_level0_sha256"))
        result = run_supply_gap(
            context.country_code,
            cfg=load_supply_config(SUPPLY_GAP_YAML),
            polygons=polygons,
            forcing=atmosphere.forcing,
            gamma=atmosphere.gamma,
            wind=atmosphere.wind,
            pvout_path=Path(siting_dir) / "pvout_kwh_kwp_day.tif",
            root=context.outputs_dir,
        )
        context.register_artifact("supply_gap", result.supply_gap, SUPPLY_GAP_SCHEMA_VERSION)
        return result

    def adaptive_expansion_run(context: PhaseContext):
        """M3 (M-M3-01 to M-M3-06): least-cost (B0) and favourable-region (I) portfolios that cover the gap of M2, by member, fleet scenario, cost and land scenario
        and pooling; refused on real data before `prereg-v2`. It reads the outputs of F5, F6, M1 and M2; nothing is downloaded and no solver is used."""
        from geofrea.adaptive_expansion.config import load_config as load_expansion_config
        from geofrea.adaptive_expansion.contracts import SCHEMA_VERSION as EXPANSION_SCHEMA_VERSION
        from geofrea.adaptive_expansion.inputs import run_country as run_expansion
        from geofrea.core import paths as core_paths
        from geofrea.fleet_risk.config import load_config as load_fleet_config
        from geofrea.fleet_risk.inputs import atmosphere_inputs
        from geofrea.fleet_risk.regions import read_region_polygons
        from geofrea.supply_gap.config import load_config as load_supply_config

        countries = load_countries(COUNTRIES_YAML)[context.country_code]
        fleet_cfg = load_fleet_config(FLEET_RISK_YAML)
        if fleet_cfg.region_gadm_level is None:
            raise ValueError(
                "fleet_risk.yaml has no region_gadm_level (the region of a unit is the GADM unit, DEC-117)"
            )
        registry = load_technologies(TECHNOLOGIES_YAML)
        params = context.require_country_params("technologies")
        resolved = {}
        for tech in ("solar", "wind"):
            try:
                resolved[tech] = resolve_technology(
                    context.country_code, tech, registry.technologies[tech], getattr(params.technologies, tech),
                    POWER_CURVES_DIR, production, wind_cf_integral,
                )  # fmt: skip
            except MissingParameterError as exc:
                logger.warning("adaptive_expansion %s: %s", tech, exc)
                resolved[tech] = None
        siting_dir = output_dir(
            context.country_code, "siting_layers", "data", outputs=context.outputs_dir
        )
        atmosphere = atmosphere_inputs(
            context.country_code,
            climate_dir=output_dir(
                context.country_code, "climate_forcing", "data", outputs=context.outputs_dir
            ),
            siting_dir=siting_dir,
            solar=resolved["solar"],
            wind=resolved["wind"],
        )
        raw = core_paths.fetched_raw("gem", "").parent
        polygons = read_region_polygons(
            context.country_code,
            raw,
            fleet_cfg.region_gadm_level,
            countries.get("gadm_level0_sha256"),
        )
        result = run_expansion(
            context.country_code,
            cfg=load_expansion_config(ADAPTIVE_EXPANSION_YAML),
            supply_cfg=load_supply_config(SUPPLY_GAP_YAML),
            polygons=polygons,
            forcing=atmosphere.forcing,
            gamma=atmosphere.gamma,
            root=context.outputs_dir,
        )
        context.register_artifact(
            "adaptive_expansion", result.adaptive_expansion, EXPANSION_SCHEMA_VERSION
        )
        return result

    def climate_evaluation_run(context: PhaseContext):
        """F7 (M-F7-01): the tables of F5, M1, M2 and M3 by climate member and their summary; nothing is recomputed; refused on real data before `prereg-v2`."""
        from geofrea.climate_evaluation.config import load_config as load_evaluation_config
        from geofrea.climate_evaluation.contracts import SCHEMA_VERSION as EVALUATION_SCHEMA_VERSION
        from geofrea.climate_evaluation.pipeline import build_climate_evaluation

        result = build_climate_evaluation(context.country_code, cfg=load_evaluation_config(CLIMATE_EVALUATION_YAML), root=context.outputs_dir)
        context.register_artifact("climate_evaluation", result.climate_evaluation, EVALUATION_SCHEMA_VERSION)
        return result

    def climate_maps_run(context: PhaseContext) -> MapsSummary:
        """F4 (J-5): one diagnostic map per member."""
        smoothing = load_experiments(EXPERIMENTS_YAML).absolute_maps.display_smoothing
        if use_v2:
            from geofrea.climate_forcing_v2 import maps as v2_maps

            built = v2_maps.build_maps_v2(
                context.country_code, figures, smoothing, root=context.outputs_dir
            )
            result = MapsSummary(
                country_code=built["country"],
                n_figures=built["n_figures"],
                figures=[Path(f) for f in built["figures"]],
            )
        else:
            result = build_maps(context.country_code, figures, smoothing)
        _register_json_artifact(context, "climate_maps", result)
        return result

    def technical_potential_run(context: PhaseContext) -> PotentialSummary:
        """F5: capacity, capacity factor and energy per cell, member and land scenario; fails loudly while parameters are absent."""
        result = build_potential(
            context.country_code,
            load_technologies(TECHNOLOGIES_YAML),
            context.require_country_params("technologies"),
            technologies,
            EXPERIMENTS_YAML,
            POWER_CURVES_DIR,
            audit_config=load_audit_config(AUDIT_YAML),
            production=production,
            wind_cf_integral=wind_cf_integral,
        )
        for tech, potential in result.technologies.items():
            for scenario, entry in potential.scenarios.items():
                context.register_artifact(
                    f"potential_{tech}__{scenario}", entry.path, POTENTIAL_TABLE_SCHEMA_VERSION
                )
            context.register_artifact(
                f"potential_aggregates_{tech}", potential.aggregates, POTENTIAL_TABLE_SCHEMA_VERSION
            )
            for scenario, entry in potential.scenarios.items():
                context.register_artifact(
                    f"ensemble_{tech}__{scenario}",
                    entry.ensemble_path,
                    ENSEMBLE_TABLE_SCHEMA_VERSION,
                )
            for scenario, entry in potential.scenarios.items():
                if (
                    entry.class_flag_path is not None
                ):  # only a technology with a class flag writes one (wind)
                    context.register_artifact(
                        f"class_flag_{tech}__{scenario}",
                        entry.class_flag_path,
                        CLASS_FLAG_TABLE_SCHEMA_VERSION,
                    )
        _register_json_artifact(context, "technical_potential", result)
        return result

    def lcoe_modeling_run(context: PhaseContext) -> LcoeSummary:
        """F6: LCOE scenarios, summaries with the cost envelope, CF sensitivity and nominal supply curves per technology; fails loudly while parameters are absent."""
        if max_batch_gb is None:
            raise RuntimeError("lcoe_modeling needs settings.yaml memory.max_batch_gb (A-10)")
        result = build_lcoe(
            context.country_code,
            load_technologies(TECHNOLOGIES_YAML),
            context.require_country_params("technologies"),
            technologies,
            max_batch_gb=max_batch_gb,
            production=production,
            elevation_sensitivity=elevation_sensitivities(technologies),
        )
        for tech, entry in result.technologies.items():
            if entry.supply_curve_below_elevation_sensitivity is not None:
                context.register_artifact(
                    f"supply_curve_{tech}__below_elevation",
                    entry.supply_curve_below_elevation_sensitivity,
                    LCOE_TABLE_SCHEMA_VERSION,
                )
            context.register_artifact(
                f"lcoe_summary_{tech}", entry.lcoe_summary, LCOE_TABLE_SCHEMA_VERSION
            )
            context.register_artifact(
                f"lcoe_scenarios_{tech}", entry.lcoe_scenarios, LCOE_TABLE_SCHEMA_VERSION
            )
            context.register_artifact(
                f"lcoe_cf_sensitivity_{tech}", entry.lcoe_cf_sensitivity, LCOE_TABLE_SCHEMA_VERSION
            )
            context.register_artifact(
                f"supply_curve_{tech}", entry.supply_curve, LCOE_TABLE_SCHEMA_VERSION
            )
            for scenario, path in entry.lcoe_nominal_scenarios.items():
                context.register_artifact(
                    f"lcoe_nominal_{tech}__{scenario}", path, LCOE_TABLE_SCHEMA_VERSION
                )
        _register_json_artifact(context, "lcoe_modeling", result)
        return result

    def external_validation_run(context: PhaseContext) -> ValidationSummary:
        """F7b: existing plants against the exclusion set, the LCOE deciles and the published estimates (validation only, V-06)."""
        acquisition = context.prior_results["data_acquisition"].output
        layers = {layer.layer_name: layer for layer in acquisition.layers}
        borders = resolved_path(layers.get("borders"))
        if borders is None:
            raise GridAlignmentRequiresBordersError(
                f"external_validation requires a resolved 'borders' layer for {context.country_code!r}"
            )
        result = build_external_validation(
            context.country_code,
            load_technologies(TECHNOLOGIES_YAML),
            technologies,
            EXPERIMENTS_YAML,
            context.prior_results["grid_alignment"].output,
            context.prior_results["siting_layers"].output,
            load_mainland_boundary(borders),
            resolved_path(layers.get("protected")),
            resolved_path(layers.get("lakes")),
            resolved_path(layers.get("rivers")),
            production=production,
        )
        for kind, path in result.tables.items():
            context.register_artifact(kind, path, VALIDATION_TABLE_SCHEMA_VERSION)
        _register_json_artifact(context, "external_validation", result)
        return result

    def lcoe_maps_run(context: PhaseContext) -> LcoeMapsSummary:
        """F6 (D-F6-015): COG and maps of the LCOE at m0 (nominal and the two ends of the cost envelope), the nominal LCOE by SSP and the supply curve."""
        experiments = load_experiments(EXPERIMENTS_YAML)
        core = experiments.windows["core"]
        result = build_lcoe_maps(
            context.country_code,
            technologies,
            figures,
            f"{core['start_year']}-{core['end_year']}",
        )
        for key, path in result.rasters.items():
            context.register_artifact(key, path, "1.0")
        _register_json_artifact(context, "lcoe_maps", result)
        return result

    def potential_maps_run(context: PhaseContext) -> PotentialMapsSummary:
        """F5 (D-F5-015): COG of potential density and capacity factor at m0 (central scenario) and the T-R1 figure."""
        units = None
        if (
            figures == "all"
        ):  # the maps of capacity and energy per state need the admin1 units of F3 (D-F5-029)
            acquisition = context.prior_results["data_acquisition"].output
            layers = {layer.layer_name: layer for layer in acquisition.layers}
            admin1 = resolved_path(layers.get("admin1"))
            if admin1 is None:
                raise MissingRequiredLayerError(
                    f"potential_maps requires a resolved 'admin1' layer for {context.country_code!r}"
                )
            units = read_units(gpd.read_file(str(admin1)))
        resolved = None
        if figures in (
            "all",
            "summary",
        ):  # the F5 parameters of the run decide the 0.01 degree display layers (COMMAND 70, 75)
            registry = load_technologies(TECHNOLOGIES_YAML)
            country_params = context.require_country_params("technologies")
            resolved = {
                tech: resolve_technology(
                    context.country_code,
                    tech,
                    registry.technologies[tech],
                    getattr(country_params.technologies, tech),
                    POWER_CURVES_DIR,
                    production,
                    wind_cf_integral,
                )
                for tech in technologies
            }
        result = build_potential_maps(
            context.country_code,
            technologies,
            figures,
            units=units,
            absolute_maps=load_experiments(EXPERIMENTS_YAML).absolute_maps,
            resolved=resolved,
        )
        for key, path in {
            **result.rasters,
            **result.absolute_figures,
            **result.question_figures,
        }.items():
            context.register_artifact(key, path, "1.0")
        _register_json_artifact(context, "potential_maps", result)
        return result

    def results_synthesis_run(context: PhaseContext) -> ThesisSummary:
        """F8 (M-F8-01): the thesis tables and figures of the country, read from its registered artifacts into `outputs/thesis/`."""
        result = build_thesis(
            context.country_code,
            technologies,
            technologies_yaml=TECHNOLOGIES_YAML,
            experiments_yaml=EXPERIMENTS_YAML,
            parameters_json=PARAMETERS_JSON,
            methodology_md=METHODOLOGY_MD,
            phase_graph=graph,
        )
        _register_json_artifact(context, "results_synthesis", result)
        return result

    def overview_run(context: PhaseContext) -> OverviewSummary:
        """Overview figures and tables of the country's pipeline state (visual QC, no new result)."""
        result = build_overview(
            context.country_code,
            figures,
            load_experiments(EXPERIMENTS_YAML).absolute_maps.display_smoothing,
        )
        _register_json_artifact(context, "overview", result)
        return result

    graph: dict[
        str, tuple[str, ...]
    ] = {}  # filled below from the specs, read by results_synthesis_run (T-M1)

    specs = [
        PhaseSpec(
            name="data_acquisition",
            output_model=AcquisitionResult,
            run=_data_acquisition_run,
            requires=frozenset(),
            produces=frozenset({"layer_registry"}),
            produces_schema_versions={"layer_registry": _LAYER_REGISTRY_SCHEMA_VERSION},
            summarize=_summarize_acquisition,
        ),
        PhaseSpec(
            name="data_quality_audit",
            output_model=AuditResult,
            run=data_quality_audit_run,
            requires=frozenset({"layer_registry"}),
            produces=frozenset({"audit_report"}),
            produces_schema_versions={"audit_report": _AUDIT_REPORT_SCHEMA_VERSION},
            summarize=_summarize_audit,
        ),
        PhaseSpec(
            name="grid_alignment",
            output_model=GridAlignmentResult,
            run=grid_alignment_run,
            requires=frozenset({"layer_registry"}),
            produces=frozenset({"aligned_rasters", "reference_grid"})
            | {f"aligned/{key}" for key in _ALIGNED_RASTER_LAYER_KEYS}
            | {f"aligned/{key}" for key in optional_aligned_keys}
            | {f"aligned/wind_{key}" for key in _WIND_LAYER_KEYS},
            summarize=_summarize_grid_alignment,
        ),
        PhaseSpec(
            name="external_inputs",
            output_model=ExternalInputsReport,
            run=external_inputs_run,
            requires=frozenset(),
            produces=frozenset({"external_inputs"}),
            summarize=lambda out: (
                f"{out.cmip6_files} CMIP6, {out.isimip3b_files} ISIMIP3b, {out.era5_files} ERA5 files present and registered"
            ),
        ),
        PhaseSpec(
            name="siting_layers",
            output_model=SitingLayersResult,
            run=siting_layers_run,
            requires=frozenset(
                {"audit_report", "aligned/grid", "aligned/roads", "aligned/solar"}
                | {
                    f"aligned/wind_{product}_{h}m"
                    for product in ("weibull_a", "weibull_k", "air_density")
                    for h in (100, 150, 200)
                }
            ),
            produces=siting_keys,
            summarize=lambda out: f"{len(out.layers)} physical-unit layers",
        ),
        PhaseSpec(
            name="land_eligibility",
            output_model=EligibilitySummary,
            run=land_eligibility_run,
            requires=siting_keys
            | {
                "layer_registry",
                "audit_report",
                "aligned/land_cover_counts",
                "aligned/slope_counts",
                "aligned/population",
                "aligned/settlements",
                "aligned/grid",
                "aligned/grid_distance_capped",
                "aligned/roads_distance_capped",
            },
            produces=eligibility_keys,
            summarize=lambda out: "; ".join(
                f"{t}: {s.n_candidates:,} candidate cells, {100 * s.eligible_share:.1f}% of the land eligible"
                for t, s in out.technologies.items()
            ),
        ),
        PhaseSpec(
            name="climate_forcing",
            input_gate=climate_forcing_gate if use_v2 and country_code else None,
            output_model=ForcingSummaryV2 if use_v2 else ForcingSummary,
            run=climate_forcing_run,
            requires=frozenset({"reference_grid", "audit_report", "external_inputs"}),
            produces=frozenset({"forcing", "forcing_masked", "members"})
            | (
                frozenset({"forcing_sensitivity_2071_2100", "members_sensitivity_2071_2100"})
                if use_v2
                else frozenset()
            ),
            summarize=lambda out: (
                f"{out.n_cells} cells x {out.n_members} members = {out.n_rows} rows; "
                + (
                    f"ISIMIP3b, {out.n_sensitivity_members} members of 2071-2100 for the maps"
                    if use_v2
                    else f"{out.n_masked_cell_members} masked cell-members"
                )
            ),
        ),
        PhaseSpec(
            name="technical_potential",
            output_model=PotentialSummary,
            run=technical_potential_run,
            requires=eligibility_keys | siting_keys | {"forcing", "forcing_masked", "members"},
            produces=frozenset({"technical_potential"})
            | {
                f"potential_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS
            }
            | {f"potential_aggregates_{tech}" for tech in technologies}
            | {
                f"ensemble_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS
            }
            | {
                f"class_flag_{tech}__{scenario}"
                for tech in technologies
                if flagged_technologies.get(tech, False)
                for scenario in LAND_SCENARIOS
            },
            summarize=lambda out: "; ".join(
                f"{t}: "
                + ", ".join(f"{s} {e.p_gw_reference:.3g} GW" for s, e in p.scenarios.items())
                for t, p in out.technologies.items()
            ),
        ),
        PhaseSpec(
            name="lcoe_modeling",
            output_model=LcoeSummary,
            run=lcoe_modeling_run,
            requires=eligibility_keys
            | {"forcing", "members"}
            | {
                f"potential_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS
            },
            produces=frozenset({"lcoe_modeling"})
            | {
                f"{kind}_{tech}"
                for tech in technologies
                for kind in (
                    "lcoe_summary",
                    "lcoe_scenarios",
                    "lcoe_cf_sensitivity",
                    "supply_curve",
                )
            }
            | {
                f"lcoe_nominal_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS[1:]
            }
            | {
                f"supply_curve_{tech}__below_elevation"
                for tech, cap in elevation_sensitivities(technologies).items()
                if cap is not None
            },
            summarize=lambda out: "; ".join(
                f"{t}: {e.n_rows} cell-members, {e.n_scenarios} scenarios, "
                f"nominal LCOE at m0 median {e.lcoe_nominal_m0_median} USD/MWh"
                for t, e in out.technologies.items()
            ),
        ),
        PhaseSpec(
            name="external_validation",
            output_model=ValidationSummary,
            run=external_validation_run,
            requires=eligibility_keys
            | siting_keys
            | {
                "layer_registry",
                "aligned/land_cover_counts",
                "aligned/slope_counts",
                "aligned/population",
                "aligned/settlements",
                "aligned/grid",
            }
            | {
                f"potential_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS
            }
            | {f"lcoe_summary_{tech}" for tech in technologies},
            produces=frozenset({"external_validation", *VALIDATION_TABLES}),
            summarize=lambda out: "; ".join(
                f"{t}: {v.n_units} units, {v.capacity_mw:,.0f} MW, {v.n_outside_grid} outside the grid"
                for t, v in out.technologies.items()
            ),
        ),
        PhaseSpec(
            name="lcoe_maps",
            output_model=LcoeMapsSummary,
            run=lcoe_maps_run,
            requires=eligibility_keys
            | {"members"}
            | {f"lcoe_summary_{tech}" for tech in technologies}
            | {f"supply_curve_{tech}" for tech in technologies},
            produces=frozenset({"lcoe_maps"})
            | {f"lcoe_{stat}_{tech}" for tech in technologies for stat in ("nominal", "envlow", "envhigh")}
            | {
                f"lcoe_nominal_{tech}__{ssp_slug(ssp)}"
                for tech in technologies
                for ssp in load_ensemble(EXPERIMENTS_YAML).ssps
            },
            summarize=lambda out: f"{len(out.rasters)} rasters and {len(out.figures)} figures",
        ),
        PhaseSpec(
            name="potential_maps",
            output_model=PotentialMapsSummary,
            run=potential_maps_run,
            requires=eligibility_keys
            | {"layer_registry"}
            | {
                f"potential_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS
            }
            | {f"potential_aggregates_{tech}" for tech in technologies},
            produces=frozenset({"potential_maps"})
            | {f"potential_density_{tech}" for tech in technologies}
            | {f"capacity_factor_{tech}" for tech in technologies}
            | artifact_keys(
                "potential_maps",
                technologies,
                figures,
                load_experiments(EXPERIMENTS_YAML).absolute_maps.per_cell,
            )
            | {f"potential_breaks_{tech}" for tech in technologies if figures == "all"},
            summarize=lambda out: f"{len(out.rasters)} rasters and {len(out.figures)} figures",
        ),
        PhaseSpec(
            name="results_synthesis",
            output_model=ThesisSummary,
            run=results_synthesis_run,
            requires=frozenset({"members", "external_validation", *VALIDATION_TABLES})
            | {f"potential_aggregates_{tech}" for tech in technologies}
            | {f"supply_curve_{tech}" for tech in technologies}
            | {f"potential_{tech}__central" for tech in technologies}
            | {f"potential_density_{tech}" for tech in technologies}
            | {f"lcoe_nominal_{tech}" for tech in technologies},
            produces=frozenset({"results_synthesis"}),
            summarize=lambda out: (
                f"{sum(len(f) for f in out.built.values())} files for {len(out.built)} outputs"
                + (f"; {len(out.not_built)} items not built" if out.not_built else "")
            ),
        ),
        PhaseSpec(
            name="hazard_context",
            input_gate=hazard_context_gate if use_v2 and country_code else None,
            output_model=HazardSummaryV2 if use_v2 else HazardSummary,
            run=hazard_context_run,
            requires=frozenset({"members", "reference_grid"}),
            produces=frozenset({"hazard_context"}),
            summarize=lambda out: f"{out.n_cells} cells x {out.n_hazard_members} hazard members",
        ),
        PhaseSpec(
            name="hydrology_forcing",
            input_gate=hydrology_forcing_gate if country_code else None,
            output_model=HydrologySummary,
            run=hydrology_forcing_run,
            requires=frozenset(),
            produces=frozenset({"hydrology_forcing"}),
            summarize=lambda out: (
                f"{out.n_members} members x {out.n_cells} cells, {out.n_valid} valid of {out.n_rows} rows"
            ),
        ),
        PhaseSpec(
            name="fleet_risk",
            output_model=FleetRiskSummary,
            run=fleet_risk_run,
            requires=frozenset({"hydrology_forcing", "forcing"}) | siting_keys,
            produces=frozenset({"fleet_risk"}),
            preregistered=True,
            summarize=lambda out: "; ".join(
                f"{c.technology} {c.status} ({c.n_eligible} of {c.n_operating} operating units, H1 {c.h1_decision}, H2 {c.h2_decision})"
                for c in out.components
            ),
        ),
        PhaseSpec(
            name="supply_gap",
            output_model=SupplyGapSummary,
            run=supply_gap_run,
            requires=frozenset({"fleet_risk", "forcing"}) | siting_keys,
            produces=frozenset({"supply_gap"}),
            preregistered=True,
            summarize=lambda out: (
                f"{len(out.scenarios)} fleet scenarios, technologies {', '.join(out.technologies) or 'none'}; hydro {out.hydro_status}; "
                f"{out.official_context_rows} official context rows"
            ),
        ),
        PhaseSpec(
            name="adaptive_expansion",
            output_model=AdaptiveExpansionSummary,
            run=adaptive_expansion_run,
            requires=frozenset(
                {"supply_gap", "lcoe_modeling", "technical_potential", "forcing", "fleet_risk"}
            )
            | {
                f"potential_{tech}__{scenario}"
                for tech in technologies
                for scenario in LAND_SCENARIOS
            }
            | {f"lcoe_summary_{tech}" for tech in technologies},
            produces=frozenset({"adaptive_expansion"}),
            preregistered=True,
            summarize=lambda out: (
                f"rules {', '.join(out.rules)}; pooling {', '.join(out.pooling_modes)}; {out.n_members} future members; "
                f"{out.n_atoms_input} candidate atoms read"
            ),
        ),
        PhaseSpec(
            name="climate_evaluation",
            output_model=ClimateEvaluationSummary,
            run=climate_evaluation_run,
            requires=frozenset({"fleet_risk", "supply_gap", "adaptive_expansion"}) | {f"potential_aggregates_{tech}" for tech in technologies},
            produces=frozenset({"climate_evaluation"}),
            preregistered=True,
            summarize=lambda out: (
                f"{out.n_metrics} metrics, {out.n_member_rows} member rows, {out.n_summaries} summaries ({out.n_not_comparable} not comparable)"
            ),
        ),
        PhaseSpec(
            name="climate_maps",
            output_model=MapsSummary,
            run=climate_maps_run,
            requires=frozenset({"forcing", "forcing_masked"})
            | (
                frozenset({"forcing_sensitivity_2071_2100", "members_sensitivity_2071_2100"})
                if use_v2
                else frozenset()
            ),
            produces=frozenset({"climate_maps"}),
            summarize=lambda out: f"{out.n_figures} figures",
        ),
        PhaseSpec(
            name="overview",
            output_model=OverviewSummary,
            run=overview_run,
            requires=siting_keys
            | eligibility_keys
            | {"aligned_rasters", "forcing", "forcing_masked", "hazard_context"},
            produces=frozenset({"overview"}),
            summarize=lambda out: f"{len(out.figures)} figures and 1 table",
        ),
    ]
    if country_code is not None:
        source = DiskConfigSource(
            {
                "experiments": EXPERIMENTS_YAML,
                "parameters": PARAMETERS_JSON,
                "audit": AUDIT_YAML,
                "technologies": TECHNOLOGIES_YAML,
                "settings": SETTINGS_YAML,
                "countries": COUNTRIES_YAML,
                "published_potential": PUBLISHED_POTENTIAL_YAML,
                "fleet_risk": FLEET_RISK_YAML,
                "supply_gap": SUPPLY_GAP_YAML,
                "adaptive_expansion": ADAPTIVE_EXPANSION_YAML,
                "climate_acquisition": CLIMATE_ACQUISITION_YAML,
            },
            POWER_CURVES_DIR,
        )
        specs = [
            replace(
                spec,
                config_fingerprint=config_fingerprint(spec.name, country_code, source),
                code_fingerprint=cached_code_fingerprint(spec.name),
            )
            for spec in specs
        ]
    validate_against(
        {spec.name for spec in specs}
    )  # config/phases.yaml names every PhaseSpec and only them (COMMAND 200)
    graph.update(phase_graph(specs))
    return specs


def thesis_phase_graph(technologies: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    """The phase graph the orchestrator derives from the phase specifications, for T-M1 (the edges do not depend on the values of the arguments)."""
    specs = _build_phase_specs(
        ResolutionsConfig(suitability=0.01),
        100.0,
        load_audit_config(AUDIT_YAML),
        technologies,
    )
    return phase_graph(specs)


def _resolved_config_json(
    settings: SettingsFile, parameters, scale: str = DEFAULT_SCALE.scale_id
) -> str:
    return json.dumps(
        {
            "settings": settings.model_dump(mode="json"),
            "parameters": parameters.model_dump(mode="json"),
            "scale": scale,
        },
        sort_keys=True,
    )


# the phases that fetch pinned raw inputs: a file they fetch may be absent while they are still to execute (`acquired_by` in config/raw_inputs/)
ACQUISITION_PHASES: frozenset[str] = frozenset({"data_acquisition"})
# the result of each climate gate already run in this process: (country, phase) -> what it returned
_CLIMATE_GATE_RESULTS: dict[tuple[str, str], object] = {}


def _is_synthetic_country(country_code: str) -> bool:
    return bool(load_countries(COUNTRIES_YAML).get(country_code, {}).get("synthetic_fixture_root"))


def _configured_inputs(country_code: str) -> list[tuple[str, Path]]:
    """The data files the configuration points a phase to: each must be listed in the input manifest."""
    geospatial = load_settings(SETTINGS_YAML).geospatial
    out = [(phase, data_root() / geospatial.pvcz_csv) for phase in ("land_eligibility", "lcoe_modeling")]
    out.append(("grid_alignment", data_root() / geospatial.poi_substations_geojson.format(iso=country_code)))
    params = load_parameters(PARAMETERS_JSON).countries.get(country_code)
    if params is not None and params.connection is not None:
        out.append(("lcoe_modeling", data_root() / params.connection.conversion_indices_path))
    return out


def _verify_raw_inputs(country_code: str, phases: list[str], pending: frozenset[str] = frozenset()):
    """The gate of the pinned non-climate inputs that `phases` consume (M-F4-09); every file is read once per process."""
    return shared_verifier(data_root()).verify(
        country_code,
        phases,
        registry=summary_path(country_code, "data_acquisition"),
        configured=_configured_inputs(country_code),
        pending_acquisition=pending,
    )


def _input_gate(country_code: str, phase: str, climate_gate, pinned: bool):
    """The input gate of `phase`: its pinned non-climate inputs and, for a climate phase, its climate gate (once per process)."""

    def gate() -> str:
        checked = []
        if pinned:
            checked.append(str(_verify_raw_inputs(country_code, [phase])))
        if climate_gate is not None:
            key = (country_code, phase)
            if key not in _CLIMATE_GATE_RESULTS:
                _CLIMATE_GATE_RESULTS[key] = climate_gate()
            checked.append(f"{_CLIMATE_GATE_RESULTS[key]} climate files")
        return "; ".join(checked)

    return gate


def _execute_gate(country_code: str, phase: str, pinned: bool):
    """The check before `phase` executes. The climate files are not read here: the F4 build verifies the ones it consumes (M-F4-08)."""

    def gate() -> str:
        if not pinned:
            return ""
        return str(_verify_raw_inputs(country_code, [phase], ACQUISITION_PHASES & {phase}))

    return gate


def _output_gate(country_code: str, phase: str):
    """After an acquisition phase ran: read again what it fetches and require the pinned content before any consumer starts."""

    def gate() -> str:
        shared_verifier(data_root()).forget(country_code, phase)
        return str(_verify_raw_inputs(country_code, [phase]))

    return gate


def _with_input_gates(country_code: str, specs: list[PhaseSpec]) -> list[PhaseSpec]:
    """`specs` with the input gates on every phase that consumes a pinned input; a synthetic country is left as it is."""
    if not country_code or _is_synthetic_country(country_code):
        return specs
    pinned = gated_phases(country_code)
    return [
        replace(
            spec,
            input_gate=_input_gate(country_code, spec.name, spec.input_gate, spec.name in pinned),
            execute_gate=_execute_gate(country_code, spec.name, spec.name in pinned),
            output_gate=_output_gate(country_code, spec.name) if spec.name in pinned & ACQUISITION_PHASES else None,
        )
        if spec.name in pinned or spec.input_gate is not None
        else spec
        for spec in specs
    ]


def _needed_phases(specs: list[PhaseSpec], target_phases: list[str]) -> list[str]:
    graph = phase_graph(specs)
    needed: set[str] = set()
    stack = [t for t in target_phases if t in graph]
    while stack:
        name = stack.pop()
        if name not in needed:
            needed.add(name)
            stack += graph[name]
    return sorted(needed)


def _preflight_inputs(
    country_code: str, specs: list[PhaseSpec], target_phases: list[str], official: bool, executing: frozenset[str] = frozenset()
) -> None:
    """Verify every input of the needed phases before any of them runs or resumes.

    A file that an acquisition phase of `executing` will fetch may be absent here; that phase and its consumers verify it after it ran. An official
    run verifies the climate files too, before the first calculation.

    Raises:
        InputGateError: an input is not the pinned one. Nothing has run.
    """
    if _is_synthetic_country(country_code):
        return
    needed = _needed_phases(specs, target_phases)
    decided = set(REAL_RUN_PHASES) | {spec.name for spec in specs if spec.preregistered}
    official = official or bool(decided & set(needed))
    logger.info("%s: verifying the raw inputs of %d phases", country_code, len(needed))
    report = _verify_raw_inputs(country_code, needed, ACQUISITION_PHASES & executing)
    logger.info("%s: raw inputs verified: %s in %.1f s", country_code, report, report.seconds)
    if official:  # the climate files too, before the first calculation; the resume gates reuse the result
        for spec in specs:
            if spec.name in needed and spec.input_gate is not None and spec.name in CLIMATE_GATED_PHASES:
                try:
                    spec.input_gate()
                except InputGateError:
                    raise
                except Exception as exc:
                    raise InputGateError(country_code, [f"{spec.name}: {exc}"]) from exc


CLIMATE_GATED_PHASES: tuple[str, ...] = ("climate_forcing", "hazard_context", "hydrology_forcing")


def _country_phase_specs(
    country_code: str,
    country_params,
    resolutions: ResolutionsConfig,
    distance_cap_km: float,
    audit_config: AuditConfig,
    technologies: tuple[str, ...],
    production: bool,
    figures: str,
    max_batch_gb: float | None,
    wind_cf_integral: str,
) -> list[PhaseSpec]:
    """The phase specifications of a run of `country_code` (what the run and the plan of the run both start from)."""
    specs = _build_phase_specs(
        resolutions,
        distance_cap_km,
        audit_config,
        technologies,
        production,
        figures,
        max_batch_gb,
        country_code,
        wind_cf_integral,
        _OPTIONAL_ALIGNED_RASTER_LAYER_KEYS
        if country_params is not None
        and country_params.connection is not None
        and country_params.connection.poi_sensitivity_threshold_kv is not None
        else (),
    )
    return _with_input_gates(country_code, specs)


# The phases of F6 onwards: they run on a real country only when the invocation asks for it with `--real-run` (the accident of COMMAND 162B).
REAL_RUN_PHASES: tuple[str, ...] = (
    "lcoe_modeling",
    "external_validation",
    "lcoe_maps",
    "results_synthesis",
)


def real_run_refusal(
    countries: list[str],
    target_phases: list[str],
    rerun_phases: list[str],
    synthetic_countries: set[str],
    real_run: bool,
) -> str | None:
    """The message that refuses the invocation, or None when it may start.

    An invocation that asks for a phase of `REAL_RUN_PHASES` (in the target phases or in the rerun phases) on a country that is not a synthetic
    fixture needs `--real-run`. The pre-registration guard of the orchestrator is a separate check and still runs with the option (L-244).

    Args:
        countries: The ISO3 codes of the run.
        target_phases: The target phases of the run.
        rerun_phases: The phases to execute again.
        synthetic_countries: The countries of `countries.yaml` that are test fixtures (`synthetic_fixture_root`).
        real_run: Whether the invocation carries `--real-run`.
    """
    if real_run:
        return None
    refused = [p for p in REAL_RUN_PHASES if p in set(target_phases) | set(rerun_phases)]
    real = [c for c in countries if c not in synthetic_countries]
    if not refused or not real:
        return None
    return (
        f"run refused: the phases {', '.join(refused)} (F6 onwards) were requested for the real countries {', '.join(real)} without --real-run. "
        "Add --real-run to run them on real data (the pre-registration guard still applies), or use --plan to see what the invocation would do."
    )


def print_plan(
    country_code: str,
    entries: list,
    target_phases: list[str],
    rerun_phases: list[str],
    scale: str,
    refusal: str | None,
) -> None:
    """Print the plan of one country: phase, action and reason, as `Orchestrator.plan` gave it."""
    print(
        f"PLAN {country_code} (scale {scale}): target phases {target_phases}, rerun {rerun_phases}; nothing is executed and no manifest is written"
    )
    width = max((len(e.phase) for e in entries), default=5)
    name_width = max((len(phase_label(e.phase)) for e in entries), default=5)
    for e in entries:
        print(
            f"  {e.phase:<{width}}  {phase_label(e.phase):<{name_width}}  {e.action:<16}  {e.reason}"
        )
    if not entries:
        print("  (no phase is needed)")
    if refusal:
        print(f"  NOTE: {refusal}")


def run_geofrea(
    country_code: str,
    target_phases: list[str],
    rerun_phases: list[str],
    resolutions: ResolutionsConfig,
    distance_cap_km: float,
    audit_config: AuditConfig,
    run_id: str,
    dirty: bool,
    revalidate_phases: list[str] | None = None,
    technologies: tuple[str, ...] = (),
    production: bool = False,
    figures: str = "all",
    max_batch_gb: float | None = None,
    scale: str = DEFAULT_SCALE.scale_id,
    wind_cf_integral: str = "exact",
    official: bool = False,
):
    """`_run_geofrea` at the cell scale `scale` (`core.scale`: `0p05deg`, the default, or `0p1deg`; M-F3-06, V-07).

    The scale is the only difference between a run and its scale check: the same phases run, the cell size they read is the active scale,
    and the phases that depend on it write under `<phase>__<scale id>` with their own manifest (A-08).
    """
    with use_scale(scale):
        return _run_geofrea(
            country_code,
            target_phases,
            rerun_phases,
            resolutions,
            distance_cap_km,
            audit_config,
            run_id,
            dirty,
            revalidate_phases,
            technologies,
            production,
            figures,
            max_batch_gb,
            wind_cf_integral,
            official,
        )


def _run_geofrea(
    country_code: str,
    target_phases: list[str],
    rerun_phases: list[str],
    resolutions: ResolutionsConfig,
    distance_cap_km: float,
    audit_config: AuditConfig,
    run_id: str,
    dirty: bool,
    revalidate_phases: list[str] | None = None,
    technologies: tuple[str, ...] = (),
    production: bool = False,
    figures: str = "all",
    max_batch_gb: float | None = None,
    wind_cf_integral: str = "exact",
    official: bool = False,
) -> tuple[bool, Orchestrator]:
    """Run the phases needed to satisfy target_phases for a single country.

    Args:
        country_code: ISO-3166-alpha-3 code, must be a key in parameters.json.
        target_phases: RunConfig.target_phases for this run.
        rerun_phases: RunConfig.rerun_phases for this run.
        distance_cap_km: settings.yaml's `geospatial.distance_cap_km`, the `distance_capped` flag
            threshold (OQ-040), threaded to grid_alignment.
        resolutions: settings.yaml's `geospatial.resolutions`, threaded
            through to grid_alignment's PhaseSpec (see
            _build_phase_specs()).
        audit_config: config/audit.yaml, threaded through to
            data_quality_audit's PhaseSpec (see _build_phase_specs()).
        run_id: This run's identifier (see
            geofrea.core.orchestrator.compute_run_id).
        dirty: Whether the working tree has uncommitted changes (see
            geofrea.core.orchestrator.compute_dirty).
        technologies: settings.yaml's `run.technologies`, threaded to technical_potential.
        production: Whether this is a production run, threaded to technical_potential.
        figures: settings.yaml's `figures`, threaded to potential_maps.
        max_batch_gb: settings.yaml's `memory.max_batch_gb`, threaded to lcoe_modeling.

    Returns:
        A tuple: (True if every one of target_phases ended "success",
        False if any ended "failed" or "skipped_upstream_failed" —
        main()'s exit code is derived from this; see module-level Usage
        note), and the Orchestrator instance, whose `.manifest` and the
        returned `results` together give main() everything the
        end-of-run table (COMMAND ADJ-7 action 6) needs.
    """
    # Console: INFO and up, compact. File: everything any geofrea.*
    # module logs (DEBUG and up), including phase-lifecycle and progress
    # lines from orchestrator.py and from individual phase modules — see
    # geofrea.core.run_logging's module docstring for why this replaced
    # logging.basicConfig() + a FileHandler attached only to this
    # module's own logger (which never received other modules' records).
    log_file_path = log_path(country_code, run_id)
    file_handler = configure_logging(log_file_path)
    logger.info("Starting run for %s with run_id %s", country_code, run_id)

    parameters = load_parameters(PARAMETERS_JSON)
    # None is valid: a country present in countries.yaml but not yet in
    # parameters.json can still run phases that read no CountryParams
    # field (data_acquisition, grid_alignment). A phase that does need a
    # field fails loud via PhaseContext.require_country_params() instead
    # of every country needing full economic parameters up front.
    country_params = parameters.countries.get(country_code)

    orchestrator = Orchestrator(
        execution_settings=dict(EXECUTION_SETTINGS),
        outputs_dir=outputs_dir(),
        country_code=country_code,
        country_params=country_params,
        target_phases=target_phases,
        rerun_phases=rerun_phases,
        run_id=run_id,
        methodology_version=_read_methodology_version(METHODOLOGY_MD),
        dirty=dirty,
        prune_unregistered=True,
        revalidate_phases=revalidate_phases or [],
        deferred_check=deferred_check_for(
            country_code, DEFERRED_CHECKS_YAML, data_root(), outputs_dir()
        ),
        # the caps of config/memory_budget.json apply to a run of the pipeline, not to the tests (COMMAND 131); GEOFREA_MEMORY_CAPS=0 switches them off
        memory_caps=os.environ.get("GEOFREA_MEMORY_CAPS", "1") != "0",
        # the phases declared `preregistered` run on real data only against the annotated tag `prereg-v2`; a synthetic country is ignored
        preregistration_guard=lambda _phase: verify_preregistration(
            country_code, _config_source(), REPO_ROOT
        ),
    )

    specs = _country_phase_specs(
        country_code,
        country_params,
        resolutions,
        distance_cap_km,
        audit_config,
        technologies,
        production,
        figures,
        max_batch_gb,
        wind_cf_integral,
    )
    try:
        executing = frozenset(entry.phase for entry in orchestrator.plan(specs) if entry.action == "execute")
        _preflight_inputs(country_code, specs, target_phases, official, executing)
        results = orchestrator.run(specs)
    except InputGateError as exc:
        logger.error("%s", exc)
        logging.getLogger("geofrea").removeHandler(file_handler)
        file_handler.close()
        raise
    ok = all(results[name].status == "success" for name in target_phases)
    if not ok:
        logger.error(
            "Run incomplete for %s: %s",
            country_code,
            {
                name: results[name].status
                for name in target_phases
                if results[name].status != "success"
            },
        )
    else:
        logger.info("Run completed for %s.", country_code)

    logging.getLogger("geofrea").removeHandler(file_handler)
    file_handler.close()
    return ok, orchestrator, results


def _run_or_refuse(country_code: str, *args):
    """`run_geofrea`, or None when the input gate refused the country."""
    try:
        return run_geofrea(country_code, *args)
    except InputGateError:
        return False, None, {}


def _parse_args(argv: list[str]):
    import argparse

    parser = argparse.ArgumentParser(
        prog="python main.py",
        description="Run the GeoFREA pipeline: every phase a country needs, in dependency order.",
    )
    parser.add_argument(
        "countries",
        nargs="*",
        metavar="ISO3",
        help="country codes to run (e.g. PRT BRA IND); default: run.countries in settings.yaml, else every thesis country",
    )
    parser.add_argument(
        "--phases",
        help="comma-separated target phases (default: run.target_phases in settings.yaml); upstream phases are added automatically",
    )
    parser.add_argument(
        "--production",
        action="store_true",
        help="production run: refuse to start if a consumed parameter is a proxy or an uncertain parameter lacks a value or range",
    )
    parser.add_argument(
        "--revalidate",
        help="comma-separated phases whose stale_upstream entry is declared still valid because their current inputs are unchanged "
        "(the orchestrator checks that their required artifacts exist and records the lineage); used once after a contract change",
    )
    parser.add_argument(
        "--scale",
        choices=sorted(SCALES),
        default=DEFAULT_SCALE.scale_id,
        help="cell size of the run: 0p05deg (default, S-06) or 0p1deg, the scale check of V-07 (same code, same folders, file names with __0p1)",
    )
    parser.add_argument(
        "--publish-reference",
        action="store_true",
        help="after the run, keep the state of each country that ended with every target phase `success` as the reference of the store, if the gate passes "
        "(OQ-080: every phase of the round is compared with the reference, none is skipped; a DIFERENTE phase or a phase with no comparison refuses it). "
        "Without this flag the pipeline never moves the reference; scripts/maintenance/publish_reference.py does the same by hand, with the options for a first reference",
    )
    parser.add_argument(
        "--rerun",
        help="comma-separated phases to execute again even if the manifest records success (default: run.rerun_phases)",
    )
    parser.add_argument(
        "--real-run",
        action="store_true",
        help="required to run the phases of F6 onwards (lcoe_modeling, external_validation, "
        "lcoe_maps, results_synthesis) on a real country; without it the invocation is refused and nothing runs. The pre-registration "
        "guard still applies with the option. A synthetic country does not need it",
    )
    parser.add_argument(
        "--official",
        action="store_true",
        help="official run: read every pinned raw input and compare its SHA-256 before any phase (no metadata cache). Implied by --real-run and "
        "by the phases of F6 onwards and the decision phases",
    )
    parser.add_argument(
        "--f4-version",
        choices=("auto", "v1", "v2"),
        default="auto",
        help="forcing chain of climate_forcing, hazard_context and climate_maps: v2 (ISIMIP3b, the chain of the thesis, METHODOLOGY M-F4-01), v1 (CMIP6, legacy) "
        "or auto (v2 for a real country, v1 for a synthetic fixture country)",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="print, per country, the phases the invocation would execute, the ones it would resume from the manifest and the ones that are stale, "
        "with the reason; it executes nothing, writes no manifest and ends with exit code 0",
    )
    return parser.parse_args(argv)


def _draw_country_comparisons(potential_maps_done, settings, scale, countries, countries_config, default_countries) -> bool:
    """The comparison figures of the countries (spec v2 T-15 item 2, COMMAND 69): they read the tables of F3, F4 and F5 of every country that has them,
    so they are redrawn after the countries of this run, whichever of them ran now (a country without the tables is left out and the log says so).
    Returns False when the comparison failed."""
    if not (potential_maps_done and settings.figures == "all" and scale == DEFAULT_SCALE.scale_id):
        return True
    compared = countries if any(countries_config.get(c, {}).get("synthetic_fixture_root") for c in countries) else default_countries
    try:
        build_comparison(compared, tuple(settings.run.technologies))
    except Exception:
        logger.exception("the comparison of the countries failed for %s", compared)
        return False
    return True


def _round_provenance(settings, invocation_id: str, countries, run_id: str, git_commit: str, methodology_version: str, dirty: bool) -> dict:
    return {
        "invocation_id": invocation_id,
        "countries": sorted(countries),
        "run_id": run_id,
        "git_commit": git_commit,
        "dirty": dirty,
        "methodology_version": methodology_version,
        "memory": memory_record(settings.memory.max_batch_gb, os.environ.get("GEOFREA_MEMORY_CAPS", "1") != "0", MEMORY_BUDGET_JSON),
    }


def _declare_official_round(args, settings, statuses, manifests, run_failed: bool, provenance: dict) -> None:
    """The finalizer of the invocation (`core.official_scope`): only here is a round declared complete."""

    def preregistration_error(iso: str) -> str | None:
        try:
            verify_preregistration(iso, _config_source(), REPO_ROOT)
        except PreregistrationError as exc:
            return str(exc)
        return None

    problems, path = finalize_round(
        load_scope(),
        outputs_dir(),
        statuses,
        manifests,
        provenance,
        official=bool(args.official or args.real_run),
        scale=args.scale,
        f4_chain=args.f4_version,
        technologies=tuple(settings.run.technologies),
        preregistration_error=preregistration_error,
        run_failed=run_failed,
    )
    if problems:
        logger.warning("NOT a complete official round (%s): %s", path, "; ".join(problems))
    else:
        logger.info("official round complete: %s", path)


def elevation_sensitivities(technologies: tuple[str, ...]) -> dict[str, float | None]:
    """The altitude (m) above which each technology's results are also reported without the cells (OQ-058); None when it has none."""
    la = load_land_availability(EXPERIMENTS_YAML)
    return {
        t: elevation_sensitivity_m(la, t) if t in la.technologies else None for t in technologies
    }


def _keep_awake_enabled() -> bool:
    """settings.yaml's `keep_awake`; True when the settings cannot be read (`_main` reports that, and the run stays protected meanwhile)."""
    try:
        return load_settings(SETTINGS_YAML).keep_awake
    except Exception:  # noqa: BLE001 — any unreadable settings are reported by _main
        return True


def main(argv: list[str] | None = None) -> int:
    """Run the pipeline, with the computer kept awake when settings.yaml says `keep_awake` (V-T: no suspension in the middle of a phase; nothing on other systems)."""
    with keep_awake() if _keep_awake_enabled() else nullcontext():
        return _main(argv)


def _main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv or [])
    settings = load_settings(SETTINGS_YAML)
    # a fixed GDAL block cache for this process and, through the environment, for every layer child (COMMAND 88)
    os.environ["GDAL_CACHEMAX"] = str(settings.geospatial.gdal_cachemax_mb)
    os.environ["GEOFREA_CHECKPOINT_MAX_GB"] = str(
        settings.checkpoint_max_gb
    )  # the disk bound of the checkpoints, for every layer child (COMMAND 98)
    parameters = load_parameters(PARAMETERS_JSON)
    audit_config = load_audit_config(AUDIT_YAML)
    technologies = load_technologies(TECHNOLOGIES_YAML)
    experiments = load_experiments(EXPERIMENTS_YAML)
    try:
        validate_run_technologies(settings.run.technologies, technologies)
        validate_registry(technologies, experiments)
    except ConfigConsistencyError as exc:
        logger.error("%s", exc)
        return 1

    # "Known" is defined by countries.yaml (A-05's single source of
    # country-specific mappings), not parameters.json: a country can be
    # wired for data_acquisition/grid_alignment before its economics are
    # researched (see CountryParamsRequiredError). Empty run.countries
    # still means "every country parameters.json currently has", per
    # settings.yaml's own comment — that default is about scope, not a
    # requirement every country must satisfy.
    countries_config = load_countries(COUNTRIES_YAML)
    # Schema of the two country files (extra keys forbidden, COMMAND 126): a misspelled key is an error here, not a silent default.
    try:
        country_entries = validate_countries_config(countries_config)
        validate_country_names(yaml.safe_load(COUNTRY_NAMES_YAML.read_text(encoding="utf-8")))
    except CountryConfigError as exc:
        logger.error("%s", exc)
        return 1
    # A synthetic country (countries.yaml's synthetic_fixture_root, A-06/
    # D-core-017/D-core-018/OQ-032 verdict) is a test fixture, never a
    # thesis country — it must never enter the default "every country
    # parameters.json has" expansion below, only an explicit
    # settings.run.countries listing naming it (which a real run never
    # does; only a test/CI job targeting the fixture itself would). This
    # is the separation OQ-032's verdict requires enforced at the point
    # where "every country" would otherwise silently include it.
    default_countries = [
        c
        for c in parameters.countries
        if not countries_config.get(c, {}).get("synthetic_fixture_root")
    ]
    countries = [c.upper() for c in args.countries] or settings.run.countries or default_countries
    unknown = [c for c in countries if c not in countries_config]
    if unknown:
        logger.error(
            "Requested countries %s are not present in countries.yaml (known: %s).",
            unknown,
            sorted(
                c for c in countries_config if not countries_config[c].get("synthetic_fixture_root")
            ),
        )
        return 1
    # A country whose polygon crosses 180 degrees is refused before any phase (COMMAND 126; docs/LIMITATIONS.md).
    try:
        unchecked = refuse_antimeridian_countries(
            countries, country_entries, data_root() / "raw" / "gadm"
        )
    except AntimeridianCountryError as exc:
        logger.error("%s", exc)
        return 1
    if unchecked:
        logger.warning(
            "Antimeridian check not made for %s: no local GADM level-0 polygon before data_acquisition (docs/LIMITATIONS.md)",
            unchecked,
        )
    target_phases = (
        [p.strip() for p in args.phases.split(",") if p.strip()]
        if args.phases
        else settings.run.target_phases
    )
    rerun_phases = (
        [p.strip() for p in args.rerun.split(",") if p.strip()]
        if args.rerun
        else settings.run.rerun_phases
    )
    revalidate_phases = (
        [p.strip() for p in args.revalidate.split(",") if p.strip()] if args.revalidate else []
    )

    global F4_VERSION_REQUEST
    F4_VERSION_REQUEST = args.f4_version

    # F6 onwards on a real country runs only on request (`--real-run`, L-244): refused here, before any phase; `--plan` only reports it
    synthetic_countries = {
        c for c in countries if countries_config.get(c, {}).get("synthetic_fixture_root")
    }
    refusal = real_run_refusal(
        countries, target_phases, rerun_phases, synthetic_countries, args.real_run
    )
    if refusal and not args.plan:
        logger.error("%s", refusal)
        return 1

    parameter_audit = audit_parameters(
        parameters, technologies, countries, settings.run.technologies
    )
    for finding in parameter_audit.warnings:
        logger.warning("parameter contract: %s", finding)
    if args.production:
        try:
            enforce_production(parameter_audit)
        except ProductionRunError as exc:
            logger.error("%s", exc)
            return 1
    else:
        for finding in parameter_audit.errors:
            logger.warning("parameter contract (blocks a production run): %s", finding)

    methodology_version = _read_methodology_version(METHODOLOGY_MD)
    git_commit = compute_git_commit(REPO_ROOT)
    dirty = compute_dirty(REPO_ROOT)
    run_id = compute_run_id(
        _resolved_config_json(settings, parameters, args.scale), methodology_version, git_commit
    )

    if args.plan:
        # what the invocation would do, per country, without running a phase or writing a manifest (the log file is not opened either)
        for country_code in countries:
            try:
                with use_scale(args.scale):
                    orchestrator = Orchestrator(
                        outputs_dir=outputs_dir(),
                        country_code=country_code,
                        country_params=parameters.countries.get(country_code),
                        target_phases=target_phases,
                        rerun_phases=rerun_phases,
                        run_id=run_id,
                        methodology_version=methodology_version,
                        dirty=dirty,
                        revalidate_phases=revalidate_phases,
                    )
                    entries = orchestrator.plan(
                        _country_phase_specs(
                            country_code,
                            parameters.countries.get(country_code),
                            settings.geospatial.resolutions,
                            settings.geospatial.distance_cap_km,
                            audit_config,
                            tuple(settings.run.technologies),
                            args.production,
                            settings.figures,
                            settings.memory.max_batch_gb,
                            settings.wind_cf_integral,
                        )
                    )
            except Exception as exc:  # noqa: BLE001 - the plan reports why it cannot be made and ends
                logger.error("plan of %s not made: %s", country_code, exc)
                return 1
            print_plan(country_code, entries, target_phases, rerun_phases, args.scale, refusal)
        return 0

    for country_code in countries:
        shortfall = cold_start_shortfall(country_code, target_phases, interim)
        if shortfall:
            logger.error("%s", shortfall)
            return EXIT_NOT_STARTED

    invocation_id = new_invocation_id()
    provenance = _round_provenance(settings, invocation_id, countries, run_id, git_commit, methodology_version, dirty)
    # recorded in the manifest entry of every phase this invocation executes; a resumed phase keeps its own
    EXECUTION_SETTINGS.clear()
    EXECUTION_SETTINGS.update({key: str(value) for key, value in {"invocation_id": invocation_id, **provenance["memory"]}.items() if key in MEMORY_KEYS})
    if any(c not in synthetic_countries for c in countries):
        # an earlier declaration must not outlive this invocation, also if it is interrupted
        write_round(outputs_dir(), ["an invocation started and has not declared its result"], provenance)

    all_ok = True
    statuses: dict[str, dict[str, str]] = {}
    manifests: dict[str, RunManifest] = {}
    refused: set[str] = set()  # countries the input gate refused: nothing of theirs is published
    table_rows: list[dict] = []
    potential_maps_done = False
    for country_code in countries:
        ok, orchestrator, results = _run_or_refuse(
            country_code,
            target_phases,
            rerun_phases,
            settings.geospatial.resolutions,
            settings.geospatial.distance_cap_km,
            audit_config,
            run_id,
            dirty,
            revalidate_phases,
            tuple(settings.run.technologies),
            args.production,
            settings.figures,
            settings.memory.max_batch_gb,
            args.scale,
            settings.wind_cf_integral,
            args.official or args.real_run,
        )
        all_ok = all_ok and ok
        if orchestrator is None:
            refused.add(country_code)
        else:
            statuses[country_code] = {name: result.status for name, result in results.items()}
            if getattr(orchestrator, "manifest", None) is not None:
                manifests[country_code] = orchestrator.manifest
        potential_maps_done = potential_maps_done or (
            "potential_maps" in results and results["potential_maps"].status == "success"
        )
        for phase_name, result in results.items():
            elapsed_s = (
                datetime.fromisoformat(result.finished_at)
                - datetime.fromisoformat(result.started_at)
            ).total_seconds()
            artifact_count = sum(
                1 for entry in orchestrator.manifest.artifacts.values() if entry.phase == phase_name
            )
            table_rows.append(
                {
                    "country": country_code,
                    "phase": phase_name,
                    "status": result.status,
                    "elapsed_s": elapsed_s,
                    "peak_rss_mb": result.peak_rss_mb,
                    "artifact_count": artifact_count,
                }
            )

    if args.publish_reference:
        store = reference_store_for(DEFERRED_CHECKS_YAML, data_root())
        for country_code in (c for c in countries if c not in refused):
            published = manifest_path(country_code, scale=DEFAULT_SCALE, outputs=outputs_dir())
            try:
                manifest = RunManifest.model_validate_json(published.read_text(encoding="utf-8"))
                run_dir, gate = publish_with_gate(
                    manifest,
                    published,
                    store,
                    DEFERRED_CHECKS_YAML,
                    data_root(),
                    note=f"--publish-reference of the run {run_id}",
                )
                logger.info(
                    "reference kept for %s at %s; verdicts %s",
                    country_code,
                    run_dir,
                    gate.verdicts(),
                )
            except (PublicationRefused, ValueError, OSError) as exc:
                logger.error("the reference of %s was NOT published: %s", country_code, exc)
                all_ok = False

    # One table, phase x status x elapsed time x artifact count per
    # country, plus the run id — COMMAND ADJ-7 action 6. Logged (not
    # print()ed) so it lands in both the console and the run's log file.
    logger.info("Run summary:\n%s", render_run_table(table_rows, run_id))

    all_ok = _draw_country_comparisons(potential_maps_done, settings, args.scale, countries, countries_config, default_countries) and all_ok

    if any(c not in synthetic_countries for c in countries):
        _declare_official_round(args, settings, statuses, manifests, not all_ok or bool(refused), provenance)

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
