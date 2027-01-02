"""Climate figures of the platform (V3-12): the three grid figures of F4 `climate_maps` per country, as lossless WebP.

The pixels are those of the official figure; only the container changes. The index of the figures gives the title, the subtitle
and the agreement threshold; nothing is drawn or computed here.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from geofrea_platform.contract import CLIMATE_VARIABLES, ClimateFigure, ClimateFigures
from geofrea_platform.source import RoundSource, SourceError

WINDOWS = ["2041-2070", "2071-2100"]
SENSITIVITY_WINDOW = "2071-2100"
_SOURCE_NAME = "{iso}_F4_climate-forcing-grid_{variable}__0p05.png"
_INDEX = "{iso}/climate_maps/data/figures_index__0p05.json"


def webp_name(iso: str, variable: str) -> str:
    return f"climate_{iso}_{variable}.webp"


def to_webp(png: Path, target: Path) -> tuple[int, int]:
    """Lossless WebP of a PNG; returns the size in pixels. The pixel values are unchanged."""
    with Image.open(png) as image:
        image.load()
        ready = image if image.mode in ("RGB", "RGBA") else image.convert("RGBA")
        ready.save(target, format="WEBP", lossless=True, quality=100, method=6)
        return image.size


def climate_figures(iso: str, source: RoundSource, out: Path) -> tuple[ClimateFigures, list[Path]]:
    """Convert the three grid figures of `iso` and describe them; returns the index document and the files written."""
    index_path = source.file(_INDEX.format(iso=iso))
    index = {
        entry["file"]: entry
        for entry in json.loads(index_path.read_text(encoding="utf-8"))["figures"]
    }
    figures: list[ClimateFigure] = []
    written: list[Path] = []
    for variable in CLIMATE_VARIABLES:
        name = _SOURCE_NAME.format(iso=iso, variable=variable)
        entry = index.get(name)
        if entry is None:
            raise SourceError(f"{name} is not in the figures index of {iso}")
        png = source.file(f"{iso}/climate_maps/maps/{name}")
        target = out / webp_name(iso, variable)
        width, height = to_webp(png, target)
        if [width, height] != list(entry["size_px"]):
            raise SourceError(f"{name}: the size differs from the figures index")
        figures.append(
            ClimateFigure(
                variable=variable,  # type: ignore[arg-type]
                file=target.name,
                width_px=width,
                height_px=height,
                source_sha256=source.sha256(f"{iso}/climate_maps/maps/{name}"),
                agreement_threshold=float(entry["metadata"]["geofrea_agreement_threshold"]),
                windows=WINDOWS,
                sensitivity_window=SENSITIVITY_WINDOW,
                source_title=entry["title"],
                source_subtitle=entry["subtitle"],
            )
        )
        written.append(target)
    return ClimateFigures(country=iso, figures=figures), written
