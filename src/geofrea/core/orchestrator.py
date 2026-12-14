"""Single orchestration mechanism for all GeoFREA pipeline phases.

Design summary (rebuilt 2026-09-21 for METHODOLOGY A-01, A-02, A-03,
A-09 — see docs/phases/core.md D-core-001):
    - Every phase declares `requires`/`produces` artifact keys. The
      orchestrator validates the resulting graph before running
      anything (missing producer, cycle, duplicate producer) and
      determines execution order by topological sort, not by list
      position.
    - Each phase registers its own output artifacts via
      `PhaseContext.register_artifact()`. After a phase runs, the
      registered keys must exactly match its declared `produces`.
    - The manifest (outputs/<country_code>/manifest.json) records both
      per-phase outcomes and a per-artifact registry (path, sha256,
      size, mtime, schema_version, producing phase, run_id). A phase
      resumed from the manifest has its artifacts' integrity checked
      (size/mtime/hash) before being trusted — a mismatch raises
      ArtifactIntegrityError rather than silently recomputing.
    - A phase failure marks only that phase and its transitive
      dependents as not attempted (status "skipped_upstream_failed");
      independent branches still run.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from geofrea.core.atomic_io import replace_durable
from geofrea.core.content_hash import content_hash, content_hash_like
from geofrea.core.memory_cap import phase_cap
from geofrea.core.paths import StoredPath, to_stored_path
from geofrea.core.peak_memory import PhasePeak
from geofrea.core.phase_registry import phase_label
from geofrea.core.scale import manifest_file_name
from geofrea.core.schemas import CountryParams

logger = logging.getLogger("geofrea.core.orchestrator")

T = TypeVar("T", bound=BaseModel)

PhaseStatus = Literal["success", "failed", "skipped_upstream_failed", "stale_upstream"]

_HASH_CHUNK_SIZE = 8 * 1024 * 1024
_LARGE_FILE_LOG_THRESHOLD_BYTES = 500 * 1024 * 1024
_MANIFEST_SCHEMA_VERSION = "2.14"
# 2.14 (COMMAND 208A, A-02): every PhaseManifestEntry also carries `code_rebaselines`, the proofs under which its `code_fingerprint` was rewritten without
# running the phase again (`core.code_rebaseline`): the change only took modules out of the hashed set, none of them is reachable by the import graph from
# the entry point of the phase, and every module the phase does reach has the same normalised-AST hash in the commit in force on the date of the run as in
# the new tree. Only `scripts/maintenance/rebaseline_code_fingerprint.py` writes it; the orchestrator never does. Entries written before 2.14 have an empty list.
# 2.13 (COMMAND 155B, DEC-081 item g): the manifest also carries `preregistration`, written when F6 or F7 runs on real data: `digest_live`, the digest of the
# pre-registered subset of the configuration for the country, and `digest_tag`, the digest of the same subset in the message of the annotated tag
# `prereg-v2` (`core.preregistration`). The phase is refused, and nothing is recorded, when the tag is absent or the two differ. Manifests written
# before 2.13 have None. It is outside every fingerprint.
# 2.12 (COMMAND 134, A-02, OQ-084): the manifest also carries `hash_restamps`, the proofs under which the recorded content hash of an artifact was changed from
# the kind `parquet:` to `parquet2:` without running the phase again (`scripts/maintenance/restamp_parquet2.py`): the file on disk is the registered one (its byte hash
# is the recorded one), its value equals that of the file of a reference copy, and the new hash is of the current file. Only that script writes it; the
# orchestrator never does. Manifests written before 2.12 have an empty list. It is outside every fingerprint.
# 2.11 (COMMAND 131, A-02, OQ-068, L-067): every PhaseManifestEntry also records `memory_cap_mb`, the cap the phase ran under, and `peak_over_cap`,
# the excess of its peak over that cap in MB (None when the peak is within it): the cap is per phase (`core.memory_cap`, `config/memory_budget.json`
# `phase_caps`) and a phase may go up to 25 % above it while the free memory covers the excess and a reserve. Entries written before 2.11 have
# neither (None). Both are outside every fingerprint.
# 2.10 (COMMAND 128, A-02, OQ-084): every PhaseManifestEntry written from now on records `environment`: the versions of Python, pyarrow, pandas,
# numpy, geopandas, rasterio and pyproj the process ran under (`runtime_environment`). It is outside every fingerprint: it never makes a phase run
# again, it only says under which libraries the files of the entry were written. Entries written before 2.10 have an empty mapping.
# 2.9 (COMMAND 127, A-02, defect 1): every PhaseManifestEntry also carries `config_rebaselines`, the proofs under which its `config_fingerprint` was
# rewritten without running the phase again (`core.config_rebaseline`): the scope of the phase gained keys it already read, the values of those keys
# are the same now as in the commit in force on the date of each execution, and the new fingerprint is recorded with that proof. Only the script
# `scripts/maintenance/rebaseline_config_fingerprint.py` writes it; the orchestrator never does. Entries written before 2.9 have an empty list.
# 2.8 (COMMAND 75, A-02, R73-03): every PhaseManifestEntry also records the cold figures of the phase, `cold_wall_s`, `cold_cpu_s`,
# `cold_peak_rss_mb`, `cold_started_at` and `cold_code_fingerprint`: the slowest execution of the phase under its current code. A run that
# finds its caches current replaces `wall_s` (the last execution) and leaves the cold figures; a change of the code starts them again.
# Entries written before 2.8 have None: the first execution under 2.8 starts them.
# 2.7 (COMMAND 73, A-02): every PhaseManifestEntry records `peak_rss_mb`, the peak resident memory of the process during the phase
# (`core.peak_memory`), and the files of F2b (`siting/<layer>`) and F3 (`eligibility/<file>`) are registered one by one, each with its
# canonical content hash, as the other phases already do. Entries written before 2.7 have no peak (None).
# 2.6 (COMMAND 58, A-02): every successful PhaseManifestEntry records `code_fingerprint` (`core.code_fingerprint`: the normalised source of the
# modules the phase runs), and a phase is executed again when it differs from the current one; every ArtifactEntry records
# `content_sha256` (`core.content_hash`: the data of the artifact without file metadata), and a consumer is marked stale only when that hash
# changed, not the hash of the bytes. Entries written before 2.6 have None: the code fingerprint is recorded at the next resume (with a
# warning), and the content hash is compared with the byte hash until a rerun records it.
# 2.5 (D-core-041, A-02): every successful PhaseManifestEntry records `config_fingerprint`, the hash of the configuration the phase
# read (`core.config_fingerprint`); a phase is resumed only while its current fingerprint equals the recorded one (None for entries
# written before 2.5: resumed once, with a warning, and the current fingerprint is recorded).
# 2.4 (METHODOLOGY 14.0.0, A-02): every PhaseManifestEntry records, besides its time stamps, the wall-clock time and the CPU time of the process
# for the phase (`wall_s`, `cpu_s`, None for entries written before 2.4), so that a phase whose wall time is far above its CPU time is visible.
# 2.3 (METHODOLOGY 7.0.0, A-02): every PhaseManifestEntry records the METHODOLOGY version it ran under
# (`methodology_version`, None for entries written before 2.3).
# 2.1 and 2.2 manifests are readable without migration: PhaseManifestEntry's new
# fields (invalidated_by, invalidated_in_run, methodology_version) default to None, so old
# JSON missing them still validates. _load_manifest() normalizes the
# on-disk tag to _MANIFEST_SCHEMA_VERSION in memory before validating
# (RunManifest's schema_version is a Literal of _MANIFEST_SCHEMA_VERSION)
# rather than running a migration step. Versions before 2.1 still raise LegacyManifestError.
_READABLE_MANIFEST_SCHEMA_VERSIONS = frozenset(
    {"2.1", "2.2", "2.3", "2.4", "2.5", "2.6", "2.7", "2.8", "2.9", "2.10", "2.11", "2.12", "2.13", _MANIFEST_SCHEMA_VERSION}
)


ENVIRONMENT_PACKAGES = ("pyarrow", "pandas", "numpy", "geopandas", "rasterio", "pyproj")


@lru_cache(maxsize=1)
def _environment() -> tuple[tuple[str, str], ...]:
    import platform
    from importlib import metadata

    versions = [("python", platform.python_version())]
    for name in ENVIRONMENT_PACKAGES:
        try:
            versions.append((name, metadata.version(name)))
        except metadata.PackageNotFoundError:
            versions.append((name, "not installed"))
    return tuple(versions)


def runtime_environment() -> dict[str, str]:
    """The versions of Python and of the libraries that decide the bytes and the values of the files a phase writes (OQ-084)."""
    return dict(_environment())


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class MissingProducerError(RuntimeError):
    """A PhaseSpec requires an artifact key no registered phase produces."""


class DependencyCycleError(RuntimeError):
    """The declared requires/produces graph contains a cycle."""


class DuplicateProducerError(RuntimeError):
    """Two PhaseSpecs declare the same artifact key in `produces`."""


class UndeclaredArtifactMissingError(RuntimeError):
    """A phase's run() did not register an artifact listed in its `produces`."""


class UnexpectedArtifactError(RuntimeError):
    """A phase's run() registered an artifact key not listed in its `produces`."""


class LegacyManifestError(RuntimeError):
    """An on-disk manifest predates schema_version 2.0; no migration exists.

    Delete the manifest and rerun the pipeline for this country instead.
    """


class ArtifactIntegrityError(RuntimeError):
    """A resumed artifact's file is missing or no longer matches its recorded hash."""


class CountryParamsRequiredError(RuntimeError):
    """A phase needs this country's parameters.json entry, but none exists.

    Raised at the point of use (PhaseContext.require_country_params), not
    at orchestrator/main.py setup: data_acquisition and grid_alignment
    read no CountryParams field and run fine for a country present only
    in countries.yaml; a phase that reads a CountryParams field
    (for example technologies.<tech>) needs an entry and fails loud here, naming the country and the field, instead
    of every country needing full economic parameters before F1 can run.
    """

    def __init__(self, country_code: str, field: str) -> None:
        super().__init__(
            f"{country_code!r} has no entry in parameters.json's 'countries' "
            f"block, required for {field!r}. Add one (see CountryParams in "
            "core/schemas.py) before running a phase that reads it."
        )
        self.country_code = country_code
        self.field = field


class StaleManifestOutputSchemaError(RuntimeError):
    """A resumed phase's recorded output no longer validates against its current schema.

    Distinct from StaleManifestEntryError (which catches a produces-key
    or schema_version mismatch before ever touching the recorded JSON):
    this fires when the *content* of `existing.output` itself has
    drifted from `spec.output_model` in a way neither of those checks
    covers — a field removed from the model without a `schema_version`
    bump on its artifact (e.g. `grid_alignment`'s retired `seismic`
    field, S-08/F6-2 — see docs/phases/F2a_grid_alignment.md). Without
    this, resuming raises a bare pydantic.ValidationError naming the
    field but not the manifest, the phase, or the fix. G-3 owns
    migrating `grid_alignment`'s on-disk manifests properly; until then,
    `rerun_phases` naming the affected phase is the way past this.
    """

    def __init__(self, spec_name: str, manifest_path: Path, original: Exception) -> None:
        super().__init__(
            f"Manifest {manifest_path} has a recorded output for phase "
            f"{spec_name!r} that no longer validates against its current "
            f"output schema: {original}. Name {spec_name!r} in "
            "rerun_phases to discard the stale entry and recompute it "
            "instead of resuming."
        )
        self.spec_name = spec_name
        self.manifest_path = manifest_path
        self.original = original


class StaleManifestEntryError(RuntimeError):
    """A phase's successful manifest entry no longer matches its current PhaseSpec.

    Raised on resume when either:
      - the artifact keys recorded for this phase (manifest.artifacts
        entries with `phase == spec.name`) no longer equal exactly
        `spec.produces` (a produces contract change since the entry was
        written — e.g. E4's per-raster grid_alignment keys landing on
        top of an older single-summary entry); or
      - a recorded artifact's `schema_version` no longer matches what
        `spec.produces_schema_versions` now declares for that key.

    Not auto-recovered: the fix is naming this phase (or a phase that
    transitively requires it) in `rerun_phases`, which discards the
    stale entry and reruns it — see RunConfig.rerun_phases.
    """


def _same_content(old: ArtifactEntry, new: ArtifactEntry) -> bool:
    """Whether two registrations of an artifact hold the same content: by canonical content hash, by the hash of the bytes when the old entry has none."""
    if old.content_sha256 is not None and new.content_sha256 is not None:
        return old.content_sha256 == new.content_sha256
    return old.sha256 == new.sha256


def _sha256_file(path: Path) -> str:
    """Hash a file in fixed-size blocks, logging progress for large files."""
    size = path.stat().st_size
    log_progress = size > _LARGE_FILE_LOG_THRESHOLD_BYTES
    digest = hashlib.sha256()
    read_bytes = 0
    with path.open("rb") as f:
        while chunk := f.read(_HASH_CHUNK_SIZE):
            digest.update(chunk)
            read_bytes += len(chunk)
            if log_progress:
                logger.info("Hashing %s: %d/%d bytes", path, read_bytes, size)
    return digest.hexdigest()


def compute_git_commit(repo_root: Path) -> str:
    """Return `git rev-parse HEAD` for repo_root."""
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def compute_dirty(repo_root: Path) -> bool:
    """True if `git status --porcelain` reports changes under src/ or config/."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "src/", "config/"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return bool(result.stdout.strip())


def compute_run_id(resolved_config: str, methodology_version: str, git_commit: str) -> str:
    """sha256 of the resolved configuration, METHODOLOGY version, and git commit."""
    digest = hashlib.sha256()
    digest.update(resolved_config.encode("utf-8"))
    digest.update(b"\0")
    digest.update(methodology_version.encode("utf-8"))
    digest.update(b"\0")
    digest.update(git_commit.encode("utf-8"))
    return digest.hexdigest()


class PhaseResult(BaseModel, Generic[T]):
    """The outcome of executing (or resuming, or skipping) a single phase.

    Args:
        phase: Phase name, matching a PhaseSpec.name.
        status: "success", "failed", or "skipped_upstream_failed" (a
            transitive dependent of a failed phase, never attempted).
        output: The phase's own Pydantic output model instance, or None
            if status is not "success".
        error: str(exception) if status is "failed"; a message naming
            the failed upstream phase if "skipped_upstream_failed";
            None if "success".
        started_at: ISO-8601 UTC timestamp.
        finished_at: ISO-8601 UTC timestamp.
        wall_s: Wall-clock seconds of the execution (None for a phase that was resumed or not attempted).
        cpu_s: CPU seconds of the process during the execution (None as `wall_s`).
        peak_rss_mb: Peak resident memory of the process during the execution, MB (None as `wall_s`; `core.peak_memory`).
        memory_cap_mb: The memory cap the phase ran under, MB (`core.memory_cap`); None when no cap was applied (the run was not started by `main.py`).
        peak_over_cap: Excess of `peak_rss_mb` over `memory_cap_mb`, MB; None when the peak is within the cap.
    """

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    phase: str
    status: PhaseStatus
    output: T | None
    error: str | None
    started_at: str
    finished_at: str
    wall_s: float | None = None
    cpu_s: float | None = None
    peak_rss_mb: float | None = None
    memory_cap_mb: float | None = None
    peak_over_cap: float | None = None


class ConfigRebaselineExecution(BaseModel):
    """One execution date of a phase and the commit in force on it (`core.config_rebaseline`)."""

    model_config = ConfigDict(extra="forbid")

    label: str  # "started_at" or "cold_started_at"
    date: str
    commit: str


class ConfigRebaselineKey(BaseModel):
    """A key the scope gained: its value in the commit of each execution and now (JSON text, so a value of any type is kept as it was read)."""

    model_config = ConfigDict(extra="forbid")

    file: str
    selector: str
    value_now: str
    value_at: dict[str, str]  # execution label -> value in the commit of that execution


class ConfigRebaseline(BaseModel):
    """The proof under which a `config_fingerprint` was rewritten without running the phase again."""

    model_config = ConfigDict(extra="forbid")

    change_id: str  # the entry of `core.config_rebaseline.SCOPE_CHANGES`
    rebaselined_at: str
    previous_fingerprint: str
    new_fingerprint: str
    executions: list[ConfigRebaselineExecution]
    keys: list[ConfigRebaselineKey]
    old_scope_fingerprint_now: str  # the fingerprint of the old scope on the current files: equal to `previous_fingerprint`
    manifest_dirty: bool  # the manifest said its run had a dirty working tree: the commit is then the reference, not a certainty
    proof_sha256: str  # SHA-256 of the canonical JSON of every field above


class CodeRebaseline(BaseModel):
    """The proof under which a `code_fingerprint` was rewritten without running the phase again (`core.code_rebaseline`)."""

    model_config = ConfigDict(extra="forbid")

    rebaselined_at: str
    entry_point: str  # "module:function" the import graph was followed from
    executions: list[ConfigRebaselineExecution]  # the execution dates of the entry and the commit in force on each
    new_commit: str  # HEAD of the tree the new fingerprint was computed on
    new_tree_dirty: bool  # that tree had uncommitted changes under src/ or config/
    previous_fingerprint: str
    new_fingerprint: str
    previous_roots: list[str]
    new_roots: list[str]
    removed_modules: list[str]  # in the hashed set before, not after: none of them reachable from the entry point
    reachable_modules: int
    reachable_sha256: str  # SHA-256 of the lines `module:ast digest` of the reachable set (equal before and after)
    cold_updated: bool  # `cold_code_fingerprint` was equal to the previous fingerprint and followed it
    manifest_dirty: bool
    proof_sha256: str  # SHA-256 of the canonical JSON of every field above


class PhaseManifestEntry(BaseModel):
    """The on-disk (manifest.json) record of one phase's outcome.

    Args:
        consumed_run_ids: For a "success" entry, the run_id of every
            upstream artifact this phase's run() read (keyed by
            artifact key, i.e. one entry per key in this phase's
            PhaseSpec.requires that had a manifest artifact at the time
            it ran). Empty for "failed"/"skipped_upstream_failed"
            entries and for phases with no requires. Lineage only,
            never blocks a resume by itself — see Orchestrator.run()'s
            lineage-drift warning.
        invalidated_by: For a "stale_upstream" entry, the name of the
            phase whose rerun invalidated this one. None otherwise.
        invalidated_in_run: For a "stale_upstream" entry, the run_id of
            the run that performed the invalidating rerun. None
            otherwise.
        methodology_version: The METHODOLOGY version the phase ran (or
            failed, or was skipped) under (A-02). None only for entries
            written before manifest schema 2.3.
        config_fingerprint: For a "success" entry, the fingerprint of the
            configuration the phase read (`PhaseSpec.config_fingerprint` at
            the time it ran). A later run resumes the phase only if the
            current fingerprint is equal. None for entries written before
            manifest schema 2.5 and for phases whose spec declares none.
        code_fingerprint: For a "success" entry, the fingerprint of the source of the modules the phase runs
            (`PhaseSpec.code_fingerprint` at the time it ran); a phase whose recorded fingerprint differs from the current one is
            executed again. None for entries written before manifest schema 2.6 and for phases whose spec declares none.
        peak_rss_mb: Peak resident memory of the process while the phase ran, MB (`core.peak_memory`). None for entries written before
            manifest schema 2.7 and for a phase that was resumed, not executed.
        cold_wall_s, cold_cpu_s, cold_peak_rss_mb, cold_started_at, cold_code_fingerprint: the slowest execution of the phase under the code
            `cold_code_fingerprint` (R73-03): the cold run when one happened under that code, else the slowest run there was. `wall_s` and
            the others above are those of the last execution, which is a short one when every cache was current. None for entries
            written before manifest schema 2.8 and for a phase that never ran under its fingerprint.
    """

    model_config = ConfigDict(extra="forbid")

    phase: str
    status: PhaseStatus
    output: dict[str, Any] | None
    error: str | None
    started_at: str
    finished_at: str
    consumed_run_ids: dict[str, str] = {}
    invalidated_by: str | None = None
    invalidated_in_run: str | None = None
    methodology_version: str | None = None
    wall_s: float | None = None
    cpu_s: float | None = None
    config_fingerprint: str | None = None
    code_fingerprint: str | None = None
    peak_rss_mb: float | None = None
    memory_cap_mb: float | None = None
    peak_over_cap: float | None = None
    cold_wall_s: float | None = None
    cold_cpu_s: float | None = None
    cold_peak_rss_mb: float | None = None
    cold_started_at: str | None = None
    cold_code_fingerprint: str | None = None
    config_rebaselines: list[ConfigRebaseline] = []
    code_rebaselines: list[CodeRebaseline] = []
    environment: dict[str, str] = {}


COLD_FIELDS = (
    "cold_wall_s",
    "cold_cpu_s",
    "cold_peak_rss_mb",
    "cold_started_at",
    "cold_code_fingerprint",
)


def carry_cold(previous: PhaseManifestEntry | None) -> dict[str, Any]:
    """The cold figures of `previous`, to keep them in an entry that replaces it without executing the phase (failed, skipped)."""
    return {} if previous is None else {name: getattr(previous, name) for name in COLD_FIELDS}


def cold_figures(
    previous: PhaseManifestEntry | None, result: PhaseResult, code_fingerprint: str | None
) -> dict[str, Any]:
    """The cold figures after the execution `result` of a phase whose current code is `code_fingerprint` (R73-03).

    The slowest execution under the same code: a run that found every cache current is shorter than the cold one and does not replace it;
    a change of the code makes the figures of the earlier code no longer describe the phase, so the new execution starts them. An
    entry of manifest 2.7 or earlier has no cold figures; its last execution is the candidate when its code is the current one.
    """
    this = {
        "cold_wall_s": result.wall_s,
        "cold_cpu_s": result.cpu_s,
        "cold_peak_rss_mb": result.peak_rss_mb,
        "cold_started_at": result.started_at,
        "cold_code_fingerprint": code_fingerprint,
    }
    if previous is None or result.wall_s is None:
        return this
    if previous.cold_wall_s is not None and previous.cold_code_fingerprint == code_fingerprint:
        before = {name: getattr(previous, name) for name in COLD_FIELDS}
    elif previous.status == "success" and previous.wall_s is not None and previous.code_fingerprint == code_fingerprint:
        before = {
            "cold_wall_s": previous.wall_s,
            "cold_cpu_s": previous.cpu_s,
            "cold_peak_rss_mb": previous.peak_rss_mb,
            "cold_started_at": previous.started_at,
            "cold_code_fingerprint": code_fingerprint,
        }
    else:
        return this
    return before if before["cold_wall_s"] >= result.wall_s else this


class ArtifactEntry(BaseModel):
    """The on-disk (manifest.json) record of one registered artifact.

    Args:
        key: Artifact key, matching an entry in some PhaseSpec.produces.
        path: StoredPath of the artifact (root + relative posix-style path).
            Resolves to an absolute Path at read time via StoredPath.resolve().
        sha256: Hash of the bytes of the file, computed at registration and
            reused on a later registration at the same path when size_bytes
            and mtime_ns are unchanged. It guards the integrity of the file.
        content_sha256: Canonical content hash (`core.content_hash`): the data
            without file metadata. Staleness of consumers follows it. None for
            entries written before manifest schema 2.6.
        size_bytes: File size at hash time.
        mtime_ns: File modification time (nanoseconds) at hash time.
        schema_version: Schema version of the artifact's content.
        phase: Name of the phase that produced this artifact.
        run_id: run_id of the run that produced this artifact.
    """

    model_config = ConfigDict(extra="forbid")

    key: str
    path: StoredPath
    sha256: str
    size_bytes: int
    mtime_ns: int
    schema_version: str
    phase: str
    run_id: str
    content_sha256: str | None = None


class HashRestamp(BaseModel):
    """The proof under which the content hash of an artifact was rewritten from `parquet:` to `parquet2:` without running its phase again."""

    model_config = ConfigDict(extra="forbid")

    artifact_key: str
    restamped_at: str
    previous_content_sha256: str  # kind `parquet:`, as it was recorded: it equals the hash of the file today (the file is the registered one)
    new_content_sha256: str  # kind `parquet2:`, of the file today
    file_sha256: str  # SHA-256 of the bytes of the file, equal to the one recorded in the artifact entry
    reference_copy: str  # the file the value was compared with (relative to the data root)
    reference_copy_sha256: str
    compared: str  # "value": every column equal row by row, the Arrow type ignored
    n_rows: int
    n_columns: int
    proof_sha256: str  # SHA-256 of the canonical JSON of every field above


class Preregistration(BaseModel):
    """The two digests of the pre-registered subset that a run of a decision phase on real data compared (`core.preregistration`)."""

    model_config = ConfigDict(extra="forbid")

    digest_live: str  # the subset of the configuration the run read, for this country
    digest_tag: str | None  # the digest of the same country in the message of the tag `prereg-v2`


class RunManifest(BaseModel):
    """Root schema for manifest.json (GEOFREA_DATA_DIR/outputs/<country_code>/).

    schema_version "2.2" (since R-1): PhaseStatus gained "stale_upstream"
    and PhaseManifestEntry gained invalidated_by/invalidated_in_run (see
    docs/phases/core.md's rerun_phases decision). "2.1" manifests on disk
    are read and normalized in place (see _READABLE_MANIFEST_SCHEMA_VERSIONS)
    since the new fields are optional and default to None — no migration
    step exists or is needed. Schema "2.0" (deprecated): used absolute
    Windows paths. Earlier schemas have no version key at all and are
    treated as unreadable (LegacyManifestError) — delete and rerun.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["2.14"] = _MANIFEST_SCHEMA_VERSION
    run_id: str
    dirty: bool
    country_code: str
    phases: dict[str, PhaseManifestEntry] = {}
    artifacts: dict[str, ArtifactEntry] = {}
    seeds: dict[
        str, int
    ] = {}  # random seeds of the run by name (A-12); recorded with `Orchestrator.record_seed`
    hash_restamps: list[HashRestamp] = []  # 2.12: the proofs of the hashes moved from `parquet:` to `parquet2:` (`scripts/maintenance/restamp_parquet2.py`)
    preregistration: Preregistration | None = None  # 2.13: the digests compared by the last run of a decision phase on real data


@dataclass(frozen=True)
class PhaseContext:
    """Read-only inputs shared by every phase, plus the artifact-registration sink.

    Args:
        country_code: ISO-3166-alpha-3 code being processed.
        country_params: This country's validated CountryParams, or None
            if it has no entry in parameters.json's 'countries' block
            (countries.yaml alone is enough for data_acquisition and
            grid_alignment). A phase that needs a field calls
            require_country_params() rather than reading this directly.
        outputs_dir: Root outputs directory for the whole run.
        prior_results: Read-only mapping of phase name -> PhaseResult for
            every phase already completed (resumed or freshly run) in
            this orchestrator invocation.
        _artifact_sink: Mutable dict a running phase's `register_artifact`
            calls append to. Populated fresh by the orchestrator before
            each phase's `run()` is invoked; not meant to be constructed
            by callers directly (defaults to an empty dict so existing
            call sites that build PhaseContext by hand still work).
    """

    country_code: str
    country_params: CountryParams | None
    outputs_dir: Path
    prior_results: Mapping[str, PhaseResult[Any]]
    _artifact_sink: dict[str, tuple[Path, str]] = field(default_factory=dict)

    def require_country_params(self, field: str) -> CountryParams:
        """Return country_params, or raise CountryParamsRequiredError naming `field`.

        Args:
            field: Human-readable name of the CountryParams field the
                caller is about to read (e.g. "technologies.solar") — included in the error so the failure names
                exactly what's missing, not just that something is.
        """
        if self.country_params is None:
            raise CountryParamsRequiredError(self.country_code, field)
        return self.country_params

    def register_artifact(self, key: str, path: Path, schema_version: str) -> None:
        """Record that the currently running phase produced `path` under `key`.

        Args:
            key: Artifact key; must be one of the running phase's
                declared `produces` (enforced by the orchestrator after
                `run()` returns, not here).
            path: Filesystem path of the artifact. Must exist by the
                time the phase's `run()` returns.
            schema_version: Schema version of the artifact's content.
        """
        self._artifact_sink[key] = (Path(path), schema_version)


@dataclass(frozen=True)
class PhaseSpec:
    """One phase's registration: its name, dependency contract, output contract, and entry point.

    Args:
        name: Phase name.
        output_model: The Pydantic model type this phase's `run` returns.
        run: Zero-argument-besides-context callable. Phase-specific raw
            inputs must already be bound into this callable by whoever
            builds the PhaseSpec.
        requires: Artifact keys this phase reads, produced by some other
            registered PhaseSpec.
        produces: Artifact keys this phase's `run` must register via
            `PhaseContext.register_artifact`, exactly.
        optional_produces: Artifact keys `run` may register or not, depending on the data it reads (the
            common-ensemble tables exist only where a member lacks a cell). They are hashed and verified like the others when registered.
        produces_schema_versions: Optional expected schema_version per
            produces key. A key absent here is not schema-version-
            checked on resume (only its presence in produces is).
            Populated by callers who want a schema bump on an artifact's
            content to invalidate old manifest entries — see
            StaleManifestEntryError.
        summarize: Optional callable, `output -> str`, producing the
            short result line logged on a fresh (non-resumed) success
            (COMMAND ADJ-7 action 3) — e.g. F1's layer counts by status,
            F1b's audited/not_audited counts, F2a's raster dimensions
            and grid origin. A phase with no `summarize` logs completion
            with elapsed time and artifacts only, no phase-specific line.
        config_fingerprint: Hash of the configuration the phase reads
            (`core.config_fingerprint.config_fingerprint`). Recorded in the
            manifest when the phase succeeds; a phase whose recorded
            fingerprint differs from this one is executed again instead
            of resumed. None: the phase is not checked against the
            configuration (a spec built without a country).
        code_fingerprint: Hash of the normalised source of the modules the phase runs
            (`core.code_fingerprint.code_fingerprint`), recorded and checked like `config_fingerprint`. None: the phase is not
            checked against its code.
        preregistered: A decision phase (the new F7, M1, M2, M3). On a real country it is refused until the annotated tag `prereg-v2` exists
            and the pre-registered subset equals the one in it (`core.preregistration`); the orchestrator calls its `preregistration_guard`
            before the phase runs. A synthetic country is ignored. The phases F1 to F6 are never preregistered.
        input_gate: Verifies the content of the raw files the phase consumed; it raises when one is absent or altered. Called when the phase
            is about to be resumed or revalidated: a resume holds only after it passes. An executed phase verifies in its own build, so each
            file is read once per run. None: the phase reads no raw file with a recorded hash.
        execute_gate: The check before the phase executes. It is not `input_gate`: a phase that verifies what it reads while it runs (the F4
            build) is not read twice, and the phase that fetches raw files accepts the absence of the files it is about to write.
        output_gate: The check after the phase ran and before its consumers start: the raw files it fetched must be the pinned ones.
    """

    name: str
    output_model: type[BaseModel]
    run: Callable[[PhaseContext], BaseModel]
    requires: frozenset[str] = frozenset()
    produces: frozenset[str] = frozenset()
    optional_produces: frozenset[str] = frozenset()
    produces_schema_versions: Mapping[str, str] = field(default_factory=dict)
    summarize: Callable[[BaseModel], str] | None = None
    config_fingerprint: str | None = None
    code_fingerprint: str | None = None
    preregistered: bool = False
    input_gate: Callable[[], object] | None = None
    execute_gate: Callable[[], object] | None = None
    output_gate: Callable[[], object] | None = None


def _validate_and_order(phase_specs: Sequence[PhaseSpec]) -> list[PhaseSpec]:
    """Validate the requires/produces graph and return phases in topological order.

    Ties are broken by phase name, so a shuffled `phase_specs` input
    always yields the same order.

    Raises:
        DuplicateProducerError: Two specs declare the same produces key.
        MissingProducerError: A requires key has no producer among
            phase_specs.
        DependencyCycleError: The dependency graph has a cycle.

    Implements: A-01.
    """
    by_name = {spec.name: spec for spec in phase_specs}

    producer_of: dict[str, str] = {}
    for spec in phase_specs:
        for key in spec.produces:
            if key in producer_of:
                raise DuplicateProducerError(
                    f"Artifact key '{key}' is produced by both "
                    f"'{producer_of[key]}' and '{spec.name}'."
                )
            producer_of[key] = spec.name

    deps: dict[str, set[str]] = {}
    for spec in phase_specs:
        dep_names: set[str] = set()
        for key in spec.requires:
            if key not in producer_of:
                raise MissingProducerError(
                    f"Phase '{spec.name}' requires artifact key '{key}', "
                    "which no registered phase produces."
                )
            dep_names.add(producer_of[key])
        deps[spec.name] = dep_names

    consumers: dict[str, list[str]] = {name: [] for name in by_name}
    in_degree: dict[str, int] = {}
    for name, dep_names in deps.items():
        in_degree[name] = len(dep_names)
        for dep_name in dep_names:
            consumers[dep_name].append(name)

    import heapq

    ready = [name for name, degree in in_degree.items() if degree == 0]
    heapq.heapify(ready)
    order: list[str] = []
    remaining = dict(in_degree)

    while ready:
        name = heapq.heappop(ready)
        order.append(name)
        for consumer in sorted(consumers[name]):
            remaining[consumer] -= 1
            if remaining[consumer] == 0:
                heapq.heappush(ready, consumer)

    if len(order) != len(by_name):
        cyclic = sorted(set(by_name) - set(order))
        raise DependencyCycleError(f"Cycle detected among phases: {cyclic}")

    return [by_name[name] for name in order]


def phase_graph(phase_specs: Sequence[PhaseSpec]) -> dict[str, tuple[str, ...]]:
    """The phases and, for each, the phases that produce what it requires (sorted), after the same validation as a run (T-M1).

    Raises:
        DuplicateProducerError, MissingProducerError, DependencyCycleError: as `_validate_and_order`.
    """
    ordered = _validate_and_order(phase_specs)
    producer_of = {key: spec.name for spec in ordered for key in spec.produces}
    return {
        spec.name: tuple(sorted({producer_of[key] for key in spec.requires} - {spec.name}))
        for spec in ordered
    }


def _transitive_closure(start: set[str], edges: Mapping[str, set[str]]) -> set[str]:
    """Follow `edges` (name -> set of related names) from `start`, including it."""
    seen = set(start)
    stack = list(start)
    while stack:
        name = stack.pop()
        for neighbor in edges.get(name, ()):
            if neighbor not in seen:
                seen.add(neighbor)
                stack.append(neighbor)
    return seen


@dataclass(frozen=True)
class PlanEntry:
    """One line of the plan of a run (`Orchestrator.plan`): what the run does with a phase, and why.

    Args:
        phase: Phase name.
        action: `execute`, `resume`, `refused` (the recorded entry no longer fits the spec) or `may_become_stale` (a downstream phase that
            `stale_upstream` marks if the content of an executing phase changes).
        reason: The motive, in one line.
    """

    phase: str
    action: str
    reason: str


@dataclass
class Orchestrator:
    """Executes a DAG of PhaseSpecs for one country, with manifest resumability.

    Args:
        outputs_dir: Root outputs directory (manifest lives at
            outputs_dir/country_code/manifest.json).
        country_code: ISO-3166-alpha-3 code being processed.
        country_params: This country's validated CountryParams, or None
            if it has no parameters.json entry (see PhaseContext).
        target_phases: Phase names the caller wants executed. The
            orchestrator also runs (or resumes) every phase these
            transitively require, to satisfy the graph.
        rerun_phases: Phase names to re-execute even if already recorded
            as successful — exactly these phases, never their
            dependents. Each name must be in the transitive closure of
            target_phases over `requires` (validated in run(), a
            MissingProducerError otherwise). After a named phase
            completes, every phase transitively downstream of it that
            currently holds a "success" manifest entry is marked
            "stale_upstream" instead of being re-executed here — derived
            from the manifest's own recorded lineage
            (`_mark_manifest_consumers_stale()`: each phase's
            `consumed_run_ids` keys against `self.manifest.artifacts`'
            producing phase), not from whichever `phase_specs` subset
            this particular call happens to receive, so the result does
            not depend on the rerun and its consumer being in the same
            `run()` invocation. A later run that needs a
            "stale_upstream" phase recomputes it automatically, whether
            or not it is named in that run's rerun_phases.
        run_id: This run's identifier (see compute_run_id).
        methodology_version: The METHODOLOGY version of this run, recorded in every phase entry (A-02).
        dirty: Whether the working tree has uncommitted changes under
            src/ or config/ (see compute_dirty).
        prune_unregistered: When True (the caller passes the complete registry, as main.py does), phase
            entries and artifacts of the manifest whose phase is not registered any more (a retired phase such
            as `suitability_criteria`, V16) are dropped at the start of the run. A caller that passes a subset
            of the registry leaves it False so entries of the other phases stay untouched.
        revalidate_phases: Phases whose `stale_upstream` entry is declared valid again (see `_revalidate`), for the
            case where their inputs did not change although the lineage says they were invalidated.
        deferred_check: An object with `after_phase(manifest, phase) -> str | None` (`core.deferred_check.DeferredCheck`), called after each phase that
            was executed (not resumed) and whose manifest entry is written. A message stops the run: the phases that follow are reported as
            `skipped_upstream_failed` in the results (their manifest entries are left as they were) and the message is logged as an error.
        preregistration_guard: A callable `phase -> Preregistration | None`, called before a phase with `preregistered=True` runs. It raises to refuse the
            phase (the phase then fails and its consumers are skipped); a `Preregistration` it returns is recorded in the manifest, None records nothing
            (a synthetic country). None, the default: no guard (the tests, and any caller that is not `main.py`).
    """

    outputs_dir: Path
    country_code: str
    country_params: CountryParams | None
    target_phases: Sequence[str]
    rerun_phases: Sequence[str]
    run_id: str
    methodology_version: str
    dirty: bool
    manifest: RunManifest = field(init=False)
    prune_unregistered: bool = False
    revalidate_phases: Sequence[str] = ()
    deferred_check: Any = None
    memory_caps: bool = False
    execution_settings: Mapping[str, str] = field(default_factory=dict)  # recorded in the entry of a phase that executes
    preregistration_guard: Any = None

    def __post_init__(self) -> None:
        self.manifest = self._load_manifest()
        # the manifest's own run_id and dirty describe the LAST run that opened it, not the run that created the file
        # (phase entries and artifacts keep the run_id of the run that produced them)
        self.manifest.run_id = self.run_id
        self.manifest.dirty = self.dirty

    @property
    def manifest_path(self) -> Path:
        return self.outputs_dir / self.country_code / manifest_file_name()

    def _load_manifest(self) -> RunManifest:
        if not self.manifest_path.exists():
            return RunManifest(run_id=self.run_id, dirty=self.dirty, country_code=self.country_code)
        raw = self.manifest_path.read_text(encoding="utf-8")
        import json

        data = json.loads(raw)
        if data.get("schema_version") not in _READABLE_MANIFEST_SCHEMA_VERSIONS:
            raise LegacyManifestError(
                f"{self.manifest_path} has schema_version "
                f"{data.get('schema_version')!r}, not one of "
                f"{sorted(_READABLE_MANIFEST_SCHEMA_VERSIONS)}. "
                "There is no migration path — delete this manifest and rerun the "
                "pipeline for this country from scratch."
            )
        # An older readable manifest (2.1 up to the previous version) validates as-is against the current schema (its
        # new fields are optional); normalize the tag itself since RunManifest.schema_version is a Literal of
        # _MANIFEST_SCHEMA_VERSION only.
        data["schema_version"] = _MANIFEST_SCHEMA_VERSION
        return RunManifest.model_validate(data)

    def _revalidate(self, spec: PhaseSpec) -> None:
        """Declare a `stale_upstream` entry valid again, recording the lineage of the artifacts it requires now.

        Staleness is conservative: it follows the keys a phase consumed, and a phase can be invalidated by a rerun that did
        not change anything it reads. When the phase's contract has since been narrowed to what it really reads (its `requires`
        no longer names the invalidating artifacts), the caller asks for the entry to be revalidated. Every artifact the spec
        requires must be in the manifest and intact; the entry becomes `success` with `consumed_run_ids` of the current
        artifacts, and the action is logged.

        Raises:
            ValueError: the phase has no entry, or its entry is not `stale_upstream`.
            UndeclaredArtifactMissingError: a required artifact is not in the manifest.
        """
        entry = self.manifest.phases.get(spec.name)
        if entry is None or entry.status != "stale_upstream":
            raise ValueError(
                f"cannot revalidate {spec.name!r}: its manifest entry is {entry.status if entry else 'absent'}, not stale_upstream"
            )
        if (
            entry.config_fingerprint is not None
            and spec.config_fingerprint is not None
            and entry.config_fingerprint != spec.config_fingerprint
        ):
            raise ValueError(
                f"cannot revalidate {spec.name!r}: the configuration it reads changed since it ran "
                f"(recorded fingerprint {entry.config_fingerprint[:12]}, now {spec.config_fingerprint[:12]}); rerun it"
            )
        if (
            entry.code_fingerprint is not None
            and spec.code_fingerprint is not None
            and entry.code_fingerprint != spec.code_fingerprint
        ):
            raise ValueError(
                f"cannot revalidate {spec.name!r}: the code it runs changed since it ran "
                f"(recorded fingerprint {entry.code_fingerprint[:12]}, now {spec.code_fingerprint[:12]}); rerun it"
            )
        for key in spec.requires:
            if key not in self.manifest.artifacts:
                raise UndeclaredArtifactMissingError(
                    f"cannot revalidate {spec.name!r}: required artifact {key!r} is not in the manifest (rerun its producer)"
                )
            self._verify_artifact_integrity(key)
        self._check_inputs(spec)
        consumed = {key: self.manifest.artifacts[key].run_id for key in spec.requires}
        self.manifest.phases[spec.name] = entry.model_copy(
            update={
                "status": "success",
                "invalidated_by": None,
                "invalidated_in_run": None,
                "consumed_run_ids": consumed,
            }
        )
        logger.info(
            "Phase '%s' [%s]: revalidated (was stale_upstream, invalidated by %s in run %s); inputs now %s",
            spec.name,
            self.country_code,
            entry.invalidated_by,
            entry.invalidated_in_run,
            sorted(consumed),
        )
        self._write_manifest()

    def _prune_unregistered(self, registered: set[str]) -> None:
        """Drop manifest phase entries and artifacts of phases that are not registered any more (V16)."""
        retired = sorted(n for n in self.manifest.phases if n not in registered)
        orphans = sorted(k for k, e in self.manifest.artifacts.items() if e.phase not in registered)
        if not retired and not orphans:
            return
        for name in retired:
            del self.manifest.phases[name]
        for key in orphans:
            del self.manifest.artifacts[key]
        logger.info(
            "manifest: dropped entries of unregistered phases %s and %d artifact(s)",
            retired,
            len(orphans),
        )
        self._write_manifest()

    def record_seed(self, name: str, seed: int) -> None:
        """Record a random seed in the manifest and persist it (A-12).

        Raises:
            ValueError: `name` already holds a different seed in this manifest (one name, one seed per run).
        """
        recorded = self.manifest.seeds.get(name)
        if recorded is not None and recorded != seed:
            raise ValueError(
                f"seed {name!r} is recorded as {recorded}; refusing to overwrite it with {seed}"
            )
        self.manifest.seeds[name] = seed
        self._write_manifest()

    def record_preregistration(self, record: Preregistration | None) -> None:
        """Record the digests a run of a decision phase compared with the tag `prereg-v2` and persist them; None records nothing."""
        if record is None:
            return
        self.manifest.preregistration = record
        self._write_manifest()

    def _write_manifest(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        # written beside and moved into place: a process stopped during the write (the unattended round stops a country when the memory runs
        # out, COMMAND 78) leaves the manifest of the last phase that finished, never a truncated file
        temporary = self.manifest_path.with_name(self.manifest_path.name + ".tmp")
        temporary.write_text(self.manifest.model_dump_json(indent=2), encoding="utf-8")
        replace_durable(temporary, self.manifest_path)  # flushed first: a power loss keeps the old manifest or the whole new one

    def _hash_with_reuse(self, key: str, path: Path) -> tuple[str, int, int, str]:
        """Hash `path` (bytes and canonical content), reusing the prior hashes for this key if size/mtime match."""
        stat = path.stat()
        size_bytes = stat.st_size
        mtime_ns = stat.st_mtime_ns
        existing = self.manifest.artifacts.get(key)
        if (
            existing is not None
            and existing.path.resolve() == path.resolve()
            and existing.size_bytes == size_bytes
            and existing.mtime_ns == mtime_ns
            and existing.content_sha256 is not None
        ):
            return existing.sha256, size_bytes, mtime_ns, existing.content_sha256
        # an artifact that already has a hash keeps its kind (`parquet:` stays `parquet:`), so the comparison of the old and the new registration
        # (`_same_content`) is between hashes of one kind; a new artifact gets the current kind (`parquet2:`)
        recorded = existing.content_sha256 if existing is not None else None
        return _sha256_file(path), size_bytes, mtime_ns, content_hash_like(path, recorded) if recorded else content_hash(path)

    def _check_resume_is_not_stale(self, spec: PhaseSpec) -> None:
        """Raise StaleManifestEntryError if spec's recorded entry no longer fits spec.

        See StaleManifestEntryError's docstring for the two checks.
        """
        recorded_keys = {
            entry.key for entry in self.manifest.artifacts.values() if entry.phase == spec.name
        }
        recorded_keys -= spec.optional_produces - spec.produces  # the optional ones that were registered
        if recorded_keys != spec.produces:
            missing = sorted(spec.produces - recorded_keys)
            extra = sorted(recorded_keys - spec.produces)
            raise StaleManifestEntryError(
                f"Phase '{spec.name}' has a successful manifest entry, but its recorded "
                f"artifact keys ({sorted(recorded_keys)}) no longer match this PhaseSpec's "
                f"produces ({sorted(spec.produces)}) — missing={missing}, extra={extra}. "
                f"Name '{spec.name}' in rerun_phases to discard the stale entry and rerun it."
            )

        for key, expected_schema_version in spec.produces_schema_versions.items():
            entry = self.manifest.artifacts.get(key)
            if entry is not None and entry.schema_version != expected_schema_version:
                raise StaleManifestEntryError(
                    f"Phase '{spec.name}' artifact '{key}' has schema_version "
                    f"{entry.schema_version!r} recorded, but this PhaseSpec now expects "
                    f"{expected_schema_version!r}. Name '{spec.name}' in rerun_phases to "
                    "discard the stale entry and rerun it."
                )

    def _warn_on_lineage_drift(self, spec: PhaseSpec, existing: PhaseManifestEntry) -> None:
        """Log (never raise) when a resumed phase's upstream lineage has moved on."""
        for key, recorded_run_id in existing.consumed_run_ids.items():
            current_entry = self.manifest.artifacts.get(key)
            if current_entry is not None and current_entry.run_id != recorded_run_id:
                logger.warning(
                    "Phase '%s' resumed, but upstream artifact '%s' was produced by "
                    "run_id %s when '%s' last ran and is now run_id %s. Resuming anyway "
                    "— lineage drift does not block.",
                    spec.name,
                    key,
                    recorded_run_id,
                    spec.name,
                    current_entry.run_id,
                )

    def _mark_manifest_consumers_stale(
        self, produced_keys: set[str], invalidating_phase: str
    ) -> None:
        """Mark every manifest phase transitively downstream of `produced_keys` stale_upstream.

        Derives "who consumes what" entirely from data already persisted
        in `self.manifest` — each phase's own `consumed_run_ids` (whose
        *keys* are exactly the artifact keys that phase read when it last
        succeeded, see the success branch below) and `self.manifest.
        artifacts[key].phase` (who produces a given key) — rather than
        from the `consumers` graph built from whatever `phase_specs` this
        particular `run()` call happened to receive.

        This closes the gap named in `docs/phases/core.md` D-core-012's
        correction: a `phase_specs` list narrower than the full
        registered set (a targeted single-phase rerun utility, for
        instance — matching how reruns have actually happened in this
        project) previously produced a `consumers` graph blind to
        phases outside that list, silently leaving their "success"
        entries unmarked even though the manifest on disk already knew
        they consumed the now-stale artifact. Reading `self.manifest`
        instead makes the result the same no matter which `phase_specs`
        subset a given call was given, as long as the manifest itself
        holds the phases' recorded lineage — which every phase that has
        ever completed successfully does.

        Args:
            produced_keys: Artifact keys just (re)produced by
                `invalidating_phase`'s fresh success.
            invalidating_phase: Name of the phase whose rerun triggered
                this marking (recorded as `invalidated_by`).
        """
        frontier = set(produced_keys)
        already_marked: set[str] = set()
        while frontier:
            newly_stale: list[str] = []
            for name, entry in self.manifest.phases.items():
                if name == invalidating_phase or name in already_marked:
                    continue
                if entry.status != "success":
                    continue
                if frontier & set(entry.consumed_run_ids.keys()):
                    newly_stale.append(name)
            if not newly_stale:
                break
            next_frontier: set[str] = set()
            for name in newly_stale:
                already_marked.add(name)
                self.manifest.phases[name] = self.manifest.phases[name].model_copy(
                    update={
                        "status": "stale_upstream",
                        "invalidated_by": invalidating_phase,
                        "invalidated_in_run": self.run_id,
                    }
                )
                next_frontier |= {
                    key for key, art in self.manifest.artifacts.items() if art.phase == name
                }
            frontier = next_frontier

    def _verify_artifact_integrity(self, key: str) -> None:
        entry = self.manifest.artifacts.get(key)
        if entry is None:
            return
        path = entry.path.resolve()
        if not path.exists():
            raise ArtifactIntegrityError(
                f"Artifact '{key}' (phase '{entry.phase}') is recorded at "
                f"{path}, but the file no longer exists. Not recomputing."
            )
        actual_sha256 = _sha256_file(path)
        if actual_sha256 != entry.sha256:
            raise ArtifactIntegrityError(
                f"Artifact '{key}' (phase '{entry.phase}') at {path} no longer "
                f"matches its recorded sha256 ({entry.sha256} -> {actual_sha256}). "
                "Not recomputing."
            )

    def _check_inputs(self, spec: PhaseSpec) -> None:
        """Run the input gate of a phase that would not execute (`PhaseSpec.input_gate`)."""
        if spec.input_gate is None:
            return
        logger.info("Phase '%s' [%s]: verifying the content of its input files before resuming it", spec.name, self.country_code)
        start = time.perf_counter()
        checked = spec.input_gate()
        logger.info("Phase '%s' [%s]: input files verified (%s) in %.1f s", spec.name, self.country_code, checked, time.perf_counter() - start)

    def plan(self, phase_specs: Sequence[PhaseSpec]) -> list[PlanEntry]:
        """What `run` would do with `phase_specs`, in execution order: each needed phase executes or resumes, and why.

        The plan reads the manifest, the configuration fingerprints and the code fingerprints of the specs, with the same decisions as `run`
        (forced by `rerun_phases`, no entry, a status other than `success`, a changed configuration or a changed code). It executes nothing,
        writes no manifest (the run id and the dirty flag are set in memory only, as in `__post_init__`), drops no entry and declares nothing valid
        again. It does not hash the artifacts that `run` verifies before it resumes a phase, so a recorded file that was changed or deleted is
        only found by the run. It does not run the input gates either: a phase that has one, and the phases downstream of it, are not reported as
        `resume` but as `resume_pending_input_check`. A phase that executes in the plan may leave its downstream phases `stale_upstream` when its content changes:
        those phases are listed last as `may_become_stale` (from the lineage in the manifest).

        Args:
            phase_specs: Every registered phase (order does not matter).

        Returns:
            One `PlanEntry` per needed phase, in execution order, then the `may_become_stale` ones; the action of an entry is `execute`, `resume`,
            `resume_pending_input_check` or `refused` (the recorded entry no longer fits the spec; `run` raises `StaleManifestEntryError`).

        Raises:
            MissingProducerError: a target or a rerun phase is not registered or not needed, as in `run`.
        """
        ordered = _validate_and_order(phase_specs)
        by_name = {spec.name: spec for spec in ordered}
        producer_of: dict[str, str] = {}
        for spec in ordered:
            for key in spec.produces:
                producer_of[key] = spec.name
        deps: dict[str, set[str]] = {
            spec.name: {producer_of[key] for key in spec.requires} for spec in ordered
        }
        unknown_targets = [name for name in self.target_phases if name not in by_name]
        if unknown_targets:
            raise MissingProducerError(f"run.target_phases names phases not registered: {unknown_targets}")
        needed = _transitive_closure(set(self.target_phases), deps)
        rerun_set = set(self.rerun_phases)
        unknown_reruns = sorted(rerun_set - needed)
        if unknown_reruns:
            raise MissingProducerError(
                f"run.rerun_phases names phases outside the needed closure of run.target_phases: {unknown_reruns}."
            )

        entries: list[PlanEntry] = []
        executing: set[str] = set()
        pending: set[str] = set()  # resumes that depend on an input check `plan` does not make
        for spec in (s for s in ordered if s.name in needed):
            existing = self.manifest.phases.get(spec.name)
            success = existing is not None and existing.status == "success"
            config_changed = (
                success
                and existing.config_fingerprint is not None
                and spec.config_fingerprint is not None
                and existing.config_fingerprint != spec.config_fingerprint
            )
            code_changed = (
                success
                and existing.code_fingerprint is not None
                and spec.code_fingerprint is not None
                and existing.code_fingerprint != spec.code_fingerprint
            )
            if spec.name in rerun_set:
                reason = "named in rerun_phases (forced)"
            elif config_changed:
                reason = (
                    f"the configuration it reads changed since it ran (fingerprint {existing.config_fingerprint[:12]} -> {spec.config_fingerprint[:12]})"
                )
            elif code_changed:
                reason = f"the code it runs changed since it ran (fingerprint {existing.code_fingerprint[:12]} -> {spec.code_fingerprint[:12]})"
            elif existing is None:
                reason = "no manifest entry yet"
            elif existing.status != "success":
                reason = f"manifest status {existing.status!r}, does not resume"
                if existing.status == "stale_upstream" and existing.invalidated_by:
                    reason += f" (invalidated by {existing.invalidated_by})"
            else:
                try:
                    self._check_resume_is_not_stale(spec)
                except StaleManifestEntryError as exc:
                    entries.append(PlanEntry(spec.name, "refused", str(exc)))
                    continue
                reason = f"manifest status 'success' (finished {existing.finished_at}); fingerprints unchanged"
                gated = sorted(deps[spec.name] & pending)
                if spec.input_gate is not None:
                    pending.add(spec.name)
                    entries.append(PlanEntry(spec.name, "resume_pending_input_check", reason + "; holds only if its input files verify at run"))
                elif gated:
                    pending.add(spec.name)
                    entries.append(PlanEntry(spec.name, "resume_pending_input_check", reason + f"; holds only if the inputs of {', '.join(gated)} verify at run"))
                else:
                    entries.append(PlanEntry(spec.name, "resume", reason))
                continue
            executing.add(spec.name)
            entries.append(PlanEntry(spec.name, "execute", reason))

        # downstream phases of an executing phase, from the lineage recorded in the manifest (the same source as `_mark_manifest_consumers_stale`)
        produced_by = {key: art.phase for key, art in self.manifest.artifacts.items()}
        frontier = set(executing)
        marked: dict[str, str] = {}
        while frontier:
            new: dict[str, str] = {}
            for name, entry in self.manifest.phases.items():
                if name in executing or name in marked or entry.status != "success":
                    continue
                source = next((produced_by.get(k) for k in entry.consumed_run_ids if produced_by.get(k) in frontier), None)
                if source is not None:
                    new[name] = source
            marked.update(new)
            frontier = set(new)
        for name, source in sorted(marked.items()):
            entries.append(PlanEntry(name, "may_become_stale", f"consumes an artifact of '{source}', which executes: stale_upstream if its content changes"))
        return entries

    def run(self, phase_specs: Sequence[PhaseSpec]) -> dict[str, PhaseResult[Any]]:
        """Run the phases needed to satisfy target_phases, resuming where possible.

        Args:
            phase_specs: Every registered phase (order does not matter;
                execution order is derived from requires/produces).

        Returns:
            Mapping of phase name -> PhaseResult, for every phase that
            was attempted, resumed, or skipped due to an upstream
            failure. Phases outside the transitive closure of
            target_phases are absent.

        Implements: A-03.
        """
        ordered = _validate_and_order(phase_specs)
        by_name = {spec.name: spec for spec in ordered}

        producer_of: dict[str, str] = {}
        for spec in ordered:
            for key in spec.produces:
                producer_of[key] = spec.name

        deps: dict[str, set[str]] = {
            spec.name: {producer_of[key] for key in spec.requires} for spec in ordered
        }
        consumers: dict[str, set[str]] = {name: set() for name in by_name}
        for name, dep_names in deps.items():
            for dep_name in dep_names:
                consumers[dep_name].add(name)

        if self.prune_unregistered:
            self._prune_unregistered(set(by_name))
        for name in self.revalidate_phases:
            if name not in by_name:
                raise MissingProducerError(
                    f"revalidate_phases names a phase that is not registered: {name!r}"
                )
            self._revalidate(by_name[name])
        unknown_targets = [name for name in self.target_phases if name not in by_name]
        if unknown_targets:
            raise MissingProducerError(
                f"run.target_phases names phases not registered: {unknown_targets}"
            )

        target_set = set(self.target_phases)
        needed = _transitive_closure(target_set, deps)

        rerun_set = set(self.rerun_phases)
        unknown_reruns = sorted(rerun_set - needed)
        if unknown_reruns:
            raise MissingProducerError(
                f"run.rerun_phases names phases outside the needed closure of "
                f"run.target_phases: {unknown_reruns}. Add them to target_phases, or "
                "target a phase that requires them, if they should run at all."
            )

        to_attempt = {name for name in needed if name in by_name}
        attempt_order = [spec for spec in ordered if spec.name in to_attempt]

        results: dict[str, PhaseResult[Any]] = {}
        blocked_by_check: str | None = None

        for spec in attempt_order:
            if blocked_by_check is not None:
                now = _now_iso()
                results[spec.name] = PhaseResult(
                    phase=spec.name,
                    status="skipped_upstream_failed",
                    output=None,
                    error=f"Stopped by the deferred check: {blocked_by_check}",
                    started_at=now,
                    finished_at=now,
                )
                continue
            failed_deps = [
                dep_name
                for dep_name in deps[spec.name]
                if dep_name in results
                and results[dep_name].status in ("failed", "skipped_upstream_failed")
            ]
            if failed_deps:
                now = _now_iso()
                result: PhaseResult[Any] = PhaseResult(
                    phase=spec.name,
                    status="skipped_upstream_failed",
                    output=None,
                    error=f"Upstream phase(s) did not succeed: {failed_deps}",
                    started_at=now,
                    finished_at=now,
                )
                results[spec.name] = result
                self.manifest.phases[spec.name] = PhaseManifestEntry(
                    environment={**runtime_environment(), **self.execution_settings},
                    **result.model_dump(),
                    methodology_version=self.methodology_version,
                    **carry_cold(self.manifest.phases.get(spec.name)),
                )
                self._write_manifest()
                logger.warning("Phase '%s' skipped — upstream failed: %s", spec.name, failed_deps)
                continue

            must_force = spec.name in rerun_set
            existing = self.manifest.phases.get(spec.name)
            config_changed = (
                existing is not None
                and existing.status == "success"
                and existing.config_fingerprint is not None
                and spec.config_fingerprint is not None
                and existing.config_fingerprint != spec.config_fingerprint
            )
            code_changed = (
                existing is not None
                and existing.status == "success"
                and existing.code_fingerprint is not None
                and spec.code_fingerprint is not None
                and existing.code_fingerprint != spec.code_fingerprint
            )
            if (
                not must_force
                and not config_changed
                and not code_changed
                and existing is not None
                and existing.status == "success"
            ):
                self._check_resume_is_not_stale(spec)
                self._check_inputs(spec)
                for key in spec.produces:
                    self._verify_artifact_integrity(key)
                for key in sorted(spec.optional_produces):
                    if key in self.manifest.artifacts:
                        self._verify_artifact_integrity(key)
                self._warn_on_lineage_drift(spec, existing)
                if existing.config_fingerprint is None and spec.config_fingerprint is not None:
                    logger.warning(
                        "Phase '%s' [%s]: the manifest entry predates the configuration fingerprint (schema 2.5); resuming it and "
                        "recording the current fingerprint %s. A change of configuration made after that run is not detected; "
                        "name the phase in rerun_phases if it is in doubt.",
                        spec.name,
                        self.country_code,
                        spec.config_fingerprint[:12],
                    )
                    existing = existing.model_copy(
                        update={"config_fingerprint": spec.config_fingerprint}
                    )
                    self.manifest.phases[spec.name] = existing
                if existing.code_fingerprint is None and spec.code_fingerprint is not None:
                    logger.warning(
                        "Phase '%s' [%s]: the manifest entry predates the code fingerprint (schema 2.6); resuming it and recording "
                        "the current fingerprint %s. A change of code made after that run is not detected; name the phase in "
                        "rerun_phases if it is in doubt.",
                        spec.name,
                        self.country_code,
                        spec.code_fingerprint[:12],
                    )
                    existing = existing.model_copy(
                        update={"code_fingerprint": spec.code_fingerprint}
                    )
                    self.manifest.phases[spec.name] = existing
                try:
                    output = (
                        spec.output_model.model_validate(existing.output)
                        if existing.output is not None
                        else None
                    )
                except ValidationError as exc:
                    raise StaleManifestOutputSchemaError(
                        spec.name, self.manifest_path, exc
                    ) from exc
                results[spec.name] = PhaseResult(
                    phase=spec.name,
                    status="success",
                    output=output,
                    error=None,
                    started_at=existing.started_at,
                    finished_at=existing.finished_at,
                )
                logger.info(
                    "Phase '%s' [%s]: resuming — manifest status 'success' from a prior "
                    "run (started_at=%s, finished_at=%s), rerun_phases does not name it. "
                    "Skipping re-execution. (%s)",
                    spec.name,
                    self.country_code,
                    existing.started_at,
                    existing.finished_at,
                    phase_label(spec.name),
                )
                continue

            start_reason = (
                "named in rerun_phases (forced)"
                if must_force
                else f"the configuration it reads changed since it ran (fingerprint {existing.config_fingerprint[:12]} -> {spec.config_fingerprint[:12]})"
                if config_changed
                else f"the code it runs changed since it ran (fingerprint {existing.code_fingerprint[:12]} -> {spec.code_fingerprint[:12]})"
                if code_changed
                else f"manifest status {existing.status!r}, does not resume"
                if existing is not None
                else "no manifest entry yet"
            )
            logger.info(
                "Phase '%s' [%s]: executing — %s. (%s)", spec.name, self.country_code, start_reason, phase_label(spec.name)
            )

            context = PhaseContext(
                country_code=self.country_code,
                country_params=self.country_params,
                outputs_dir=self.outputs_dir,
                prior_results=results,
            )
            started_at = _now_iso()
            start_monotonic = time.monotonic()
            start_cpu = time.process_time()
            cap = phase_cap(spec.name) if self.memory_caps else None
            peak = PhasePeak(cap=cap)

            try:
                if self.preregistration_guard is not None and spec.preregistered:
                    self.record_preregistration(self.preregistration_guard(spec.name))
                with peak:
                    if spec.execute_gate is not None:
                        spec.execute_gate()
                    output = spec.run(context)
                    if spec.output_gate is not None:
                        spec.output_gate()

                registered_keys = set(context._artifact_sink.keys())
                missing = spec.produces - registered_keys
                if missing:
                    raise UndeclaredArtifactMissingError(
                        f"Phase '{spec.name}' did not register artifact(s) "
                        f"{sorted(missing)}, declared in its produces."
                    )
                extra = registered_keys - spec.produces - spec.optional_produces
                if extra:
                    raise UnexpectedArtifactError(
                        f"Phase '{spec.name}' registered artifact(s) "
                        f"{sorted(extra)}, not declared in its produces."
                    )

                new_artifacts: dict[str, ArtifactEntry] = {}
                for key, (path, schema_version) in context._artifact_sink.items():
                    sha256, size_bytes, mtime_ns, content_sha256 = self._hash_with_reuse(key, path)
                    stored_path = to_stored_path(path)
                    new_artifacts[key] = ArtifactEntry(
                        key=key,
                        path=stored_path,
                        sha256=sha256,
                        size_bytes=size_bytes,
                        mtime_ns=mtime_ns,
                        content_sha256=content_sha256,
                        schema_version=schema_version,
                        phase=spec.name,
                        run_id=self.run_id,
                    )
            except Exception as exc:
                finished_at = _now_iso()
                # A phase can raise AFTER already registering some of its
                # declared artifacts (data_acquisition's per-layer
                # isolation, 2026-09-23: the "layer_registry" artifact is
                # registered with whatever resolved before the phase
                # raises over what didn't — see docs/phases/
                # F1_data_acquisition.md). Those persist here too, so
                # A-02's registry records what succeeded even though
                # A-09 still needs this phase's status to read "failed"
                # (so dependents correctly get "skipped_upstream_failed").
                # Only keys the PhaseSpec actually declares are trusted —
                # anything else registered before the exception is
                # logged and dropped, not persisted, so a secondary
                # problem can't mask the real one.
                new_artifacts: dict[str, ArtifactEntry] = {}
                # Keys the failed phase registered and that may no longer match what its consumers read: a registered file that
                # cannot be hashed (absent or partial) counts as changed; so does one whose content differs (COMMAND 149).
                changed_keys: set[str] = set()
                for key, (path, schema_version) in context._artifact_sink.items():
                    if key not in spec.produces:
                        logger.warning(
                            "Phase '%s' failed after registering undeclared artifact "
                            "'%s' — not persisted.",
                            spec.name,
                            key,
                        )
                        continue
                    try:
                        sha256, size_bytes, mtime_ns, content_sha256 = self._hash_with_reuse(
                            key, path
                        )
                    except OSError:
                        logger.warning(
                            "Phase '%s' failed and its registered artifact '%s' at %s "
                            "could not be hashed — not persisted.",
                            spec.name,
                            key,
                            path,
                        )
                        if key in self.manifest.artifacts:
                            changed_keys.add(key)
                        continue
                    new_artifacts[key] = ArtifactEntry(
                        key=key,
                        path=to_stored_path(path),
                        sha256=sha256,
                        size_bytes=size_bytes,
                        mtime_ns=mtime_ns,
                        content_sha256=content_sha256,
                        schema_version=schema_version,
                        phase=spec.name,
                        run_id=self.run_id,
                    )

                result = PhaseResult(
                    phase=spec.name,
                    status="failed",
                    output=None,
                    error=str(exc),
                    started_at=started_at,
                    finished_at=finished_at,
                    wall_s=time.monotonic() - start_monotonic,
                    cpu_s=time.process_time() - start_cpu,
                    peak_rss_mb=peak.peak_rss_mb,
                    memory_cap_mb=cap.cap_mb if cap else None,
                    peak_over_cap=peak.peak_over_cap_mb,
                )
                results[spec.name] = result
                self.manifest.phases[spec.name] = PhaseManifestEntry(
                    environment={**runtime_environment(), **self.execution_settings},
                    **result.model_dump(),
                    methodology_version=self.methodology_version,
                    **carry_cold(self.manifest.phases.get(spec.name)),
                )
                # Same rule as the success branch (A-02): a consumer is invalidated by an artifact whose content changed; an
                # artifact re-registered with identical content keeps the run_id that first produced it. The marking comes
                # before the write, so one manifest write carries the failure and the staleness of the consumers.
                for key, entry_new in list(new_artifacts.items()):
                    old = self.manifest.artifacts.get(key)
                    if old is not None and _same_content(old, entry_new):
                        new_artifacts[key] = entry_new.model_copy(update={"run_id": old.run_id})
                    else:
                        changed_keys.add(key)
                self.manifest.artifacts.update(new_artifacts)
                self._mark_manifest_consumers_stale(changed_keys, spec.name)
                self._write_manifest()

                # One block naming what failed, where, and what it takes
                # down with it (COMMAND ADJ-7 action 5) — instead of a bare
                # traceback the reader has to scroll to correlate with
                # "skipped_upstream_failed" lines that print later, one at
                # a time, as attempt_order reaches each dependent.
                tb = traceback.extract_tb(exc.__traceback__)
                frame = tb[-1] if tb else None
                location = f"{frame.filename}:{frame.lineno}" if frame is not None else "unknown"
                dependents = sorted(
                    (_transitive_closure({spec.name}, consumers) - {spec.name}) & to_attempt
                )
                logger.exception(
                    "Phase '%s' [%s] FAILED — %s\n  at: %s\n  dependents not run: %s",
                    spec.name,
                    self.country_code,
                    phase_label(spec.name),
                    location,
                    dependents if dependents else "(none)",
                )
                continue

            finished_at = _now_iso()
            result = PhaseResult(
                phase=spec.name,
                status="success",
                output=output,
                error=None,
                started_at=started_at,
                finished_at=finished_at,
                wall_s=time.monotonic() - start_monotonic,
                cpu_s=time.process_time() - start_cpu,
                peak_rss_mb=peak.peak_rss_mb,
                memory_cap_mb=cap.cap_mb if cap else None,
                peak_over_cap=peak.peak_over_cap_mb,
            )
            results[spec.name] = result
            consumed_run_ids = {
                key: self.manifest.artifacts[key].run_id
                for key in spec.requires
                if key in self.manifest.artifacts
            }
            cold = cold_figures(self.manifest.phases.get(spec.name), result, spec.code_fingerprint)
            self.manifest.phases[spec.name] = PhaseManifestEntry(
                environment={**runtime_environment(), **self.execution_settings},
                phase=spec.name,
                status="success",
                output=output.model_dump(mode="json"),
                error=None,
                started_at=started_at,
                finished_at=finished_at,
                consumed_run_ids=consumed_run_ids,
                methodology_version=self.methodology_version,
                wall_s=result.wall_s,
                cpu_s=result.cpu_s,
                peak_rss_mb=result.peak_rss_mb,
                memory_cap_mb=result.memory_cap_mb,
                peak_over_cap=result.peak_over_cap,
                config_fingerprint=spec.config_fingerprint,
                code_fingerprint=spec.code_fingerprint,
                **cold,
            )
            # A re-executed phase replaces its whole artifact set: keys it registered in an earlier run but no
            # longer produces (an output removed from its `produces`) are dropped, or they would stay in the
            # registry forever and make every later resume raise StaleManifestEntryError.
            removed_keys = {
                k
                for k, e in self.manifest.artifacts.items()
                if e.phase == spec.name and k not in new_artifacts
            }
            for stale_key in removed_keys:
                del self.manifest.artifacts[stale_key]
            # Staleness follows CONTENT (A-02): a consumer is invalidated only by an artifact whose canonical content hash
            # changed (or that appeared or disappeared); the hash of the bytes is not the criterion, because a rewrite of the same
            # data changes file metadata. An artifact re-registered with identical content keeps the run_id that first produced it,
            # so the lineage recorded by its consumers stays true. An old entry without a content hash (manifest before 2.6) is
            # compared by the hash of its bytes.
            changed_keys: set[str] = set()
            for key, entry_new in list(new_artifacts.items()):
                old = self.manifest.artifacts.get(key)
                if old is not None and _same_content(old, entry_new):
                    new_artifacts[key] = entry_new.model_copy(update={"run_id": old.run_id})
                else:
                    changed_keys.add(key)
            changed_keys |= removed_keys
            self.manifest.artifacts.update(new_artifacts)

            # Same write as the success entry above (one _write_manifest()
            # call below covers both): a crash between them is impossible
            # because nothing is written until every in-memory mutation for
            # this phase's completion — its own entry and its dependents'
            # staleness — has been made. See docs/phases/core.md's
            # rerun_phases decision for the atomicity statement.
            self._mark_manifest_consumers_stale(changed_keys, spec.name)

            self._write_manifest()

            elapsed_s = time.monotonic() - start_monotonic
            cpu_s = time.process_time() - start_cpu
            artifact_lines = "\n".join(
                f"    {key}: {entry.path.resolve()} ({entry.size_bytes} bytes)"
                for key, entry in sorted(new_artifacts.items())
            )
            summary_line = ""
            if spec.summarize is not None:
                summary_line = f"\n  summary: {spec.summarize(output)}"
            logger.info(
                "Phase '%s' [%s] completed in %.1fs (CPU %.1fs, peak RSS %.0f MB) — %s\n  artifacts:\n%s%s",
                spec.name,
                self.country_code,
                elapsed_s,
                cpu_s,
                peak.peak_rss_mb or 0.0,
                phase_label(spec.name),
                artifact_lines if artifact_lines else "    (none)",
                summary_line,
            )
            if self.deferred_check is not None:
                blocked_by_check = self.deferred_check.after_phase(self.manifest, spec.name)
                if blocked_by_check is not None:
                    logger.error("%s", blocked_by_check)

        self._write_manifest()  # records this run's run_id and dirty even when every phase resumed
        return results
