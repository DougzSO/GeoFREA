"""The pre-registered subset of the configuration and its digest.

The decision phases of v2 (the new F7, M1, M2, M3) read the decision parameters, and those must not change in silence after the registration. The
registration is an annotated git tag, `prereg-v2`, created once on the commit that fills the subset; its message carries the digest of the subset. A
phase declared with `PhaseSpec.preregistered=True` reads the tag with the local `git` on a real country and refuses to run when the tag is absent or when
the digest of the live configuration differs from the one in the message; the message names the keys that changed. A country whose values are
`synthetic: true` is ignored. `scripts/maintenance/preregistration_digest.py` prints the digests and the text of the message and creates nothing.

The subset (selectors of `PARAMETER_SELECTORS` and `EXPERIMENT_SELECTORS`; `{iso}` is the country, `*` every child of a mapping) holds what the cost
ranges and the windows already fix:

- per country and technology, in `parameters.json`: the `range` of `discount_rate` and the sensitivities that lcoe_modeling or a later phase reads:
  `hot_zone_sensitivity`, `transmission_loss_per_km_sensitivity`, `poi_sensitivity_threshold_kv`;
- in `experiments.yaml`: `windows.sensitivity`;
- in `experiments.yaml` also the F4 parameters that change a value of a climate product (`EXPERIMENT_SELECTORS`);
- in the climate acquisition configuration, what defines the official climate products (`ACQUISITION_SELECTORS`): the simulation round, the climate and
  hydrological models, the scenarios, the variables, the windows, the box of the country and the identity of the records of the consumed files: the two
  acquisition manifests (base and 2015soc), the hazard registry of `tasmax` and `pr`, and the SHA-256 of the ERA5 gust file of the country. No local
  path, cache, plan file, server address or download setting.
- the SHA-256 of each manifest of the other raw inputs (`config/raw_inputs/`: `common`, the country and `documents`; `core.input_integrity`), as
  `raw_inputs:<name>`. The files they list are verified by the input gate (M-F4-09), not by this module.

The records are outside the repository, so on a real country the guard also computes their identity on disk (`check_input_records`) and refuses when
one is not the pinned one. The data files are not re-hashed here: F4 does it (METHODOLOGY M-F4-08).

Subset version 7 (`SUBSET_VERSION`) is version 6, above, plus what freezes the code, the configuration of every phase and the environment (the keys of
`frozen_values`); version 6 stays computable (`version=6`) for technical comparison only, it was never registered:

- `config_fingerprint:<phase>` and `code:<phase>` for every scientific phase (`SCIENTIFIC_PHASES`), by the algorithms of `config_fingerprint` and
  `code_fingerprint` (no other algorithm; the values equal the manifest fingerprints);
- `code:entry_point` (`main.py` without what only draws: `scientific_entry_source`), `code:wiring` (every module of `src/geofrea` that no scientific
  phase reaches and that is not declared outside),
  `code:maintenance` (the scripts that rewrite run manifests, caches or references) and `code:generator` (the modules that compute and check this digest);
- `file:<path>`: the parsed content of the configuration files that no phase fingerprint reads (`EXTRA_CONFIG_FILES`), among them the official scope;
  of `phases.yaml` the entries of the drawing phases are left out;
- `environment:*`: Python, platform, the scientific packages, the native libraries, the SHA-256 of the lock file (`LOCK_FILE`) and every difference
  between the lock file and the installed distributions;
- `generator:algorithm`: the identification of the digest algorithm.

Outside, by declaration: the modules only the figures and the thesis tables reach (and `viz.examples`), the write mechanics of
`code_fingerprint.FINGERPRINT_EXEMPT_MODULES`, the logging, power and memory modules (`OUTSIDE_MODULES`), `config/memory_budget.json`,
`config/country_names.yaml` (figure titles), the invocation selection (`run.countries`, `run.target_phases`, `run.rerun_phases`, the command line) and
the documents.

The subset digest moves no phase fingerprint: this module is read by `main.py` and the orchestrator hook, not by a phase.

The digest of a country is the SHA-256 of the canonical JSON (`sort_keys`, separators `(",", ":")`, `default=str`) of `{"subset_version", "keys"}`, where `keys` maps
each key of the subset, as `<file>:<selector with the country>`, to its validated value (the values the phases receive, `config_fingerprint._validated`). The
digest of one key is the SHA-256 of the canonical JSON of its value. The aggregate digest is that of `{iso: country digest}`. Keys that do not depend on
the country (code, files, environment, generator) are the same in every country.
"""

from __future__ import annotations

import ast
import hashlib
import json
import platform
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import Any

import yaml

from geofrea.core import code_fingerprint as codefp
from geofrea.core import input_integrity
from geofrea.core import paths as core_paths
from geofrea.core.config_fingerprint import (
    ABSENT,
    ConfigSource,
    _parse,
    _select,
    config_fingerprint,
)
from geofrea.core.orchestrator import Preregistration

TAG_NAME = "prereg-v2"
AMENDMENT_TAG = re.compile(r"^prereg-v2-a([1-9][0-9]*)$")  # an amendment of the registration: a new annotated tag, the tag `prereg-v2` is never moved or replaced
SUBSET_VERSION = 7
SUPPORTED_VERSIONS: tuple[int, ...] = (6, 7)
ALGORITHM_ID = "sha256-canonical-json"
REPO_ROOT = Path(__file__).resolve().parents[3]
LOCK_FILE = "requirements.lock"
ENVIRONMENT_PREFIX = "environment:"

_ISO = "{iso}"

# file key of `config_fingerprint.CONFIG_FILES` -> selectors of the subset
PARAMETER_SELECTORS: tuple[str, ...] = (
    "countries.{iso}.technologies.*.discount_rate.range",
    "countries.{iso}.technologies.*.degradation_by_zone.hot_zone_sensitivity",
    "countries.{iso}.connection.transmission_loss_per_km_sensitivity",
    "countries.{iso}.connection.poi_sensitivity_threshold_kv",
)
EXPERIMENT_SELECTORS: tuple[str, ...] = (
    "windows.sensitivity",
    "gcm_ensemble.wind_ratio_neighbourhood_cells",
    "gcm_ensemble.hazard_windows_available",
    "hazard_indicators",
)
ACQUISITION_SELECTORS: tuple[str, ...] = (
    "simulation_round",
    "gcms",
    "scenarios",
    "historical_scenario",
    "reference_window",
    "future_window",
    "extra_future_windows",
    "bboxes.{iso}",
    "atmosphere.variables",
    "water.ghms",
    "water.variables",
    "water.historical_soc",
    "water.future_soc_prefix",
    "manifest_file",
    "manifest_pin",
    "manifest_2015soc_file",
    "manifest_2015soc_pin",
    "hazard_registry_file",
    "hazard_registry_pin",
    "era5_gust_sha256.{iso}",
)
# the records of the consumed climate inputs: (key of the file name, key of the pin); the ERA5 gust registry has a fixed name
MANIFEST_RECORDS: tuple[tuple[str, str], ...] = (("manifest_file", "manifest_pin"), ("manifest_2015soc_file", "manifest_2015soc_pin"))
ERA5_REGISTRY = "era5_registry.json"
# the fields of a hazard registry entry that identify a crop; its local path and the path it was copied from are not among them
REGISTRY_FIELDS: tuple[str, ...] = ("gcm", "scenario", "variable", "country_code", "size_bytes", "source_sha256", "bias_adjustment")
# the fields of a manifest entry that identify a product; access time, local source path and download URL are not among them
MANIFEST_FIELDS: tuple[str, ...] = (
    "country", "gcm", "ghm", "scenario", "variable", "period", "soc", "bbox", "time_step", "spatial_resolution_deg", "isimip_file", "size_bytes", "sha256",
)
SUBSET: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("parameters", PARAMETER_SELECTORS),
    ("experiments", EXPERIMENT_SELECTORS),
    ("climate_acquisition", ACQUISITION_SELECTORS),
    ("fleet_risk", ("*",)),  # M1: association limits and the H1 / H2 rules
    ("supply_gap", ("*",)),  # M2: the nested fleet scenarios, the hours per year and the member contract
    ("adaptive_expansion", ("*",)),  # M3: the rules, the pooling modes, the cost, land and fleet axes and the arithmetic constants
)

# --- what version 7 adds -------------------------------------------------------------------------------------------------------------------------------

# every phase with a code fingerprint that does not only draw or format
SCIENTIFIC_PHASES: tuple[str, ...] = tuple(
    p for p in codefp.PHASE_CODE_ROOTS if p not in codefp.PRESENTATION_PHASES and p != "results_synthesis"
)
# observability, power and memory: they stop or report a run, they compute no result
OUTSIDE_MODULES = frozenset({"core.run_logging", "core.peak_memory", "core.power", "core.memory_guard", "core.memory_cap"})
OUTSIDE_PRESENTATION_EXTRA = frozenset({"viz.examples"})  # no phase reaches it
GENERATOR_MODULES: tuple[str, ...] = ("core.code_fingerprint", "core.config_fingerprint", "core.input_integrity", "core.preregistration")
GENERATOR_SCRIPTS: tuple[str, ...] = ("scripts/maintenance/preregistration_digest.py",)
MAINTENANCE_SCRIPTS: tuple[str, ...] = tuple(
    f"scripts/maintenance/{name}"
    for name in (
        "adopt_aligned_cache_keys.py",
        "build_output_guide.py",
        "prune_references.py",
        "publish_reference.py",
        "rebaseline_code_fingerprint.py",
        "rebaseline_config_fingerprint.py",
        "restamp_parquet2.py",
        "run_unattended.ps1",
        "seed_references.py",
        "stamp_manifest_hashes.py",
        "unattended_check.py",
        "unattended_resume.py",
    )
)
EXTRA_CONFIG_FILES: tuple[str, ...] = (
    "config/climate_acquisition_2015soc.yaml",
    "config/deferred_checks.yaml",
    "config/hypotheses.yaml",
    "config/official_scope.yaml",
    "config/phases.yaml",
)
ENVIRONMENT_PACKAGES: tuple[str, ...] = (
    "dask", "geopandas", "h5netcdf", "netCDF4", "numpy", "pandas", "pyarrow", "pydantic", "pyogrio", "pyproj", "PyYAML", "rasterio", "rioxarray",
    "scipy", "shapely", "xarray",
)

# `main.py`: the functions that only draw or format, and the one hook through which the scientific flow calls them
ENTRY_PRESENTATION_FUNCTIONS = frozenset(
    {"climate_maps_run", "lcoe_maps_run", "potential_maps_run", "results_synthesis_run", "overview_run", "thesis_phase_graph", "_draw_country_comparisons"}
)
ENTRY_PRESENTATION_HOOKS = frozenset({"_draw_country_comparisons"})
DRAWING_PHASES = codefp.PRESENTATION_PHASES | {"results_synthesis"}

# values that mark a country as a test fixture (`VerifiedValue.synthetic`): the guard ignores such a country
_SYNTHETIC_PROBES: tuple[str, ...] = (
    "countries.{iso}.technologies.*.capex_usd_per_kw",
    "countries.{iso}.technologies.*.discount_rate",
)


class PreregistrationError(RuntimeError):
    """The pre-registered subset is not the one in the tag `prereg-v2`, or the tag is not usable; the phase must not run."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def manifest_identity(path: Path) -> dict[str, Any]:
    """Schema version, number of entries and SHA-256 of the canonical content (`MANIFEST_FIELDS`) of the acquisition manifest at `path`."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = {rel: {field: entry.get(field) for field in MANIFEST_FIELDS} for rel, entry in doc.get("entries", {}).items()}
    version = doc.get("schema_version")
    return {"schema_version": version, "entries": len(entries), "content_sha256": _sha(_canonical({"schema_version": version, "entries": entries}))}


def registry_identity(path: Path) -> dict[str, Any]:
    """Number of entries and SHA-256 of the canonical content (`REGISTRY_FIELDS`) of the hazard registry at `path`."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = {key: {field: entry.get(field) for field in REGISTRY_FIELDS} for key, entry in doc.get("entries", {}).items()}
    return {"entries": len(entries), "content_sha256": _sha(_canonical(entries))}


def _acquisition(source: ConfigSource) -> dict[str, Any]:
    return _parse("climate_acquisition", source.text("climate_acquisition")) or {}


def _isimip_record(name: str, records_dir: Path | None) -> Path:
    return (records_dir or core_paths.fetched_raw("isimip3b", "")) / name


def _check_identity(path: Path, identity: Any, pin: Mapping[str, Any], label: str, pin_key: str) -> None:
    if not path.is_file():
        raise PreregistrationError(f"the {label} {path.name} is not on disk")
    live = identity(path)
    differing = sorted(k for k in live if live[k] != pin.get(k))
    if differing:
        raise PreregistrationError(f"the {label} {path.name} is not the pinned one: {', '.join(differing)} differ from `{pin_key}`")


def check_manifest_pin(source: ConfigSource, file_key: str, pin_key: str, path: Path | None = None) -> None:
    """Refuse when an acquisition manifest on disk is not the one pinned in the configuration under `pin_key`.

    Raises:
        PreregistrationError: the configuration pins no manifest, the manifest is absent, or its identity differs from the pin.
    """
    cfg = _acquisition(source)
    pin, name = cfg.get(pin_key), cfg.get(file_key)
    if not pin or not name:
        raise PreregistrationError(f"the climate acquisition configuration pins no manifest (`{file_key}` and `{pin_key}`)")
    _check_identity(path or _isimip_record(name, None), manifest_identity, pin, "acquisition manifest", pin_key)


def check_hazard_registry_pin(source: ConfigSource, path: Path | None = None) -> None:
    """Refuse when the hazard registry on disk is not the one of `hazard_registry_pin`.

    Raises:
        PreregistrationError: no pin, no registry on disk, or a different identity.
    """
    cfg = _acquisition(source)
    pin, name = cfg.get("hazard_registry_pin"), cfg.get("hazard_registry_file")
    if not pin or not name:
        raise PreregistrationError("the climate acquisition configuration pins no hazard registry (`hazard_registry_pin`)")
    _check_identity(path or _isimip_record(name, None), registry_identity, pin, "hazard registry", "hazard_registry_pin")


def pinned_gust_sha256(source: ConfigSource, iso: str) -> str:
    """The pinned SHA-256 of the ERA5 annual-maximum gust file of `iso`.

    Raises:
        PreregistrationError: the configuration pins none for `iso`.
    """
    sha = (_acquisition(source).get("era5_gust_sha256") or {}).get(iso)
    if not sha:
        raise PreregistrationError(f"the climate acquisition configuration pins no ERA5 gust file for {iso} (`era5_gust_sha256`)")
    return sha


def check_input_records(iso: str, source: ConfigSource, records_dir: Path | None = None) -> None:
    """Refuse when a record of the climate inputs of `iso` is not the pinned one: the two manifests, the hazard registry and the ERA5 gust entry.

    The data files are not read. `records_dir` holds all the records (tests); by default each is at its place under the raw data.

    Raises:
        PreregistrationError: a record is not pinned, is absent or differs from its pin.
    """
    cfg = _acquisition(source)
    for file_key, pin_key in MANIFEST_RECORDS:
        name = cfg.get(file_key)
        check_manifest_pin(source, file_key, pin_key, _isimip_record(name, records_dir) if name else None)
    name = cfg.get("hazard_registry_file")
    check_hazard_registry_pin(source, _isimip_record(name, records_dir) if name else None)
    path = (records_dir or core_paths.fetched_raw("era5", "_global")) / ERA5_REGISTRY
    if not path.is_file():
        raise PreregistrationError(f"the ERA5 registry {path.name} is not on disk")
    entry = json.loads(path.read_text(encoding="utf-8")).get("entries", {}).get(f"era5/{iso}/fg10") or {}
    if entry.get("reduced_sha256") != pinned_gust_sha256(source, iso):
        raise PreregistrationError(f"the ERA5 gust record of {iso} is not the pinned one (`era5_gust_sha256`)")


@lru_cache(maxsize=1024)
def _normalised_digest(text: str, schema: bool) -> str:
    """The digest of one source file as `code_fingerprint` takes it; cached by the content itself, so no digest of an older file is reused."""
    return hashlib.sha256(codefp.normalised_source(text, schema=schema).encode("utf-8")).hexdigest()


def _module_digests(names: Sequence[str], src: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in names:
        path = codefp._module_file(src, name)
        if path is None:
            out[name] = ABSENT
            continue
        out[name] = _normalised_digest(path.read_text(encoding="utf-8"), name in codefp.CONFIG_SCHEMA_MODULES)
    return out


def _closure_digest(phase: str, src: Path) -> str:
    """The value of `code_fingerprint.code_fingerprint(phase)` for a scientific phase, computed from the bytes on disk (no digest store)."""
    digest = hashlib.sha256()
    for name, sha in _module_digests(codefp.phase_modules(phase, src), src).items():
        digest.update(f"{name}:{sha}\n".encode())
    return digest.hexdigest()


def _is_drawing_spec(node: ast.expr) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "PhaseSpec"):
        return False
    return any(k.arg == "name" and isinstance(k.value, ast.Constant) and k.value.value in DRAWING_PHASES for k in node.keywords)


def scientific_entry_source(text: str, presentation: set[str]) -> tuple[str, set[str]]:
    """`main.py` without what only draws, and the names that left with it.

    What leaves: the functions of `ENTRY_PRESENTATION_FUNCTIONS`, the `PhaseSpec` of a drawing phase in a list and the imports of a presentation
    module. Everything else stays, so the phase order, the `requires` and `produces` of every other phase, the gates and the guards are in the digest.
    """
    removed: set[str] = set()

    class Strip(ast.NodeTransformer):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> Any:
            if node.name in ENTRY_PRESENTATION_FUNCTIONS:
                removed.add(node.name)
                return None
            return self.generic_visit(node)

        def visit_List(self, node: ast.List) -> Any:
            node.elts = [e for e in node.elts if not _is_drawing_spec(e)]
            return self.generic_visit(node)

        def visit_ImportFrom(self, node: ast.ImportFrom) -> Any:
            if not (node.module or "").startswith("geofrea"):
                return node
            module = node.module.removeprefix("geofrea").lstrip(".")
            kept = []
            for alias in node.names:
                if module in presentation or f"{module}.{alias.name}".lstrip(".") in presentation:
                    removed.add(alias.asname or alias.name)
                else:
                    kept.append(alias)
            if not kept:
                return ast.Pass()
            node.names = kept
            return node

    tree = Strip().visit(ast.parse(text))
    return ast.unparse(ast.fix_missing_locations(tree)), removed


def _imports_of(name: str, src: Path) -> set[str]:
    path = codefp._module_file(src, name)
    if path is None:
        return set()
    found = codefp._imported_modules(src, name, ast.parse(path.read_text(encoding="utf-8")))
    parts = name.split(".") if name else []
    return found | {".".join(parts[:i]) for i in range(len(parts))}


def module_partition(tree: Path = REPO_ROOT) -> dict[str, list[str]]:
    """Every module of `src/geofrea` under `tree`, in exactly one of `phases`, `wiring`, `generator`, `presentation`, `write_mechanics`, `outside`.

    `presentation` holds only modules that the drawing phases reach and that nothing else imports: not a scientific phase, not a wiring or generator
    module (infrastructure included) and not the scientific part of `main.py`.
    """
    src = tree / "src" / "geofrea"
    every = set(codefp._package_files(src, ""))
    scientific = {name for p in SCIENTIFIC_PHASES for name in codefp.phase_modules(p, src)}
    drawn = {name for p in codefp.PHASE_CODE_ROOTS if p not in SCIENTIFIC_PHASES for name in codefp.phase_modules(p, src)}
    generator = set(GENERATOR_MODULES) & every
    exempt = set(codefp.FINGERPRINT_EXEMPT_MODULES) & every
    outside = set(OUTSIDE_MODULES) & every
    presentation = ((drawn - scientific) | OUTSIDE_PRESENTATION_EXTRA) & every
    main = tree / "main.py"
    text = main.read_text(encoding="utf-8") if main.is_file() else ""
    while True:  # a module that anything computational imports is not presentation; repeated until nothing moves
        needed = set(codefp._imported_modules(src, "", ast.parse(scientific_entry_source(text, presentation)[0])))
        for name in every - presentation:
            needed |= _imports_of(name, src)
        taken = presentation & needed
        if not taken:
            break
        presentation -= taken
    phases = scientific - generator - exempt - outside
    wiring = every - phases - generator - presentation - exempt - outside
    groups = {
        "phases": phases,
        "wiring": wiring,
        "generator": generator,
        "presentation": presentation,
        "write_mechanics": exempt,
        "outside": outside - phases,
    }
    return {key: sorted(value) for key, value in groups.items()}


def _script_digests(paths: Sequence[str], tree: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for rel in paths:
        path = tree / rel
        if not path.is_file():
            out[rel] = ABSENT
            continue
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        out[rel] = _normalised_digest(text, False) if rel.endswith(".py") else _sha(text)
    return out


def _file_value(path: Path) -> Any:
    if not path.is_file():
        return ABSENT
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if path.name == "phases.yaml":
        return [entry for entry in doc["phases"] if entry["id"] not in DRAWING_PHASES]
    return doc


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def installed_distributions() -> dict[str, str]:
    """Name -> version of every distribution this process can import, but geofrea itself."""
    found = {_canonical_name(d.metadata["Name"]): d.version for d in metadata.distributions()}
    found.pop("geofrea", None)
    return found


def lock_differences(tree: Path = REPO_ROOT) -> list[str]:
    """Where the installed distributions are not the ones of the lock file of `tree` (empty when consistent; `[ABSENT]` without a lock file)."""
    lock = tree / LOCK_FILE
    if not lock.is_file():
        return [ABSENT]
    locked: dict[str, str] = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            locked[_canonical_name(name)] = version.split()[0]  # a hashed pin ends in a line continuation
    installed = installed_distributions()
    return [
        f"{name}: lock {locked.get(name, ABSENT)}, installed {installed.get(name, ABSENT)}"
        for name in sorted(set(locked) | set(installed))
        if locked.get(name) != installed.get(name)
    ]


def _package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return ABSENT


def environment_values(tree: Path = REPO_ROOT) -> dict[str, Any]:
    """The scientific environment of this process and the SHA-256 of the lock file of `tree` (`ABSENT` when there is none)."""
    import netCDF4
    import pyogrio
    import pyproj
    import rasterio
    import shapely

    lock = tree / LOCK_FILE
    native = {
        "gdal_rasterio": rasterio.__gdal_version__,
        "gdal_pyogrio": pyogrio.__gdal_version_string__,
        "geos": shapely.geos_version_string,
        "proj": pyproj.proj_version_str,
        "netcdf": str(netCDF4.__netcdf4libversion__),
        "hdf5": str(netCDF4.__hdf5libversion__),
    }
    return {
        "environment:python": platform.python_version(),
        "environment:platform": f"{sys.platform}-{platform.machine().lower()}",
        "environment:packages": {name: _package_version(name) for name in ENVIRONMENT_PACKAGES},
        "environment:native": native,
        "environment:lock_file": _sha(lock.read_text(encoding="utf-8").replace("\r\n", "\n")) if lock.is_file() else ABSENT,
        "environment:lock_mismatch": lock_differences(tree),
    }


def frozen_values(tree: Path = REPO_ROOT) -> dict[str, Any]:
    """The keys of version 7 that do not depend on the country: code, files, environment and generator of the repository at `tree`."""
    src = tree / "src" / "geofrea"
    values: dict[str, Any] = {f"code:{phase}": _closure_digest(phase, src) for phase in SCIENTIFIC_PHASES}
    partition = module_partition(tree)
    main = tree / "main.py"
    if main.is_file():
        entry, _ = scientific_entry_source(main.read_text(encoding="utf-8"), set(partition["presentation"]))
        values["code:entry_point"] = {"main.py": _normalised_digest(entry, False)}
    else:
        values["code:entry_point"] = {"main.py": ABSENT}
    values["code:wiring"] = _module_digests(partition["wiring"], src)
    values["code:maintenance"] = _script_digests(MAINTENANCE_SCRIPTS, tree)
    values["code:generator"] = {**_module_digests(partition["generator"], src), **_script_digests(GENERATOR_SCRIPTS, tree)}
    for rel in EXTRA_CONFIG_FILES:
        values[f"file:{rel}"] = _file_value(tree / rel)
    values.update(environment_values(tree))
    values["generator:algorithm"] = {
        "id": ALGORITHM_ID,
        "subset_version": SUBSET_VERSION,
        "code_fingerprint_algo_version": codefp.FINGERPRINT_ALGO_VERSION,
    }
    return values


def subset_values(
    iso: str,
    source: ConfigSource,
    tree: Path = REPO_ROOT,
    *,
    version: int = SUBSET_VERSION,
    frozen: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The key of the subset -> its value, for `iso`; a key the config lacks is `ABSENT`.

    `tree` is the repository whose code, files and lock file are frozen; `frozen` passes `frozen_values(tree)` already computed.

    Raises:
        ValueError: `version` is not in `SUPPORTED_VERSIONS`.
    """
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f"subset version {version} is not one of {SUPPORTED_VERSIONS}")
    values: dict[str, Any] = {}
    for file_key, selectors in SUBSET:
        doc = _parse(file_key, source.text(file_key))
        for selector in selectors:
            path = selector.replace(_ISO, iso)
            values[f"{file_key}:{path}"] = _select(doc, path) if doc is not None else ABSENT
    manifest_dir = getattr(source, "raw_inputs_dir", None)
    for name, sha in input_integrity.manifest_identities(iso, manifest_dir).items():
        values[f"raw_inputs:{name}"] = sha if sha is not None else ABSENT
    if version >= 7:
        for phase in SCIENTIFIC_PHASES:
            values[f"config_fingerprint:{phase}"] = config_fingerprint(phase, iso, source)
        values.update(frozen if frozen is not None else frozen_values(tree))
    return values


def key_digests(values: Mapping[str, Any]) -> dict[str, str]:
    """The SHA-256 of the canonical JSON of each value of the subset."""
    return {key: _sha(_canonical(value)) for key, value in values.items()}


def country_digest(values: Mapping[str, Any], version: int = SUBSET_VERSION) -> str:
    """The digest of the subset of one country."""
    return _sha(_canonical({"subset_version": version, "keys": dict(values)}))


def aggregate_digest(per_country: Mapping[str, str]) -> str:
    """The digest of the subset of every registered country: the SHA-256 of `{iso: country digest}`."""
    return _sha(_canonical(dict(per_country)))


def is_synthetic(iso: str, source: ConfigSource) -> bool:
    """True when the country's decision parameters are test values (`synthetic: true`): the guard ignores it."""
    doc = _parse("parameters", source.text("parameters"))
    if doc is None:
        return False
    for probe in _SYNTHETIC_PROBES:
        found = _select(doc, probe.replace(_ISO, iso))
        entries = found.values() if isinstance(found, dict) else []
        if any(isinstance(e, dict) and e.get("synthetic") is True for e in entries):
            return True
    return False


def registered_countries(source: ConfigSource) -> list[str]:
    """The countries of `parameters.json` that are not test fixtures, in file order."""
    doc = _parse("parameters", source.text("parameters")) or {}
    return [iso for iso in doc.get("countries", {}) if not is_synthetic(iso, source)]


@dataclass(frozen=True)
class SubsetDigests:
    """The digests of the live subset: per key and per country, and the aggregate."""

    keys: dict[str, dict[str, str]]  # iso -> key -> digest
    countries: dict[str, str]  # iso -> digest
    aggregate: str


def live_digests(
    countries: Sequence[str], source: ConfigSource, tree: Path = REPO_ROOT, *, version: int = SUBSET_VERSION
) -> SubsetDigests:
    """The digests of the subset of the configuration `source` holds and of the repository at `tree`, for `countries`."""
    keys: dict[str, dict[str, str]] = {}
    per_country: dict[str, str] = {}
    frozen = frozen_values(tree) if version >= 7 else None
    for iso in countries:
        values = subset_values(iso, source, tree, version=version, frozen=frozen)
        keys[iso] = key_digests(values)
        per_country[iso] = country_digest(values, version)
    return SubsetDigests(keys=keys, countries=per_country, aggregate=aggregate_digest(per_country))


def tag_message(digests: SubsetDigests, name: str = TAG_NAME) -> str:
    """The text of the annotated tag: the aggregate, the digest of each country and the digest of each key, one per line."""
    lines = [name, f"subset_version: {SUBSET_VERSION}", f"aggregate: {digests.aggregate}"]
    lines += [f"country {iso}: {digest}" for iso, digest in digests.countries.items()]
    for iso, by_key in digests.keys.items():
        lines += [f"key {iso} {key}: {digest}" for key, digest in by_key.items()]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class ParsedTag:
    """What the message of the tag says: the subset version, the aggregate, the digest of each country and of each key."""

    subset_version: int | None
    aggregate: str | None
    countries: dict[str, str]
    keys: dict[str, dict[str, str]]


_COUNTRY_LINE = re.compile(r"^country (\S+): ([0-9a-f]{64})$")
_KEY_LINE = re.compile(r"^key (\S+) (\S+): ([0-9a-f]{64})$")
_AGGREGATE_LINE = re.compile(r"^aggregate: ([0-9a-f]{64})$")
_VERSION_LINE = re.compile(r"^subset_version: (\d+)$")


def parse_tag_message(text: str) -> ParsedTag:
    """Read the message written by `tag_message`; a line that is none of its forms is ignored (a message may carry a free comment)."""
    version: int | None = None
    aggregate: str | None = None
    countries: dict[str, str] = {}
    keys: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        if m := _VERSION_LINE.match(line):
            version = int(m.group(1))
        elif m := _AGGREGATE_LINE.match(line):
            aggregate = m.group(1)
        elif m := _COUNTRY_LINE.match(line):
            countries[m.group(1)] = m.group(2)
        elif m := _KEY_LINE.match(line):
            keys.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    return ParsedTag(version, aggregate, countries, keys)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


def resolve_tag_name(repo: Path) -> str:
    """The tag that registers the subset now: the highest amendment `prereg-v2-a<N>` of the local repository, else `prereg-v2`.

    An amendment is a new annotated tag with its own digest, created by the owner's decision; the tag it amends stays as it is.
    """
    listed = _git(repo, "tag", "-l", "prereg-v2-a*")
    found = [(int(m.group(1)), line.strip()) for line in listed.stdout.splitlines() if (m := AMENDMENT_TAG.match(line.strip()))] if listed.returncode == 0 else []
    return max(found)[1] if found else TAG_NAME


def read_tag_message(repo: Path, name: str = TAG_NAME) -> str | None:
    """The message of the annotated tag `name` of the local repository `repo`, or None when the tag does not exist.

    Raises:
        PreregistrationError: the tag exists and is not an annotated tag (a lightweight tag carries no digest).
    """
    kind = _git(repo, "cat-file", "-t", f"refs/tags/{name}")
    if kind.returncode != 0:
        return None
    if kind.stdout.strip() != "tag":
        raise PreregistrationError(f"{name} is a lightweight tag: it must be an annotated tag whose message carries the digest of the subset")
    message = _git(repo, "tag", "-l", "--format=%(contents)", name)
    if message.returncode != 0:
        raise PreregistrationError(f"git could not read the message of the tag {name}: {message.stderr.strip()}")
    return message.stdout


def changed_keys(iso: str, live: SubsetDigests, tag: ParsedTag) -> list[str]:
    """The keys of `iso` whose digest differs from the tag (or that the tag does not list), sorted."""
    registered = tag.keys.get(iso, {})
    current = live.keys[iso]
    names = set(current) | set(registered)
    return sorted(key for key in names if current.get(key) != registered.get(key))


def verify(
    iso: str, source: ConfigSource, repo: Path, name: str | None = None, *, records_dir: Path | None = None, tree: Path = REPO_ROOT
) -> Preregistration | None:
    """The check of a decision phase on the data of `iso`.

    Returns None for a country whose parameters are `synthetic: true` (ignored: no tag is read), and otherwise the two digests that were compared.

    Raises:
        PreregistrationError: the tag is absent, is not annotated, does not list the country, or its digest differs from the live one; the message
            names the keys that changed; or a record of the climate inputs on disk is not the pinned one (`check_input_records`).
    """
    if is_synthetic(iso, source):
        return None
    name = name or resolve_tag_name(repo)
    message = read_tag_message(repo, name)
    if message is None:
        raise PreregistrationError(
            f"the decision phases on real data need the annotated tag {name}: it does not exist in {repo}. Until it exists the decision parameters are a draft."
        )
    tag = parse_tag_message(message)
    live = live_digests([iso], source, tree)
    digest_tag = tag.countries.get(iso)
    if digest_tag is None:
        raise PreregistrationError(f"the tag {name} does not register {iso}: its message lists {sorted(tag.countries)}")
    if tag.subset_version != SUBSET_VERSION:
        raise PreregistrationError(f"the tag {name} is of subset_version {tag.subset_version}, this code is {SUBSET_VERSION}")
    if live.countries[iso] != digest_tag:
        changed = changed_keys(iso, live, tag)
        raise PreregistrationError(
            f"the pre-registered subset of {iso} differs from the tag {name}: {', '.join(changed) if changed else 'no key differs, the digest does'}. "
            "A change after the tag is a deviation; it is not run and it is not rebaselined."
        )
    check_input_records(iso, source, records_dir)
    return Preregistration(digest_live=live.countries[iso], digest_tag=digest_tag)


def tag_conflict(
    countries: Sequence[str], source: ConfigSource, repo: Path, name: str | None = None, *, ignore_environment: bool = False, tree: Path = REPO_ROOT
) -> list[str] | None:
    """For `countries`, the keys that differ from the tag `name`; None when the tag does not exist, an empty list when the subset is the registered one.

    `ignore_environment` leaves the `environment:` values of this machine out (the lock file stays in): for a check on a machine that is not the
    registered run environment, such as the CI.
    """
    name = name or resolve_tag_name(repo)
    message = read_tag_message(repo, name)
    if message is None:
        return None
    tag = parse_tag_message(message)
    live = live_digests(countries, source, tree)
    out: list[str] = []
    for iso in countries:
        if iso not in tag.countries:
            out.append(f"{iso}: not registered in the tag")
        elif live.countries[iso] != tag.countries[iso]:
            changed = changed_keys(iso, live, tag)
            if ignore_environment and changed:
                changed = [k for k in changed if not k.startswith(ENVIRONMENT_PREFIX) or k == f"{ENVIRONMENT_PREFIX}lock_file"]
                out += [f"{iso} {key}" for key in changed]
            else:
                out += [f"{iso} {key}" for key in changed] or [f"{iso}: digest differs"]
    return out
