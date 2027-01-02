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

from geofrea_platform.contract import (
    CLIMATE_SSPS,
    CLIMATE_VARIABLES,
    CellLayer,
    ClimateFigure,
    ClimateFigures,
    ClimateLayers,
)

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


SPAN = {
    "solar": 12.0,
    "wind": 20.0,
    "temperature": 3.0,
}  # largest invented change: percent, percent, kelvin


def _write_layers(folder: Path, iso: str) -> None:
    """Invented climate layers on the cells of the invented potential layers of the country (plain arithmetic, the same on every machine)."""
    base = json.loads((folder / f"cell_layers_{iso}_solar.json").read_text(encoding="utf-8"))
    index = np.fromfile(folder / base["index_file"], dtype="<i4")
    index_file = f"climate_cell_index_{iso}.i32"
    index.astype("<i4").tofile(folder / index_file)
    row, col = index // base["cols"], index % base["cols"]
    x, y = col / (base["cols"] - 1), row / (base["rows"] - 1)
    layers = []
    for v, variable in enumerate(CLIMATE_VARIABLES):
        for k, ssp in enumerate(CLIMATE_SSPS):
            scale = SPAN[variable] * (1.0 + 0.5 * k) / 2.0
            tilt = (2.0 * x - 1.0) if variable != "temperature" else (0.4 + 0.6 * y)
            sign = -1.0 if (variable == "wind" and iso == "XAA") else 1.0
            change = sign * scale * tilt * (1.0 if v != 1 else 0.8 + 0.4 * y)
            agree = 0.6 + 0.2 * ((row + col + v + k) % 3)
            for name, values, unit in (
                (f"change_{variable}_{ssp}", change, "K" if variable == "temperature" else "%"),
                (f"agree_{variable}_{ssp}", agree, "1"),
            ):
                file = f"climate_{name}_{iso}.f32"
                np.round(values, 6).astype("<f4").tofile(folder / file)
                layers.append(
                    CellLayer(name=name, file=file, dtype="float32", unit=unit, null_value=-9999.0)
                )
    doc = ClimateLayers(
        country=iso,
        step_deg=0.05,  # type: ignore[arg-type]
        origin_lon=base["origin_lon"],
        origin_lat=base["origin_lat"],
        rows=base["rows"],
        cols=base["cols"],
        n_cells=base["n_cells"],
        index_file=index_file,
        window="2041-2070",  # type: ignore[arg-type]
        agreement_threshold=0.667,
        n_models=5,
        layers=layers,
    )
    (folder / f"climate_layers_{iso}.json").write_text(
        json.dumps(json.loads(doc.model_dump_json()), sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_climate(folder: Path, countries: tuple[str, ...] = ("XAA", "XBB")) -> None:
    for iso in countries:
        if (folder / f"cell_layers_{iso}_solar.json").is_file():
            _write_layers(folder, iso)  # a country with no cell layers has only the figures
        figures = []
        for variable in CLIMATE_VARIABLES:
            name = f"climate_{iso}_{variable}.webp"
            _image(variable).save(
                folder / name, format="WEBP", lossless=True, quality=100, method=6
            )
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
