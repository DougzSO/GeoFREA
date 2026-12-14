"""Integrity gate of the raw inputs pinned in `config/raw_inputs/` (METHODOLOGY M-F4-09; OQ-140).

The manifests list, per country, every file a phase reads that is not one of the climate files pinned under M-F7-13: path relative to the data
root (or to the repository), SHA-256, size, class (`computational`, `validation`; `document` entries are provenance only and are not gated),
consuming phases and whether the hash was recorded by an earlier run or acquisition (`historical`) or was first taken for the manifest
(`prospective`: it says nothing about what an earlier run read).

`InputVerifier.verify` checks the entries of the phases asked for. It refuses an absent file, a different SHA-256, a file the manifest does not
list that a discovery pattern, the layer registry or the configuration points to, and a country without a manifest. It never writes a manifest.

Modes:
    plan    reads nothing; the caller reports the resume as pending.
    cached  development and tests: a file whose path, size and `mtime_ns` are in the cache is not read again. Metadata, not a proof of content.
    full    official runs and the pre-registration digest: every file is read (8 MB blocks); the cache is written and never trusted.

A file is hashed at most once per process and mode, whatever the number of phases that consume it. A file replaced between this check and its
reading by a phase is not detected (L-300).

This module is wiring, like the orchestrator: no phase imports it, so it moves no code fingerprint, and `config/raw_inputs/` is not among the
configuration files of a phase fingerprint.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from geofrea.core.atomic_io import write_text_atomic

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
MANIFEST_DIR = REPO_ROOT / "config" / "raw_inputs"
MANIFEST_NAMES: tuple[str, ...] = ("common", "{iso}", "documents")
CACHE_NAME = "input_gate_cache.json"
BLOCK = 8 * 1024 * 1024
MODES: tuple[str, ...] = ("plan", "cached", "full")
GATED_CLASSES: tuple[str, ...] = ("computational", "validation")


class InputGateError(RuntimeError):
    """One or more raw inputs are not the pinned ones; `failures` holds one message per file."""

    def __init__(self, iso: str, failures: Sequence[str]) -> None:
        self.iso = iso
        self.failures = list(failures)
        super().__init__(f"{iso}: {len(self.failures)} raw input(s) refused by the integrity gate:\n  " + "\n  ".join(self.failures))


@dataclass
class GateReport:
    """What one call checked: files, their bytes, how many were read, how many were taken from the metadata cache."""

    mode: str
    files: int = 0
    bytes: int = 0
    read: int = 0
    cached: int = 0
    presence_only: int = 0
    seconds: float = 0.0

    def __str__(self) -> str:
        how = f"{self.read} read" + (f", {self.cached} by metadata only (not a proof of content)" if self.cached else "")
        return f"{self.files} files, {self.bytes / 1e9:.2f} GB, {how}, {self.presence_only} presence only"


def has_manifest(iso: str, manifest_dir: Path | None = None) -> bool:
    return ((manifest_dir or MANIFEST_DIR) / f"{iso}.json").is_file()


def load_manifest(name: str, manifest_dir: Path | None = None) -> dict[str, Any] | None:
    path = (manifest_dir or MANIFEST_DIR) / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def manifest_sha256(name: str, manifest_dir: Path | None = None) -> str | None:
    """SHA-256 of the canonical JSON of the manifest (independent of line endings and layout); None when it is absent."""
    doc = load_manifest(name, manifest_dir)
    if doc is None:
        return None
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def manifest_identities(iso: str, manifest_dir: Path | None = None) -> dict[str, str | None]:
    """The identity of every manifest that enters the pre-registered subset of `iso`."""
    return {name.format(iso=iso): manifest_sha256(name.format(iso=iso), manifest_dir) for name in MANIFEST_NAMES}


def entries_of(iso: str, manifest_dir: Path | None = None) -> list[dict[str, Any]]:
    """The gated entries of `iso`: its own and the shared ones that name it.

    Raises:
        InputGateError: the country has no manifest.
    """
    own, common = load_manifest(iso, manifest_dir), load_manifest("common", manifest_dir)
    if own is None or common is None:
        raise InputGateError(iso, [f"no input manifest for {iso} in config/raw_inputs/: its raw inputs are not pinned"])
    shared = [e for e in common["entries"] if iso in e.get("countries", [iso])]
    return [e for e in (*own["entries"], *shared) if e["class"] in GATED_CLASSES]


def gated_phases(iso: str, manifest_dir: Path | None = None) -> frozenset[str]:
    """The phases that consume at least one pinned input of `iso`; empty for a country without a manifest."""
    if not has_manifest(iso, manifest_dir):
        return frozenset()
    return frozenset(p for e in entries_of(iso, manifest_dir) for p in e["phases"])


def _data_path(value: str, data_root: Path) -> Path:
    return data_root / value[5:] if value.startswith("data:") else Path(value)


@dataclass
class InputVerifier:
    """Verifies pinned inputs; one instance per process and mode, so a file shared by phases is read once."""

    data_root: Path
    mode: str
    repo_root: Path = REPO_ROOT
    manifest_dir: Path | None = None
    cache_path: Path | None = None
    _memo: dict[Path, str] = field(default_factory=dict)
    _cache: dict[str, str] | None = None

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"unknown input gate mode {self.mode!r}: one of {MODES}")
        if self.cache_path is None:
            self.cache_path = self.data_root / "interim" / CACHE_NAME

    def _cache_entries(self) -> dict[str, str]:
        if self._cache is None:
            try:
                self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}
        return self._cache

    def _sha256(self, path: Path, root: str, report: GateReport) -> str:
        if path in self._memo:
            return self._memo[path]
        stat = path.stat()
        key = f"{path}|{stat.st_size}|{stat.st_mtime_ns}"
        sha = self._cache_entries().get(key) if self.mode == "cached" else None
        if sha is None:
            if root == "repo":  # a versioned text file: a checkout may change its line endings, not its content
                sha = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            else:
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    while block := handle.read(BLOCK):
                        digest.update(block)
                sha = digest.hexdigest()
            report.read += 1
            self._cache_entries()[key] = sha
        else:
            report.cached += 1
        self._memo[path] = sha
        return sha

    def _path(self, entry: Mapping[str, Any]) -> Path:
        return (self.repo_root if entry["root"] == "repo" else self.data_root) / entry["path"]

    def _unlisted(
        self, iso: str, phases: frozenset[str] | None, listed: set[str], registry: Path | None, configured: Iterable[tuple[str, Path]]
    ) -> list[str]:
        def known(path: Path) -> bool:
            try:
                return path.relative_to(self.data_root).as_posix() in listed
            except ValueError:
                return False

        found: list[tuple[str, Path]] = []
        for rule in (load_manifest(iso, self.manifest_dir) or {}).get("discovery", []):
            consumers = [p for p in rule["phases"] if phases is None or p in phases]
            if consumers:
                found += [(", ".join(consumers), p) for p in self.data_root.glob(rule["glob"]) if p.is_file()]
        if registry is not None and registry.is_file():
            layers = json.loads(registry.read_text(encoding="utf-8"))
            layers = layers.get("layers", layers) if isinstance(layers, dict) else layers
            for layer in layers.values() if isinstance(layers, dict) else layers:
                for value in layer.get("paths") or ([layer["path"]] if layer.get("path") else []):
                    found.append((f"layer {layer.get('layer_name')}", _data_path(value, self.data_root)))
        found += [(phase, path) for phase, path in configured if (phases is None or phase in phases) and path.is_file()]
        return sorted({f"{p}: consumed and not listed in the manifest (consumer: {who})" for who, p in found if not known(p)})

    def verify(
        self,
        iso: str,
        phases: Iterable[str] | None = None,
        *,
        registry: Path | None = None,
        configured: Iterable[tuple[str, Path]] = (),
    ) -> GateReport:
        """Check the pinned inputs of `iso` that `phases` consume (None: every computational and validation entry).

        Raises:
            InputGateError: a file is absent, differs or is not listed, or the country has no manifest.
        """
        report = GateReport(mode=self.mode)
        if self.mode == "plan":
            return report
        start = time.perf_counter()
        wanted = None if phases is None else frozenset(phases)
        entries = entries_of(iso, self.manifest_dir)
        failures = self._unlisted(iso, wanted, {e["path"] for e in entries if e["root"] == "data"}, registry, configured)
        for entry in entries:
            consumers = entry["phases"] if wanted is None else [p for p in entry["phases"] if p in wanted]
            if wanted is not None and not consumers:
                continue
            who = ", ".join(consumers) or "no phase (validation)"
            path = self._path(entry)
            if not path.is_file():
                failures.append(f"{entry['path']}: absent (expected {entry['sha256']}; consumer: {who})")
                continue
            if entry.get("check") == "presence":
                report.presence_only += 1
                continue
            sha = self._sha256(path, entry["root"], report)
            report.files += 1
            report.bytes += path.stat().st_size
            if sha != entry["sha256"]:
                failures.append(f"{entry['path']}: expected {entry['sha256']}, found {sha} (consumer: {who})")
        report.seconds = time.perf_counter() - start
        if report.read:
            write_text_atomic(self.cache_path, json.dumps(self._cache_entries(), sort_keys=True))
        if failures:
            raise InputGateError(iso, failures)
        return report


_VERIFIERS: dict[tuple[str, str], InputVerifier] = {}


def shared_verifier(data_root: Path, mode: str) -> InputVerifier:
    """The verifier of the process for `data_root` and `mode`."""
    key = (str(data_root), mode)
    if key not in _VERIFIERS:
        _VERIFIERS[key] = InputVerifier(data_root=Path(data_root), mode=mode)
    return _VERIFIERS[key]
