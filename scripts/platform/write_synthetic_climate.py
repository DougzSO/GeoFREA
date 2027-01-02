"""Invented climate figures for the synthetic bundle (V3-12): three small lossless WebP images per invented country.

Each image is a smooth gradient with a grid of dots, drawn from numbers only (no text, no font), so the file does not depend on the
machine. The figures say nothing about any real place.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from geofrea_platform.contract import CLIMATE_VARIABLES, ClimateFigure, ClimateFigures

SIZE = (300, 400)  # width, height
PALETTE = {"solar": (230, 150, 40), "wind": (40, 160, 150), "temperature": (200, 70, 60)}


def _image(variable: str) -> Image.Image:
    width, height = SIZE
    x = np.linspace(0.0, 1.0, width)[None, :]
    y = np.linspace(0.0, 1.0, height)[:, None]
    field = (0.6 * x + 0.4 * y) ** (1.5 if variable == "wind" else 1.0)
    base = np.array(PALETTE[variable], dtype=float)
    rgb = 255.0 - field[..., None] * (255.0 - base)
    rgb[::20, ::20] = 40.0  # the dots of "fewer than two thirds of the models agree"
    return Image.fromarray(np.round(rgb).astype(np.uint8), mode="RGB")


def write_climate(folder: Path, countries: tuple[str, ...] = ("XAA", "XBB")) -> None:
    for iso in countries:
        figures = []
        for variable in CLIMATE_VARIABLES:
            name = f"climate_{iso}_{variable}.webp"
            _image(variable).save(folder / name, format="WEBP", lossless=True, quality=100, method=6)
            figures.append(
                ClimateFigure(
                    variable=variable,  # type: ignore[arg-type]
                    file=name,
                    width_px=SIZE[0],
                    height_px=SIZE[1],
                    source_sha256="0" * 64,
                    agreement_threshold=0.667,
                    windows=["2041-2070", "2071-2100"],
                    sensitivity_window="2071-2100",
                    source_title=f"Invented figure of {variable}",
                    source_subtitle="Synthetic preview, no real data",
                )
            )
        doc = ClimateFigures(country=iso, figures=figures)
        (folder / f"climate_figures_{iso}.json").write_text(
            json.dumps(json.loads(doc.model_dump_json()), separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )


if __name__ == "__main__":
    write_climate(Path(sys.argv[1]))
