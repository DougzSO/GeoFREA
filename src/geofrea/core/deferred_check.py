"""Deferred content check of a country against a reference manifest (COMMAND 80; D-core-050).

The performance work of COMMANDS 75 to 77 changed how the phases compute, not what they compute. For PRT every artifact of F1 to F5 was proved equal by
content hash; for IND and BRA the proof is made by this check, the first time the pipeline runs those phases on the new code. `config/deferred_checks.yaml`
names, per country, the manifest saved before the change (the reference) and the phases to check. Each time a listed phase is *executed* (a phase that
only resumes from its manifest entry proves nothing about the new code), the content hash of each of its artifacts is compared with the reference:

  IDENTICO           every artifact has the hash of the reference
  EXPLICADO          some differ, and the configuration the phase reads changed between the reference and now (`config_fingerprint`): the
                     difference is the one the change of configuration is expected to cause (BRA F5: `wind_cf_integral` exact -> table)
  EXPLICADO_REVISAR  some differ, with no change of configuration, but the artifact is named in `expected` of the country: it carries no result and
                     its difference is explained in the file (BRA `audit_report`); it is flagged for a manual look
  EQUIVALENTE        some differ in hash, and each of them is a raster that has a reference file (the reference store, `core.reference_store`) and is equal to it
                     within the tolerance of CONVENTIONS (`core.equivalence`: |d| <= 1e-6 |ref| + 1e-9, same grid, same missing pixels): a last-bit
                     difference of a float, decided by the numbers and not by an entry in `expected` (COMMAND 91). A JSON summary is equivalent too when it
                    differs from a kept one that names no file with a scale suffix only by the suffix of the active scale on the file names it records
                    (`core.scale`); a kept file is looked up under the name of the artifact and under that name without the suffix of the active scale
  DIFERENTE          some differ with no change of configuration and no entry in `expected`: the run stops before the phases that follow and
                     the artifacts, the probable cause (`suspects` of the phase) and the reference are written in the report

An entry of `expected` is pinned to the reference it was declared against: it records the `reference_run` (a run_id of the store) and counts only while that round
is the reference of the country (`reference_run: latest` resolves to the last accepted round). When `latest` moves on, the entry is expired: it explains nothing,
the gate warns, and `scripts/maintenance/list_expired_expected.py` lists what can be removed from the file.

The report is `outputs/<ISO>/deferred_check.json`, kept between runs: a phase that has a verdict other than DIFERENTE is settled and is not compared
again (a later change of data or code is not an error of this check); one that has DIFERENTE is compared again at its next execution. The overall
verdict is DIFERENTE, PENDENTE (a listed phase has not run yet), REVISAR, EQUIVALENTE or IDENTICO. Removing a country from the file retires its check.
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from geofrea.core.atomic_io import replace_durable
from geofrea.core.reference_store import ReferenceStore, StoreConfig
from geofrea.core.scale import SCALE_SUFFIX, active_scale, summary_file_name, unscaled_name

logger = logging.getLogger(__name__)

REPORT_NAME = "deferred_check.json"
SETTLED = ("IDENTICO", "EQUIVALENTE", "EXPLICADO", "EXPLICADO_REVISAR")
MAX_LISTED = 8


def content_of(entry: dict) -> str:
    """The canonical content hash of a manifest artifact entry (the hash of the bytes where it has none)."""
    return entry.get("content_sha256") or entry["sha256"]


def compare_artifacts(before: dict, after: dict, phases: list[str] | None = None) -> dict:
    """Per artifact of `phases`: IDENTICO, DIFERENTE, AUSENTE_ANTES or AUSENTE_DEPOIS, and whether the phase's configuration changed.

    `before` and `after` are manifests as dictionaries (`artifacts` and `phases`).
    """
    wanted = set(phases) if phases is not None else None
    keys = sorted(k for k, e in {**before["artifacts"], **after["artifacts"]}.items() if wanted is None or e["phase"] in wanted)
    rows = {}
    for key in keys:
        old, new = before["artifacts"].get(key), after["artifacts"].get(key)
        phase = (new or old)["phase"]
        if old is None:
            status = "AUSENTE_ANTES"
        elif new is None:
            status = "AUSENTE_DEPOIS"
        else:
            status = "IDENTICO" if content_of(old) == content_of(new) else "DIFERENTE"
        rows[key] = {"phase": phase, "status": status, "before": old and content_of(old), "after": new and content_of(new)}
    config_changed = {
        p: before["phases"][p].get("config_fingerprint") != after["phases"][p].get("config_fingerprint")
        for p in {r["phase"] for r in rows.values()}
        if p in before["phases"] and p in after["phases"]
    }
    for row in rows.values():
        row["config_changed"] = bool(config_changed.get(row["phase"]))
    return rows


@dataclass(frozen=True)
class CountryCheck:
    """The check of one country, as `config/deferred_checks.yaml` states it."""

    iso: str
    baseline: Path | None  # the manifest of the reference, or None when it is the round `reference_run` of the store (`baseline: latest` in the yaml)
    baseline_label: str
    phases: tuple[str, ...]
    expected: dict[str, str] = field(default_factory=dict)  # artifact key -> why its difference is accepted
    expected_pins: dict[str, str] = field(default_factory=dict)  # artifact key -> the run_id of the reference it was declared against
    suspects: dict[str, str] = field(default_factory=dict)  # phase -> probable cause of an unexplained difference
    reference_run: str = "latest"  # the round of the reference store whose files the rasters are compared with: a run_id, or `latest` (the last accepted)


def parse_expected(iso: str, spec: dict) -> tuple[dict[str, str], dict[str, str]]:
    """`(reasons, pins)` of the `expected` block of a country.

    An entry is a text (the reason; its pin is the country's `expected_reference_run`) or a mapping `{reason, reference_run}`. An entry with no pin is refused: it
    would hold for every later reference.
    """
    default = spec.get("expected_reference_run")
    reasons: dict[str, str] = {}
    pins: dict[str, str] = {}
    for key, value in (spec.get("expected") or {}).items():
        if isinstance(value, dict):
            reason, pin = value.get("reason"), value.get("reference_run", default)
        else:
            reason, pin = value, default
        if not reason or not pin:
            raise ValueError(f"{iso}: the `expected` entry {key!r} needs a reason and the reference_run it was declared against (expected_reference_run)")
        reasons[str(key)] = str(reason)
        pins[str(key)] = str(pin)
    return reasons, pins


def load_checks(yaml_path: Path, data_root: Path) -> dict[str, CountryCheck]:
    """The checks of `yaml_path` (none when the file is absent); the baseline paths are relative to the data root."""
    if not Path(yaml_path).is_file():
        return {}
    raw = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or {}
    suspects = {str(k): str(v) for k, v in (raw.get("suspects") or {}).items()}
    checks = {}
    for iso, spec in (raw.get("countries") or {}).items():
        from_store = str(spec["baseline"]) == "latest"
        reasons, pins = parse_expected(str(iso).upper(), spec)
        checks[str(iso).upper()] = CountryCheck(
            iso=str(iso).upper(),
            baseline=None if from_store else Path(data_root) / str(spec["baseline"]),
            baseline_label=str(spec.get("label", "references/" + str(spec.get("reference_run", "latest")) if from_store else spec["baseline"])),
            phases=tuple(spec["phases"]),
            expected=reasons,
            expected_pins=pins,
            suspects=suspects,
            reference_run=str(spec.get("reference_run", "latest")),
        )
    return checks


def load_store(yaml_path: Path, data_root: Path) -> ReferenceStore:
    """The reference store of `data_root`, configured by the `reference_store` block of `yaml_path` (what to keep; defaults when the block is absent)."""
    raw = {}
    if Path(yaml_path).is_file():
        raw = (yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or {}).get("reference_store") or {}
    defaults = StoreConfig()
    config = StoreConfig(
        suffixes=tuple(raw.get("suffixes", defaults.suffixes)),
        raster_phases=tuple(raw.get("raster_phases", defaults.raster_phases)),
    )
    return ReferenceStore(Path(data_root) / str(raw.get("root", "references")), config)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    replace_durable(tmp, path)


_WIND_LAYER = re.compile(r"(weibull_a|weibull_k|air_density)_\d+m")


def reference_names(key: str, after: Path, iso: str) -> list[str]:
    """The file names under which the reference of artifact `key` (the file `after`) can be kept, in order.

    The same name (the aligned layers `<ISO>_<layer>_aligned.tif`), that name without the suffix of the active scale (a reference that has none) and, for
    the resource layers of F2b, the aligned layer they are a copy of
    (M-F2b-04: the values are kept, only the missing pixels take the F2b nodata): `pvout_kwh_kwp_day` is `<ISO>_solar_aligned.tif` and
    `weibull_a_100m` is `<ISO>_wind_weibull_a_100m_aligned.tif`.
    """
    if after.name == summary_file_name():  # the same name in every phase: by the folder of the phase, or the file named after the key
        return [f"{after.parent.name}/{after.name}", f"{key}.json"]
    names = list(dict.fromkeys((after.name, _without_active_suffix(after.name))))
    layer = key.split("/", 1)[1] if key.startswith("siting/") else None
    if layer == "pvout_kwh_kwp_day":
        names.append(f"{iso}_solar_aligned.tif")
    elif layer is not None and _WIND_LAYER.fullmatch(layer):
        names.append(f"{iso}_wind_{layer}_aligned.tif")
    return names


def reference_file(key: str, after: Path, iso: str, find: Callable[[str], Path | None]) -> Path | None:
    """The kept file that `after` (the file of artifact `key`) is to be compared with, or None; `find(name)` looks a file name up in the store."""
    for name in reference_names(key, after, iso):
        found = find(name)
        if found is not None:
            return found
    return None


def _strings(node: Any):
    """Every text value of a parsed JSON document."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, (dict, list)):
        for child in node.values() if isinstance(node, dict) else node:
            yield from _strings(child)


_BASE_FILE_NAME = re.compile(r"[^\s]+\.[A-Za-z][A-Za-z0-9]*")  # no blank, and an extension that starts with a letter


def _without_active_suffix(text: str) -> str:
    """The text without the suffix of the active scale when it is a file name or a path to one (its last component has no blank and has an
    extension); every other text, and the suffix of any other scale, is left as it is.
    """
    if not _BASE_FILE_NAME.fullmatch(re.split(r"[\\/]", text)[-1]):
        return text
    stem, _, extension = text.rpartition(".")
    return f"{stem.removesuffix(SCALE_SUFFIX[active_scale().scale_id])}.{extension}"


def _without_suffix(node: Any) -> Any:
    """The document with the suffix of the active scale removed from the file names among its text values."""
    if isinstance(node, str):
        return _without_active_suffix(node)
    if isinstance(node, dict):
        return {key: _without_suffix(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_without_suffix(value) for value in node]
    return node


def same_but_for_the_suffix(reference: Path, after: Path) -> bool:
    """Whether the JSON file `after` is the document of `reference`, which names no file with a scale suffix, once the suffix of the active scale
    is removed from the file names among the texts of `after`. Every other value must be equal; a file that cannot be read as JSON is not.
    """
    try:
        old, new = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (reference, after))
    except (OSError, ValueError):
        return False
    if any(unscaled_name(text) != text for text in _strings(old)):
        return False
    return json.dumps(old, sort_keys=True) == json.dumps(_without_suffix(new), sort_keys=True)


class DeferredCheck:
    """The check of one country; `Orchestrator` calls `after_phase` each time a phase has been executed."""

    def __init__(self, check: CountryCheck, report_path: Path, store: ReferenceStore | None = None) -> None:
        self.check = check
        self.report_path = Path(report_path)
        self.store = store
        self._baseline: dict | None = None

    def _load_report(self) -> dict:
        if self.report_path.is_file():
            try:
                report = json.loads(self.report_path.read_text(encoding="utf-8"))
                if report.get("baseline") == self.check.baseline_label:
                    return report
                logger.info("%s was made against %s, not %s; the check starts again", self.report_path, report.get("baseline"), self.check.baseline_label)
            except (OSError, ValueError):
                logger.warning("%s is unreadable; the check starts again", self.report_path)
        return {"country": self.check.iso, "baseline": self.check.baseline_label, "phases": {}}

    def reference_run_id(self) -> str | None:
        """The run_id the check compares with now (`latest` resolved), or None when the baseline is a manifest outside the store or there is no store."""
        if self.check.baseline is not None or self.store is None:
            return None
        return self.store.resolve(self.check.iso, self.check.reference_run)

    def expired_expected(self) -> dict[str, str]:
        """The entries of `expected` declared against a reference that is no longer the one compared with: key -> the run_id they were declared against."""
        current = self.reference_run_id()
        if self.check.baseline is not None or self.store is None:
            return {}
        return {k: pin for k, pin in self.check.expected_pins.items() if pin != current}

    def active_expected(self) -> dict[str, str]:
        """The entries of `expected` that count now: key -> reason."""
        expired = self.expired_expected()
        return {k: v for k, v in self.check.expected.items() if k not in expired}

    def _baseline_path(self) -> Path | None:
        if self.check.baseline is not None:
            return self.check.baseline
        return None if self.store is None else self.store.manifest_path(self.check.iso, self.check.reference_run)

    def _baseline_manifest(self) -> dict | None:
        path = self._baseline_path()
        if self._baseline is None and path is not None and path.is_file():
            self._baseline = json.loads(path.read_text(encoding="utf-8"))
        return self._baseline

    @staticmethod
    def _after_view(manifest: Any, phase: str) -> dict:
        """The artifacts and the configuration fingerprint of `phase` in the manifest of the run, in the shape `compare_artifacts` reads."""
        artifacts = {
            key: {"phase": e.phase, "content_sha256": e.content_sha256, "sha256": e.sha256, "path": e.path}
            for key, e in manifest.artifacts.items()
            if e.phase == phase
        }
        return {"artifacts": artifacts, "phases": {phase: {"config_fingerprint": manifest.phases[phase].config_fingerprint}}}

    def _by_tolerance(self, manifest: Any, keys: list[str]) -> tuple[dict[str, dict], dict[str, dict]]:
        """Compare the rasters among `keys` that have a reference file with it by tolerance, and the JSON files with it apart from the scale suffix:
        (the equivalent ones, every comparison of rasters and the equivalent JSON files).

        An artifact with no reference file, or that is neither, is not decided here and stays among the differences nobody explained.
        """
        equivalent: dict[str, dict] = {}
        compared: dict[str, dict] = {}
        if self.store is None or self.store.resolve(self.check.iso, self.check.reference_run) is None:
            return equivalent, compared
        from geofrea.core.equivalence import compare_rasters

        for key in keys:
            entry = manifest.artifacts.get(key)
            if entry is None:
                continue
            after = Path(entry.path.resolve())
            if after.suffix.lower() not in (".tif", ".tiff", ".json"):
                continue
            reference = reference_file(key, after, self.check.iso, lambda name: self.store.find(self.check.iso, self.check.reference_run, name))
            if reference is None:
                continue
            if after.suffix.lower() == ".json":
                if same_but_for_the_suffix(reference, after):
                    equivalent[key] = compared[key] = {"equivalent": True, "rule": "scale suffix", "reference": reference.name}
                continue
            result = compare_rasters(reference, after).as_dict()
            result["reference"] = reference.name
            compared[key] = result
            if result["equivalent"]:
                equivalent[key] = result
        return equivalent, compared

    def verdicts(self) -> dict[str, str]:
        """The verdict of each listed phase in the report on disk (a phase not yet compared is absent)."""
        phases = self._load_report()["phases"]
        return {p: phases[p]["verdict"] for p in self.check.phases if p in phases}

    def blocked_phases(self) -> list[str]:
        """The listed phases whose verdict is DIFERENTE: a round with one of them is not accepted."""
        return [p for p, v in self.verdicts().items() if v == "DIFERENTE"]

    def after_phase(self, manifest: Any, phase: str) -> str | None:
        """Compare the artifacts of the phase that has just been executed with the reference; the message of an unexplained difference, else None."""
        if phase not in self.check.phases:
            return None
        report = self._load_report()
        if report["phases"].get(phase, {}).get("verdict") in SETTLED:
            return None
        baseline = self._baseline_manifest()
        if baseline is None:
            report["phases"][phase] = {"verdict": "SEM_REFERENCIA", "checked_at": _now(), "note": f"the reference {self.check.baseline_label} does not exist"}
            logger.warning("deferred check %s/%s: the reference manifest %s does not exist; nothing compared", self.check.iso, phase, self.check.baseline_label)
            self._finish(report)
            return None
        if phase not in baseline["phases"]:
            report["phases"][phase] = {"verdict": "SEM_REFERENCIA", "checked_at": _now(), "note": "the phase is not in the reference manifest"}
            self._finish(report)
            return None

        expected = self.active_expected()
        expired = {k: p for k, p in self.expired_expected().items()}
        rows = compare_artifacts(baseline, self._after_view(manifest, phase), [phase])
        different = {k: r for k, r in rows.items() if r["status"] in ("DIFERENTE", "AUSENTE_DEPOIS")}
        with_config = sorted(k for k, r in different.items() if r["config_changed"])
        accepted = sorted(k for k, r in different.items() if not r["config_changed"] and k in expected)
        unexplained = sorted(k for k, r in different.items() if not r["config_changed"] and k not in expected)
        equivalent, compared = self._by_tolerance(manifest, unexplained)
        unexplained = [k for k in unexplained if k not in equivalent]
        verdict = (
            "DIFERENTE" if unexplained else "EXPLICADO_REVISAR" if accepted else "EXPLICADO" if with_config else "EQUIVALENTE" if equivalent else "IDENTICO"
        )
        entry = {
            "verdict": verdict,
            "checked_at": _now(),
            "code_fingerprint": manifest.phases[phase].code_fingerprint,
            "n_artifacts": len(rows),
            "n_identico": sum(r["status"] == "IDENTICO" for r in rows.values()),
            "different_with_config_change": with_config,
            "different_expected": {k: expected[k] for k in accepted},
            "expired_expected": sorted(k for k in expired if k in different),  # differences that an expired entry would have explained
            "different_equivalent": equivalent,
            "different_unexplained": {
                k: {"before": rows[k]["before"], "after": rows[k]["after"], "status": rows[k]["status"], **({"comparison": compared[k]} if k in compared else {})}
                for k in unexplained
            },
            "new": sorted(k for k, r in rows.items() if r["status"] == "AUSENTE_ANTES"),
        }
        if expired:
            logger.warning(
                "deferred check %s/%s: %d entries of `expected` were declared against an earlier reference and no longer count (the reference is now %s): %s. "
                "Run scripts/maintenance/list_expired_expected.py; remove them from config/deferred_checks.yaml.",
                self.check.iso, phase, len(expired), self.reference_run_id(), ", ".join(sorted(expired)[:MAX_LISTED]) + (" ..." if len(expired) > MAX_LISTED else ""),
            )
        message = None
        if unexplained:
            cause = self.check.suspects.get(phase, "not listed in config/deferred_checks.yaml: compare the code of the phase with the reference revision")
            entry["probable_cause"] = cause
            listed = ", ".join(unexplained[:MAX_LISTED]) + (f" (and {len(unexplained) - MAX_LISTED} more)" if len(unexplained) > MAX_LISTED else "")
            message = (
                f"deferred check {self.check.iso}/{phase}: {len(unexplained)} of {len(rows)} artifacts differ from the reference "
                f"{self.check.baseline_label} with no change of configuration to explain them: {listed}. Probable cause: {cause}. "
                f"The phases after {phase} did not run; the report is {self.report_path}."
            )
            stale = sorted(set(unexplained) & set(expired))
            if stale:
                message += f" {len(stale)} of them have an entry in `expected` declared against an earlier reference, which no longer counts: {', '.join(stale[:MAX_LISTED])}."
        report["phases"][phase] = entry
        self._finish(report)
        return message

    def _finish(self, report: dict) -> None:
        verdicts = [report["phases"].get(p, {}).get("verdict") for p in self.check.phases]
        if "DIFERENTE" in verdicts:
            overall = "DIFERENTE"
        elif any(v not in SETTLED for v in verdicts):
            overall = "PENDENTE"
        elif "EXPLICADO_REVISAR" in verdicts:
            overall = "REVISAR"
        elif "EQUIVALENTE" in verdicts:
            overall = "EQUIVALENTE"
        else:
            overall = "IDENTICO"
        report["verdict"] = overall
        report["updated_at"] = _now()
        report["pending"] = [p for p, v in zip(self.check.phases, verdicts) if v not in SETTLED]
        _write_json(self.report_path, report)
        logger.info("deferred check %s: %s (pending: %s)", self.check.iso, overall, ", ".join(report["pending"]) or "none")


def seed_from_comparison(check: CountryCheck, report_path: Path, comparison: dict, manifest: dict, source: str) -> list[str]:
    """Record as settled the phases that an earlier comparison with the same reference found IDENTICO, so the pipeline does not compare them again.

    `comparison` is an `unattended_check.json` (`artifacts` with `phase` and `status`, `phases` with `status`) made against the reference of `check`;
    `manifest` is the manifest of the country after that comparison (it holds the code fingerprint the phase ran with). A phase is recorded only if
    it is listed in `check`, ended `success` and every one of its artifacts was IDENTICO; the others stay pending. Returns the phases recorded.
    """
    guard = DeferredCheck(check, report_path)
    report = guard._load_report()
    recorded = []
    for row in comparison.get("phases", []):
        phase = row["phase"]
        if phase not in check.phases or row.get("status") != "success":
            continue
        rows = [a for a in comparison["artifacts"].values() if a["phase"] == phase]
        if not rows or any(a["status"] != "IDENTICO" for a in rows):
            continue
        if report["phases"].get(phase, {}).get("verdict") in SETTLED:
            continue
        report["phases"][phase] = {
            "verdict": "IDENTICO",
            "checked_at": _now(),
            "code_fingerprint": manifest["phases"][phase].get("code_fingerprint"),
            "n_artifacts": len(rows),
            "n_identico": len(rows),
            "different_with_config_change": [],
            "different_expected": {},
            "different_unexplained": {},
            "new": [],
            "source": source,
        }
        recorded.append(phase)
    guard._finish(report)
    return recorded



class PublicationRefused(ValueError):
    """The gate of a publication stopped it; `summary` is the record of what the gate found (it is not written anywhere)."""

    def __init__(self, message: str, summary: dict) -> None:
        super().__init__(message)
        self.summary = summary


@dataclass(frozen=True)
class PublicationGate:
    """What the gate found for the phases of a round about to become the reference (COMMAND 137, OQ-080).

    It answers to `verdicts` and `blocked_phases` like a `DeferredCheck`, which is what `ReferenceStore.publish_state` asks of it.
    """

    iso: str
    reference_run: str | None
    first: bool
    phases: dict[str, dict]  # phase -> the entry `after_phase` wrote (verdict, counts, ...)
    without_reference: tuple[str, ...]  # the phases that have no comparison and that the caller allowed
    refused: tuple[str, ...]  # the reasons, empty when the publication may go on
    gated_at: str

    def verdicts(self) -> dict[str, str]:
        return {p: e["verdict"] for p, e in self.phases.items()}

    def blocked_phases(self) -> list[str]:
        return [p for p, v in self.verdicts().items() if v == "DIFERENTE"]

    def summary(self) -> dict:
        """The record kept in the index of the reference: the verdict of every phase of the round and what explains it."""
        verdicts = self.verdicts()
        return {
            "country": self.iso,
            "gated_at": self.gated_at,
            "reference_run": self.reference_run,
            "first_reference": self.first,
            "verdicts": verdicts,
            "counts": {v: sum(1 for x in verdicts.values() if x == v) for v in sorted(set(verdicts.values()))},
            "phases": {
                p: {
                    "verdict": e["verdict"],
                    "n_artifacts": e.get("n_artifacts"),
                    "n_identico": e.get("n_identico"),
                    "different_with_config_change": e.get("different_with_config_change", []),
                    "different_expected": e.get("different_expected", {}),
                    "different_equivalent": sorted(e.get("different_equivalent", {})),
                    "different_unexplained": sorted(e.get("different_unexplained", {})),
                    "new": e.get("new", []),
                    "note": e.get("note"),
                }
                for p, e in self.phases.items()
            },
            "allowed_without_reference": list(self.without_reference),
        }


def gate_for_publication(
    iso: str,
    manifest: Any,
    store: ReferenceStore,
    yaml_path: Path,
    data_root: Path,
    *,
    first: bool = False,
    without_reference: tuple[str, ...] = (),
) -> PublicationGate:
    """Compare EVERY phase of the manifest that ended `success` with the reference of the country; nothing is skipped and nothing is written to the data root.

    The gate of the pipeline (`DeferredCheck.after_phase`) does not compare again a phase whose verdict is settled and compares only the phases the yaml lists.
    This one starts from an empty report, so a settled verdict of an earlier round counts for nothing, and takes all the phases of the round. The entries of
    `expected` and the `suspects` of the country (when the yaml lists it) are used as the gate of the pipeline uses them: an entry pinned to the reference of
    now leaves the phase EXPLICADO_REVISAR. The publication is refused (the reasons are in `refused`) when:

    - a phase is DIFERENTE;
    - a phase has no comparison (`SEM_REFERENCIA`: the phase is not in the reference round) and is not named in `without_reference`;
    - `first` is set and the country already has a reference, or `first` is not set and there is none (the first publication is explicit);
    - the manifest has no phase that ended `success`.
    """
    iso = iso.upper()
    phases = sorted(name for name, entry in manifest.phases.items() if entry.status == "success")
    listed = load_checks(yaml_path, data_root).get(iso)
    check = (
        replace(listed, phases=tuple(phases))
        if listed is not None
        else CountryCheck(iso=iso, baseline=None, baseline_label="references/latest", phases=tuple(phases))
    )
    with tempfile.TemporaryDirectory() as tmp:
        gate = DeferredCheck(check, Path(tmp) / REPORT_NAME, store)
        for phase in phases:
            gate.after_phase(manifest, phase)
        report = gate._load_report()
        entries = {p: report["phases"][p] for p in phases if p in report["phases"]}
        reference_run = gate.reference_run_id()
    refused: list[str] = []
    if not phases:
        refused.append("no phase of the manifest ended success")
    exists = True if check.baseline is not None else store.resolve(iso, check.reference_run) is not None
    if first and exists:
        refused.append(f"--first was given but {iso} already has a reference ({reference_run}); publish without --first")
    if not first and not exists:
        refused.append(f"{iso} has no reference round to compare with; the first publication is explicit (--first)")
    allowed = tuple(sorted(p for p in without_reference if entries.get(p, {}).get("verdict") == "SEM_REFERENCIA"))
    for phase in phases:
        verdict = entries.get(phase, {}).get("verdict")
        if verdict == "DIFERENTE":
            unexplained = sorted(entries[phase].get("different_unexplained", {}))
            refused.append(f"{phase}: DIFERENTE ({len(unexplained)} artifacts: {', '.join(unexplained[:MAX_LISTED])})")
        elif verdict not in SETTLED and not (verdict == "SEM_REFERENCIA" and (first or phase in allowed)):
            refused.append(f"{phase}: no comparison ({verdict or 'not compared'}); name it in --allow-without-reference if it is new")
    return PublicationGate(
        iso=iso,
        reference_run=reference_run,
        first=first,
        phases=entries,
        without_reference=tuple(phases) if first else allowed,
        refused=tuple(refused),
        gated_at=_now(),
    )


def publish_with_gate(
    manifest: Any,
    manifest_path: Path,
    store: ReferenceStore,
    yaml_path: Path,
    data_root: Path,
    *,
    note: str,
    first: bool = False,
    without_reference: tuple[str, ...] = (),
) -> tuple[Path | None, PublicationGate]:
    """Run the gate over every phase of the round and, if it passes, keep the round as the reference with the summary of the verdicts in its index.

    This is the only way the reference moves (OQ-080): the pipeline no longer publishes by itself. Raises `PublicationRefused` (nothing is written) when the
    gate refuses, and the `ValueError` of the store for a phase of the manifest that failed.
    """
    gate = gate_for_publication(manifest.country_code, manifest, store, yaml_path, data_root, first=first, without_reference=without_reference)
    if gate.refused:
        raise PublicationRefused(f"{manifest.country_code}: publication refused: " + "; ".join(gate.refused), gate.summary())
    run_dir = store.publish_state(manifest, manifest_path, gate, evidence={"note": note, "gate": gate.summary()})
    return run_dir, gate


def for_country(iso: str, yaml_path: Path, data_root: Path, outputs_dir: Path) -> DeferredCheck | None:
    """The check of `iso` when `yaml_path` lists it, None otherwise; it reads the reference rasters from the store of `data_root`."""
    check = load_checks(yaml_path, data_root).get(iso.upper())
    if check is None:
        return None
    return DeferredCheck(check, Path(outputs_dir) / iso.upper() / REPORT_NAME, load_store(yaml_path, data_root))
