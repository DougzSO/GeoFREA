"""Configuration fingerprint of a phase (manifest 2.5, A-02).

A phase is resumed from the manifest only while the configuration it reads is the one it ran with. The fingerprint of a phase is the
SHA-256 of the parts of the config files that the phase reads (`PHASE_CONFIG_SCOPE`), parsed and serialised in a canonical form: a
comment, the order of keys or a change in a section the phase does not read leave it unchanged; a change of any value it reads, or
of a power-curve file, gives another one.

The values are those the phase receives: each file is validated by its schema and the sections are taken from the validated model with the
defaults resolved (COMMAND 61). A field added to a schema with a default changes the fingerprint of the phases that read that section and of
no other, and so does a changed default; the schema modules are therefore not in the code fingerprint (`code_fingerprint.CONFIG_SCHEMA_MODULES`).
`countries` and `published_potential` have no schema and enter as parsed.

A scope names top-level sections (or dotted paths, `*` standing for every child of a mapping) of a file: a new key in a section a phase reads is read by
it. When a phase begins to read another section, the scope is edited here and `test_config_fingerprint.py` checks that every
registered phase has a scope and every section named exists in the file.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import yaml

from geofrea.config_models.audit import AuditConfig
from geofrea.core.config_schemas import ExperimentsFile, TechnologiesFile
from geofrea.core.schemas import ParametersFile, SettingsFile

ABSENT = "<absent>"
WHOLE = "*"

# file key -> file name in config/ (the `paths` of `config_fingerprint` maps the same keys to the files actually read)
CONFIG_FILES = {
    "experiments": "experiments.yaml",
    "parameters": "parameters.json",
    "audit": "audit.yaml",
    "technologies": "technologies.yaml",
    "settings": "settings.yaml",
    "countries": "countries.yaml",
    "published_potential": "published_potential.yaml",
    "fleet_risk": "fleet_risk.yaml",
    "supply_gap": "supply_gap.yaml",
    "adaptive_expansion": "adaptive_expansion.yaml",
    "climate_evaluation": "climate_evaluation.yaml",
    "climate_acquisition": "climate_acquisition.yaml",
}
TURBINES = "turbines"  # directory of the reference power curves; every file in it is part of the fingerprint

_ISO = "{iso}"
_V2_ACQUISITION = ["gcms", "scenarios", "future_window", "extra_future_windows", "manifest_file", "manifest_pin"]


def _scope(**files: list[str]) -> dict[str, list[str]]:
    return dict(files)


# phase -> {file key -> sections read}; `{iso}` is replaced by the country code, `*` is the whole file, `turbines` the curve directory.
PHASE_CONFIG_SCOPE: dict[str, dict[str, list[str]]] = {
    "data_acquisition": _scope(countries=[_ISO]),
    "data_quality_audit": _scope(
        audit=["layers", "resolution_tolerance", "country_overrides"],
        experiments=[
            "land_availability.technologies.*.slope_max_pct"
        ],  # the strictest slope limit of the range (M-F1b)
    ),
    "grid_alignment": _scope(
        settings=["geospatial"],
        # the substation thresholds of the country (`_build_grid_alignment_inputs`); COMMAND 127, defect 1
        parameters=[
            f"countries.{_ISO}.connection.poi_voltage_threshold_kv",
            f"countries.{_ISO}.connection.poi_sensitivity_threshold_kv",
        ],
    ),
    "external_inputs": _scope(experiments=["gcm_ensemble"]),
    "siting_layers": _scope(),
    "land_eligibility": _scope(
        experiments=["land_availability"],
        # the reference project and the power density that give the area of the minimum cluster (`_project_area_km2`) and the PVCZ points and
        # their lookup distance (`_zone_source`); COMMAND 127, defect 1
        parameters=[
            f"countries.{_ISO}.connection.reference_project_mw",
            f"countries.{_ISO}.technologies.*.power_density_mw_per_km2",
        ],
        settings=["geospatial.pvcz_csv", "geospatial.pvcz_max_distance_km"],
    ),
    # the ISIMIP3b chain also reads the members and windows of its acquisition file
    "climate_forcing": _scope(experiments=["gcm_ensemble"], climate_acquisition=_V2_ACQUISITION),
    "hazard_context": _scope(
        experiments=["gcm_ensemble", "hazard_indicators"],
        climate_acquisition=[*_V2_ACQUISITION, "hazard_registry_pin", f"era5_gust_sha256.{_ISO}"],
    ),
    # the ensemble, the windows and the soc of the phase are constants of `hydrology_forcing.contracts` (code fingerprint); the only file keys are
    # the pins of the two manifests it reads
    "hydrology_forcing": _scope(climate_acquisition=["manifest_pin", "manifest_2015soc_pin"]),
    # M1: the association limits, the radius and the H1 / H2 rules (`config/fleet_risk.yaml`), the GEM country name, and for the solar and wind
    # components the parameters F5 reads (`gamma`, `eta_loss`, `hub_height_m`) with the registry entry and the reference curve of the two technologies
    "fleet_risk": _scope(
        fleet_risk=[WHOLE],
        countries=[_ISO],
        technologies=["solar", "wind"],
        parameters=[f"countries.{_ISO}"],
        settings=["wind_cf_integral"],
        turbines=[WHOLE],
    ),
    # M2: its own registered file (`config/supply_gap.yaml`: scenarios, hours, reference) and the parameters that its reference capacity factors read (the same
    # as M1: `eta_loss`, `hub_height_m`, the registry entry and the reference curve); the sensitivities arrive through the manifest of M1
    "supply_gap": _scope(
        supply_gap=[WHOLE],
        countries=[_ISO],
        technologies=["solar", "wind"],
        parameters=[f"countries.{_ISO}"],
        settings=["wind_cf_integral"],
        turbines=[WHOLE],
    ),
    # M3: its own registered file (`config/adaptive_expansion.yaml`: axes and arithmetic constants) and the registered scenarios of M2 that define the fleet overlap
    # audit; the potential, the cost and the gap arrive through the manifests of F5, F6 and M2, so no parameter of those phases is read here
    "adaptive_expansion": _scope(
        adaptive_expansion=[WHOLE],
        supply_gap=[WHOLE],
        countries=[_ISO],
    ),
    # F7: its own file (the member matrix and the metric catalogue); every number arrives through the manifests of F5, M1, M2 and M3
    "climate_evaluation": _scope(climate_evaluation=[WHOLE]),
    "climate_maps": _scope(settings=["figures"]),
    "technical_potential": _scope(
        technologies=[WHOLE],
        parameters=[f"countries.{_ISO}"],
        experiments=["gcm_ensemble", "land_availability"],
        audit=["derived_ranges", "country_overrides"],  # country_overrides: siting_layers/sanity.py (OQ-085)
        settings=["run.technologies", "wind_cf_integral"],
        turbines=[WHOLE],
    ),
    "lcoe_modeling": _scope(
        technologies=[WHOLE],
        parameters=[f"countries.{_ISO}"],
        experiments=["uncertain_parameters", "land_availability", "windows"],
        settings=["run.technologies"],
    ),
    "external_validation": _scope(
        technologies=[WHOLE],
        experiments=["external_validation", "land_availability"],
        published_potential=[WHOLE],
        settings=["run.technologies"],
    ),
    "lcoe_maps": _scope(
        experiments=["windows", "gcm_ensemble"],
        settings=["figures", "run.technologies"],
    ),
    "potential_maps": _scope(
        technologies=[WHOLE],  # the maps recompute the capacity factor and the potential per technology (OQ-085)
        parameters=[f"countries.{_ISO}.technologies"],
        experiments=["absolute_maps"],
        settings=["figures", "run.technologies", "wind_cf_integral"],
    ),
    "results_synthesis": _scope(
        technologies=[WHOLE],
        parameters=[WHOLE],
        experiments=[
            "land_availability",
            "thesis_figures",
            "uncertain_parameters",
            "windows",
        ],
        settings=["run.technologies"],
    ),
    "overview": _scope(settings=["figures"]),
}


class ConfigSource(Protocol):
    """Where the config files are read from: the disk, or any other store (a git revision, for an audit)."""

    def text(self, key: str) -> str | None:
        """Text of the file `key` (a key of CONFIG_FILES), or None when it does not exist."""

    def turbine_files(self) -> dict[str, bytes]:
        """Name and bytes of every file of the power-curve directory."""


class DiskConfigSource:
    """The config files at the paths the pipeline reads (`paths` maps CONFIG_FILES keys to files)."""

    def __init__(self, paths: Mapping[str, Path], turbines_dir: Path | None = None) -> None:
        self._paths = {k: Path(v) for k, v in paths.items()}
        self._turbines = Path(turbines_dir) if turbines_dir is not None else None

    def text(self, key: str) -> str | None:
        path = self._paths.get(key)
        return path.read_text(encoding="utf-8") if path is not None and path.is_file() else None

    def turbine_files(self) -> dict[str, bytes]:
        if self._turbines is None or not self._turbines.is_dir():
            return {}
        return {p.name: p.read_bytes() for p in sorted(self._turbines.iterdir()) if p.is_file()}


def _validated(key: str, raw: Any) -> Any:
    """`raw` as its schema holds it: validated, defaults resolved, as plain JSON values (files without a schema: as parsed)."""
    if key == "experiments":
        return ExperimentsFile.model_validate(raw).model_dump(mode="json")
    if key == "parameters":
        return ParametersFile.model_validate(raw).model_dump(mode="json")
    if key == "settings":
        return SettingsFile.model_validate(raw).model_dump(mode="json")
    if key == "audit":
        return AuditConfig.model_validate(raw).model_dump(mode="json")
    if key == "technologies":  # the loader wraps the bare mapping of the file
        return TechnologiesFile.model_validate({"technologies": raw}).model_dump(mode="json")[
            "technologies"
        ]
    return raw


@lru_cache(maxsize=64)
def _parse_text(key: str, text: str) -> str:
    raw = json.loads(text) if CONFIG_FILES[key].endswith(".json") else yaml.safe_load(text)
    return json.dumps(_validated(key, raw), sort_keys=True, default=str)


def _parse(key: str, text: str | None) -> Any:
    if text is None:
        return None
    return json.loads(_parse_text(key, text))


def _select(doc: Any, path: str) -> Any:
    """The value at the dotted `path` of `doc`, or ABSENT when a step is missing; a step `*` takes every child of a mapping."""
    if path == WHOLE:
        return doc
    node = doc
    steps = path.split(".")
    for i, step in enumerate(steps):
        if not isinstance(node, Mapping):
            return ABSENT
        if step == WHOLE:
            rest = ".".join(steps[i + 1 :])
            return {key: _select(child, rest) if rest else child for key, child in node.items()}
        if step not in node:
            return ABSENT
        node = node[step]
    return node


def phase_config_payload(
    phase: str, country_code: str, source: ConfigSource, scope: Mapping[str, list[str]] | None = None
) -> dict[str, Any]:
    """The values behind the fingerprint of `phase`: file key -> {selector: value}.

    `scope` replaces the scope of the phase (the fingerprint it had before a scope change: `core.config_rebaseline`); None is the scope of the code.

    Raises:
        KeyError: `phase` has no entry in PHASE_CONFIG_SCOPE (a registered phase must declare what it reads).
    """
    if scope is None:
        scope = PHASE_CONFIG_SCOPE[phase]
    payload: dict[str, Any] = {}
    for key, selectors in scope.items():
        if key == TURBINES:
            payload[key] = {
                name: hashlib.sha256(data).hexdigest()
                for name, data in sorted(source.turbine_files().items())
            }
            continue
        doc = _parse(key, source.text(key))
        payload[key] = {
            selector.replace(_ISO, country_code): _select(doc, selector.replace(_ISO, country_code))
            for selector in selectors
        }
    return payload


def config_fingerprint(
    phase: str, country_code: str, source: ConfigSource, scope: Mapping[str, list[str]] | None = None
) -> str:
    """SHA-256 of the configuration `phase` reads for `country_code` (canonical JSON of `phase_config_payload`)."""
    blob = json.dumps(
        phase_config_payload(phase, country_code, source, scope),
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
