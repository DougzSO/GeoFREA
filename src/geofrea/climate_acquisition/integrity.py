"""Integrity of the ISIMIP3b files an F4 build consumes (METHODOLOGY M-F4-08), checked before anything is computed.

Each file is read in blocks and its SHA-256 compared with the one its record carries (the acquisition manifest, or the registry of the hazard crops).
Every build re-hashes: no size, modification time or earlier result stands in for the content.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from geofrea.core import preregistration as prereg
from geofrea.core.config_fingerprint import CONFIG_FILES, DiskConfigSource

from .config import CONFIG_PATH
from .manifest import sha256_file


class IntegrityError(RuntimeError):
    """A consumed file is absent, differs from its recorded SHA-256 or has none, or the manifest is not the pinned one."""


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


def check_pinned_manifest(iso: str, manifest_path: Path) -> None:
    """On a real country, refuse an acquisition manifest that is not the one of `manifest_pin`; a `synthetic: true` country has no pin.

    Raises:
        IntegrityError: the manifest is absent or its identity differs from the pin.
    """
    config_dir = CONFIG_PATH.parent
    source = DiskConfigSource({key: config_dir / name for key, name in CONFIG_FILES.items()}, config_dir / "turbines")
    if prereg.is_synthetic(iso, source):
        return
    try:
        prereg.check_acquisition_manifest(source, manifest_path)
    except prereg.PreregistrationError as exc:
        raise IntegrityError(str(exc)) from exc
