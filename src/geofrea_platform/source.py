"""Guarded reading of the official round (V3-05).

The exporter reads only the official round named in `outputs/official_round.json`: the id is checked, the hashes of its official products are
checked against the disk, and every table it reads is checked against the SHA-256 of `outputs/DATASET_INDEX.json`. A table that has a key in the
manifest of the country is read through `ArtifactReader` (which checks the manifest hash and the schema version) and then checked against the
index as well. Any difference stops the export (`SourceError`).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pandas as pd


class SourceError(RuntimeError):
    """The round is not the official one, or a source file differs from what the index and the round record."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class RoundSource:
    """The official round of one data directory.

    Args:
        data_dir: The `GEOFREA_DATA_DIR` (read only).
        expected_round: The round id the caller asks for; another id in `official_round.json` raises `SourceError`.
        countries: Countries to read (default: those of the round).
    """

    def __init__(
        self, data_dir: Path, expected_round: str, countries: list[str] | None = None
    ) -> None:
        self.data_dir = Path(data_dir)
        self.outputs = self.data_dir / "outputs"
        round_file = self.outputs / "official_round.json"
        if not round_file.is_file():
            raise SourceError(f"{round_file} is absent")
        info = json.loads(round_file.read_text(encoding="utf-8"))
        self.round_id: str = info["invocation_id"]
        if self.round_id != expected_round:
            raise SourceError(f"the official round is {self.round_id}, not {expected_round}")
        if not info.get("complete") or info.get("dirty") or info.get("problems"):
            raise SourceError("the round is not complete and clean")
        self.methodology_version: str = info["methodology_version"]
        self.code_commit: str = info["git_commit"]
        self.countries: list[str] = sorted(countries or info["countries"])
        unknown = set(self.countries) - set(info["countries"])
        if unknown:
            raise SourceError(f"{sorted(unknown)} are not in the official round")
        for rel, expected in info["official_products"].items():
            path = self.outputs / rel
            if not path.is_file() or _sha256(path) != expected:
                raise SourceError(f"official product {rel} is absent or changed")
        index = json.loads((self.outputs / "DATASET_INDEX.json").read_text(encoding="utf-8"))
        self._index: dict[str, str] = {}
        for phases in index["countries"].values():
            for entries in phases.values():
                for entry in entries:
                    self._index[entry["path"]] = entry["sha256"]
        os.environ["GEOFREA_DATA_DIR"] = str(self.data_dir)
        self.read_log: dict[str, str] = {}

    def _check(self, rel: str) -> Path:
        path = self.outputs / rel
        recorded = self._index.get(rel)
        if recorded is None:
            raise SourceError(f"{rel} is not in DATASET_INDEX.json")
        if not path.is_file():
            raise SourceError(f"{rel} is absent")
        found = _sha256(path)
        if found != recorded:
            raise SourceError(f"{rel} differs from the SHA-256 of DATASET_INDEX.json")
        self.read_log[rel] = found
        return path

    def table(
        self,
        iso: str,
        phase: str,
        name: str,
        artifact_key: str | None = None,
        columns: list[str] | None = None,
    ) -> pd.DataFrame:
        """Parquet table `name` of `phase`, verified. `artifact_key` reads it through the manifest when the manifest registers it."""
        rel = f"{iso}/{phase}/data/{name}"
        path = self._check(rel)
        if artifact_key is not None:
            from geofrea.core.artifact_reader import ArtifactReader

            reader = ArtifactReader(iso, manifest_file=self.outputs / iso / "manifest.json")
            if reader.has(artifact_key):
                via_reader = reader.path(artifact_key)
                if via_reader.resolve() != path.resolve():
                    raise SourceError(f"artifact {artifact_key} of {iso} is not {rel}")
        return pd.read_parquet(path, columns=columns)

    def file(self, rel: str) -> Path:
        """Path of any indexed file of the round (a figure, for example), verified against the SHA-256 of DATASET_INDEX.json."""
        return self._check(rel)

    def sha256(self, rel: str) -> str:
        return self.read_log[rel]
