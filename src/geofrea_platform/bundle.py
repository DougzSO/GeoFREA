"""Validation of a bundle folder against the contract, and the manifest of the synthetic bundle (V3-04).

`validate_bundle` returns the list of problems, empty when the bundle is valid. It checks every file against its model, the manifest
(listed files, sizes, SHA-256) and the links between files (metric and boundaries against the registry).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ValidationError

from geofrea_platform.contract import (
    CONTRACT_VERSION,
    Boundaries,
    CellLayers,
    ClimateFigures,
    ClimateLayers,
    CountryTables,
    FileEntry,
    Limitations,
    Manifest,
    Parameters,
    RegionOutlines,
    Registry,
    SourceEntry,
    SupplyBins,
    WorldFleet,
    WorldMetric,
)

MODELS: dict[str, type[BaseModel]] = {
    "registry.json": Registry,
    "world_metric.json": WorldMetric,
    "world_fleet.json": WorldFleet,
    "boundaries.json": Boundaries,
    "parameters.json": Parameters,
    "limitations.json": Limitations,
}
REQUIRED = (
    "registry.json",
    "world_metric.json",
    "world_fleet.json",
    "boundaries.json",
    "manifest.json",
)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(path: Path, model: type[BaseModel]) -> tuple[BaseModel | None, list[str]]:
    try:
        return model.model_validate_json(path.read_bytes()), []
    except ValidationError as exc:
        return None, [f"{path.name}: {err['loc']} {err['msg']}" for err in exc.errors()]
    except ValueError as exc:
        return None, [f"{path.name}: {exc}"]


def _check_cell_layers(folder: Path, layers: CellLayers | ClimateLayers) -> list[str]:
    """Binary files of the layers: size, increasing in-grid index, finite values."""
    problems: list[str] = []
    index_path = folder / layers.index_file
    if not index_path.is_file():
        return [f"{layers.index_file}: missing"]
    index = np.fromfile(index_path, dtype="<i4")
    if index.size != layers.n_cells:
        problems.append(f"{layers.index_file}: {index.size} entries, {layers.n_cells} expected")
    elif index.size and (
        index[0] < 0 or index[-1] >= layers.rows * layers.cols or (np.diff(index) <= 0).any()
    ):
        problems.append(f"{layers.index_file}: the index is not increasing inside the grid")
    for layer in layers.layers:
        path = folder / layer.file
        if not path.is_file():
            problems.append(f"{layer.file}: missing")
            continue
        values = np.fromfile(path, dtype="<f4")
        if values.size != layers.n_cells:
            problems.append(f"{layer.file}: {values.size} values, {layers.n_cells} expected")
        elif not np.isfinite(values).all():
            problems.append(
                f"{layer.file}: a value is not finite (a missing value is the null value of the layer)"
            )
    if isinstance(layers, CellLayers) and not (folder / layers.supply_bins_file).is_file():
        problems.append(f"{layers.supply_bins_file}: missing")
    return problems


def _check_climate(folder: Path, figures: ClimateFigures) -> list[str]:
    """Each figure file exists, is a WebP container and is named for its country and variable."""
    problems: list[str] = []
    for figure in figures.figures:
        path = folder / figure.file
        expected = f"climate_{figures.country}_{figure.variable}.webp"
        if figure.file != expected:
            problems.append(
                f"climate_figures_{figures.country}.json: {figure.file} should be {expected}"
            )
        if not path.is_file():
            problems.append(f"{figure.file}: missing")
            continue
        head = path.read_bytes()[:12]
        if head[:4] != b"RIFF" or head[8:12] != b"WEBP":
            problems.append(f"{figure.file}: not a WebP file")
    return problems


def _check_regions(regions: RegionOutlines, tables: CountryTables | None) -> list[str]:
    """Every region of the M2 table has an entry in the outlines file, and the file names no other region."""
    if tables is None:
        return [f"regions_{regions.country}.json: the country has no tables file"]
    table = next((t for t in tables.tables if t.id == "supply_gap_regions"), None)
    if table is None:
        return []
    gid = [c.name for c in table.columns].index("region_gid")
    expected = {row[gid] for row in table.rows}
    found = {r.region_gid for r in regions.regions}
    problems = []
    if expected - found:
        problems.append(
            f"regions_{regions.country}.json: {len(expected - found)} region(s) of the tables have no entry"
        )
    if found - expected:
        problems.append(
            f"regions_{regions.country}.json: {len(found - expected)} region(s) are not in the tables"
        )
    return problems


def validate_bundle(folder: Path, *, partial: bool = False) -> list[str]:
    """Problems of a bundle folder. `partial` (V3-05 output) does not require the outlines, which the bundle of V3-07 adds."""
    problems: list[str] = []
    required = tuple(n for n in REQUIRED if not (partial and n == "boundaries.json"))
    for name in required:
        if not (folder / name).is_file():
            problems.append(f"{name}: missing")
    if problems:
        return problems
    parsed: dict[str, BaseModel] = {}
    for name, model in MODELS.items():
        path = folder / name
        if path.is_file():
            obj, errs = _load(path, model)
            problems += errs
            if obj is not None:
                parsed[name] = obj
    for path in sorted(folder.glob("cell_layers_*.json")):
        layers, errs = _load(path, CellLayers)
        problems += errs
        if isinstance(layers, CellLayers):
            problems += _check_cell_layers(folder, layers)
    for path in sorted(folder.glob("supply_bins_*.json")):
        _, errs = _load(path, SupplyBins)
        problems += errs
    tables: dict[str, CountryTables] = {}
    for path in sorted(folder.glob("country_tables_*.json")):
        obj, errs = _load(path, CountryTables)
        problems += errs
        if isinstance(obj, CountryTables):
            tables[obj.country] = obj
    for path in sorted(folder.glob("regions_*.json")):
        regions, errs = _load(path, RegionOutlines)
        problems += errs
        if isinstance(regions, RegionOutlines):
            problems += _check_regions(regions, tables.get(regions.country))
    for path in sorted(folder.glob("climate_layers_*.json")):
        clayers, errs = _load(path, ClimateLayers)
        problems += errs
        if isinstance(clayers, ClimateLayers):
            problems += _check_cell_layers(folder, clayers)
            for layer in clayers.layers:
                file = folder / layer.file
                if layer.name.startswith("agree_") and file.is_file():
                    values = np.fromfile(file, dtype="<f4")
                    values = values[values != layer.null_value]
                    if values.size and (values.min() < 0 or values.max() > 1):
                        problems.append(f"{layer.file}: a share outside 0 to 1")
    indexed: set[str] = set()
    for path in sorted(folder.glob("climate_figures_*.json")):
        figures, errs = _load(path, ClimateFigures)
        problems += errs
        if isinstance(figures, ClimateFigures):
            indexed |= {fig.file for fig in figures.figures}
            problems += _check_climate(folder, figures)
    manifest, errs = _load(folder / "manifest.json", Manifest)
    problems += errs
    if manifest is not None:
        assert isinstance(manifest, Manifest)
        listed = {f.path: f for f in manifest.files}
        on_disk = {p.name for p in folder.iterdir() if p.is_file() and p.name != "manifest.json"}
        for orphan in sorted(
            n for n in on_disk if n.startswith("climate_") and n.endswith(".webp")
        ):
            if orphan not in indexed:
                problems.append(f"{orphan}: image without an entry in a climate_figures file")
        for extra in sorted(on_disk - set(listed)):
            problems.append(f"{extra}: not listed in the manifest")
        for path, entry in listed.items():
            file = folder / path
            if not file.is_file():
                problems.append(f"{path}: listed in the manifest but absent")
            elif file.stat().st_size != entry.bytes or sha256_of(file) != entry.sha256:
                problems.append(f"{path}: size or SHA-256 differs from the manifest")
        registry = parsed.get("registry.json")
        if isinstance(registry, Registry) and registry.bundle_kind != manifest.bundle_kind:
            problems.append("registry.json and manifest.json disagree on the bundle kind")
    registry = parsed.get("registry.json")
    metric = parsed.get("world_metric.json")
    fleet = parsed.get("world_fleet.json")
    boundaries = parsed.get("boundaries.json")
    if isinstance(registry, Registry):
        by_iso = {c.iso3: c for c in registry.countries}
        if isinstance(metric, WorldMetric):
            for iso in metric.countries:
                if iso not in by_iso:
                    problems.append(f"world_metric.json: {iso} is not in the registry")
                elif by_iso[iso].state != "available":
                    problems.append(
                        f"world_metric.json: {iso} is in preparation and must have no value"
                    )
        if isinstance(fleet, WorldFleet):
            for iso in fleet.countries:
                if iso not in by_iso or by_iso[iso].state != "available":
                    problems.append(
                        f"world_fleet.json: {iso} is not an available country of the registry"
                    )
            if isinstance(metric, WorldMetric) and set(fleet.countries) != set(metric.countries):
                problems.append("world_fleet.json and world_metric.json list different countries")
        if isinstance(boundaries, Boundaries) and not partial:
            drawn = {b.iso3 for b in boundaries.countries}
            for iso in by_iso:
                if iso not in drawn:
                    problems.append(f"boundaries.json: no outline for {iso}")
    return problems


def build_manifest(folder: Path, bundle_kind: str, licence: str, attribution: str) -> Manifest:
    """Manifest of every file of a synthetic folder (a real bundle is built by the exporter, with the licence of each file)."""
    files = [
        FileEntry(
            path=p.name,
            bytes=p.stat().st_size,
            sha256=sha256_of(p),
            licence=licence,
            attribution=attribution,
        )
        for p in sorted(folder.iterdir(), key=lambda p: p.name)
        if p.is_file() and p.name != "manifest.json"
    ]
    return Manifest(
        contract_version=CONTRACT_VERSION,  # type: ignore[arg-type]
        bundle_version="synthetic-1",
        bundle_kind=bundle_kind,  # type: ignore[arg-type]
        official_round=None,
        methodology_version=None,
        code_commit=None,
        files=files,
        sources=[
            SourceEntry(name="invented for the preview", licence=licence, attribution=attribution)
        ],
    )


def write_synthetic_manifest(folder: Path) -> Path:
    manifest = build_manifest(
        folder,
        "synthetic",
        "not applicable (invented data)",
        "GeoFREA platform preview, synthetic data",
    )
    out = folder / "manifest.json"
    out.write_text(
        json.dumps(json.loads(manifest.model_dump_json()), indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return out


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "write-synthetic-manifest":
        print(write_synthetic_manifest(Path(argv[2])))
        return 0
    if len(argv) in (3, 4) and argv[1] == "validate":
        problems = validate_bundle(Path(argv[2]), partial=argv[3:] == ["--partial"])
        print("\n".join(problems) if problems else "bundle valid")
        return 1 if problems else 0
    print("usage: bundle.py write-synthetic-manifest <dir> | validate <dir> [--partial]")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
