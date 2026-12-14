"""Integrity of the ISIMIP3b files an F4 build consumes (METHODOLOGY M-F4-08), checked before anything is computed.

Each file is read in blocks and its SHA-256 compared with the one its record carries (an acquisition manifest, the registry of the hazard crops or
the pin of the ERA5 gust file). A build verifies before it computes, and a phase about to be resumed from the run manifest verifies through its input
gate: no size, modification time or earlier result stands in for the content.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from geofrea.core import preregistration as prereg
from geofrea.core.config_fingerprint import CONFIG_FILES, DiskConfigSource
from geofrea.data_acquisition.era5_registry import Era5Registry

from .config import CONFIG_PATH
from .manifest import sha256_file


class IntegrityError(RuntimeError):
    """A consumed file is absent, differs from its recorded SHA-256 or has none, or its record is not the pinned one."""


def verify_files(expected: Mapping[Path, str | None]) -> int:
    """Hash every file of `expected` (path -> recorded SHA-256) and return how many were checked.

    Raises:
        IntegrityError: one message that names every file that is absent, has no recorded SHA-256 or differs from it.
    """
    problems: list[str] = []
    for path, sha in sorted(expected.items()):
        if not path.is_file():
            problems.append(f"{path}: absent")
        elif not sha:
            problems.append(f"{path}: no recorded sha256, it cannot be verified")
        elif sha256_file(path) != sha:
            problems.append(f"{path}: sha256 differs from the recorded one")
    if problems:
        raise IntegrityError(f"{len(problems)} of {len(expected)} consumed file(s) failed the integrity check:\n" + "\n".join(problems))
    return len(expected)


def _source() -> DiskConfigSource:
    config_dir = CONFIG_PATH.parent
    return DiskConfigSource({key: config_dir / name for key, name in CONFIG_FILES.items()}, config_dir / "turbines")


def _pinned(iso: str, check: Callable[..., object], *args: object) -> None:
    """Run a pin check of `core.preregistration` on a real country; a `synthetic: true` country has no pin."""
    source = _source()
    if prereg.is_synthetic(iso, source):
        return
    try:
        check(source, *args)
    except prereg.PreregistrationError as exc:
        raise IntegrityError(str(exc)) from exc


def check_pinned_manifest(iso: str, manifest_path: Path, pin_key: str = "manifest_pin") -> None:
    """On a real country, refuse an acquisition manifest that is not the pinned one (`manifest_pin` or `manifest_2015soc_pin`).

    Raises:
        IntegrityError: the manifest is absent or its identity differs from the pin.
    """
    file_key = next(file for file, pin in prereg.MANIFEST_RECORDS if pin == pin_key)
    _pinned(iso, prereg.check_manifest_pin, file_key, pin_key, manifest_path)


def check_pinned_hazard_registry(iso: str, registry_path: Path) -> None:
    """On a real country, refuse a hazard registry that is not the one of `hazard_registry_pin`.

    Raises:
        IntegrityError: the registry is absent or its identity differs from the pin.
    """
    _pinned(iso, prereg.check_hazard_registry_pin, registry_path)


def gust_sha256(iso: str, registry_path: Path) -> str | None:
    """The SHA-256 the ERA5 gust file of `iso` must have: the pinned one, or for a synthetic country the one its registry records.

    Raises:
        IntegrityError: a real country has no pinned value.
    """
    source = _source()
    if prereg.is_synthetic(iso, source):
        entry = Era5Registry.load(registry_path).entries.get(f"era5/{iso}/fg10")
        return entry.reduced_sha256 if entry else None
    try:
        return prereg.pinned_gust_sha256(source, iso)
    except prereg.PreregistrationError as exc:
        raise IntegrityError(str(exc)) from exc
