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

The decision rules and thresholds of the new phases enter the subset when they are designed (METHODOLOGY M-F7-13); the tag is created only after that.

The subset digest moves no phase fingerprint: this module is read by `main.py` and the orchestrator hook, not by a phase.

The digest of a country is the SHA-256 of the canonical JSON (`sort_keys`, separators `(",", ":")`, `default=str`) of `{"subset_version", "keys"}`, where `keys` maps
each key of the subset, as `<file>:<selector with the country>`, to its validated value (the values the phases receive, `config_fingerprint._validated`). The
digest of one key is the SHA-256 of the canonical JSON of its value. The aggregate digest is that of `{iso: country digest}`.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geofrea.core import input_integrity
from geofrea.core import paths as core_paths
from geofrea.core.config_fingerprint import ABSENT, ConfigSource, _parse, _select
from geofrea.core.orchestrator import Preregistration

TAG_NAME = "prereg-v2"
SUBSET_VERSION = 6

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


def subset_values(iso: str, source: ConfigSource) -> dict[str, Any]:
    """The key of the subset (`<file>:<selector>` with the country) -> its validated value, for `iso`; a key the config lacks is `ABSENT`."""
    values: dict[str, Any] = {}
    for file_key, selectors in SUBSET:
        doc = _parse(file_key, source.text(file_key))
        for selector in selectors:
            path = selector.replace(_ISO, iso)
            values[f"{file_key}:{path}"] = _select(doc, path) if doc is not None else ABSENT
    manifest_dir = getattr(source, "raw_inputs_dir", None)
    for name, sha in input_integrity.manifest_identities(iso, manifest_dir).items():
        values[f"raw_inputs:{name}"] = sha if sha is not None else ABSENT
    return values


def key_digests(values: Mapping[str, Any]) -> dict[str, str]:
    """The SHA-256 of the canonical JSON of each value of the subset."""
    return {key: _sha(_canonical(value)) for key, value in values.items()}


def country_digest(values: Mapping[str, Any]) -> str:
    """The digest of the subset of one country."""
    return _sha(_canonical({"subset_version": SUBSET_VERSION, "keys": dict(values)}))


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


def live_digests(countries: Sequence[str], source: ConfigSource) -> SubsetDigests:
    """The digests of the subset of the configuration `source` holds, for `countries`."""
    keys: dict[str, dict[str, str]] = {}
    per_country: dict[str, str] = {}
    for iso in countries:
        values = subset_values(iso, source)
        keys[iso] = key_digests(values)
        per_country[iso] = country_digest(values)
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
    iso: str, source: ConfigSource, repo: Path, name: str = TAG_NAME, *, records_dir: Path | None = None
) -> Preregistration | None:
    """The check of a decision phase on the data of `iso`.

    Returns None for a country whose parameters are `synthetic: true` (ignored: no tag is read), and otherwise the two digests that were compared.

    Raises:
        PreregistrationError: the tag is absent, is not annotated, does not list the country, or its digest differs from the live one; the message
            names the keys that changed; or a record of the climate inputs on disk is not the pinned one (`check_input_records`).
    """
    if is_synthetic(iso, source):
        return None
    message = read_tag_message(repo, name)
    if message is None:
        raise PreregistrationError(
            f"the decision phases on real data need the annotated tag {name}: it does not exist in {repo}. Until it exists the decision parameters are a draft."
        )
    tag = parse_tag_message(message)
    live = live_digests([iso], source)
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


def tag_conflict(countries: Sequence[str], source: ConfigSource, repo: Path, name: str = TAG_NAME) -> list[str] | None:
    """For `countries`, the keys that differ from the tag `name`; None when the tag does not exist, an empty list when the subset is the registered one."""
    message = read_tag_message(repo, name)
    if message is None:
        return None
    tag = parse_tag_message(message)
    live = live_digests(countries, source)
    out: list[str] = []
    for iso in countries:
        if iso not in tag.countries:
            out.append(f"{iso}: not registered in the tag")
        elif live.countries[iso] != tag.countries[iso]:
            out += [f"{iso} {key}" for key in changed_keys(iso, live, tag)] or [f"{iso}: digest differs"]
    return out
