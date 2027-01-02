"""Interactive climate layers (V3-12b): ensemble-mean change of radiation, wind and temperature by emission scenario, window 2041-2070.

Read from the F4 forcing table of the round. `delta_rsds` and `delta_wind` are ratios against 1995-2014 (shown as percent change) and `dT`
is a change in kelvin. Each member is one model under one scenario; the mean is over the models, and `agree` is the share of them whose
change has the sign of the mean (the rule of the static figures: a cell is dotted there when this share is below two thirds).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from geofrea_platform.contract import CLIMATE_SSPS, CLIMATE_VARIABLES, CellLayer, ClimateLayers
from geofrea_platform.source import RoundSource, SourceError

STEP = 0.05
NULL = -9999.0
N_COLS_GLOBAL = 7200  # cell_id = row * 7200 + col, row 0 at 90 N and column 0 at 180 W (F2b)
THRESHOLD = 0.667
WINDOW = "2041-2070"
COLUMN = {"solar": "delta_rsds", "wind": "delta_wind", "temperature": "dT"}
UNIT = {"solar": "%", "wind": "%", "temperature": "K"}
MEMBER = re.compile(r"^v2_(?P<gcm>.+?)_r\d+i\d+p\d+f\d+_(?P<ssp>ssp\d+)_2041_2070$")


def change_of(variable: str, values: np.ndarray) -> np.ndarray:
    """Percent change for the two ratios, kelvin for temperature."""
    return (values - 1.0) * 100.0 if variable in ("solar", "wind") else values


def ensemble(frame: pd.DataFrame, variable: str, ssp: str) -> tuple[np.ndarray, np.ndarray, int]:
    """`(mean change, agreement share, n models)` per cell for one variable and scenario; cells are the rows of `frame.index` order."""
    members = [m for m in frame.columns if (g := MEMBER.match(m)) and g["ssp"] == ssp]
    if len(members) < 2:
        raise SourceError(f"the forcing has {len(members)} member(s) for {ssp}")
    change = change_of(variable, frame[members].to_numpy(dtype="float64"))
    with np.errstate(all="ignore"):
        mean = np.nanmean(change, axis=1)
        agree = np.nanmean(np.sign(change) == np.sign(mean)[:, None], axis=1)
    return mean, agree, len(members)


def build_climate_layers(source: RoundSource, iso: str, out: Path) -> list[Path]:
    """Write the index, the 18 layers and their description; returns the files written."""
    raw = source.table(
        iso,
        "climate_forcing",
        "forcing__0p05.parquet",
        columns=["cell_id", "member", "delta_rsds", "dT", "delta_wind"],
    )
    raw["member"] = raw["member"].astype(str)
    raw = raw[raw["member"].str.match(MEMBER)]
    if raw.empty:
        raise SourceError(f"{iso}: no ensemble member in the forcing table")
    ids = np.sort(raw["cell_id"].unique().astype("int64"))
    grow, gcol = ids // N_COLS_GLOBAL, ids % N_COLS_GLOBAL
    rmin, cmin = int(grow.min()), int(gcol.min())
    rows, cols = int(grow.max()) - rmin + 1, int(gcol.max()) - cmin + 1
    flat = (grow - rmin) * cols + (gcol - cmin)
    order = np.argsort(flat, kind="stable")  # increasing flat position, as the index file requires
    ids, flat = ids[order], flat[order]
    origin_lon = -180.0 + cmin * STEP
    origin_lat = 90.0 - rmin * STEP
    index_file = f"climate_cell_index_{iso}.i32"
    flat.astype("<i4").tofile(out / index_file)
    written = [out / index_file]
    layers: list[CellLayer] = []
    n_models = 0
    for variable in CLIMATE_VARIABLES:
        wide = raw.pivot(index="cell_id", columns="member", values=COLUMN[variable]).reindex(ids)
        for ssp in CLIMATE_SSPS:
            mean, agree, n_models = ensemble(wide, variable, ssp)
            for kind, values, unit in (
                ("change", mean, UNIT[variable]),
                ("agree", agree, "1"),
            ):
                values = np.where(np.isfinite(values), values, NULL).astype("<f4")
                name = f"{kind}_{variable}_{ssp}"
                file = f"climate_{name}_{iso}.f32"
                values.tofile(out / file)
                written.append(out / file)
                layers.append(
                    CellLayer(name=name, file=file, dtype="float32", unit=unit, null_value=NULL)
                )
    model = ClimateLayers(
        country=iso,
        step_deg=STEP,  # type: ignore[arg-type]
        origin_lon=round(origin_lon, 6),
        origin_lat=round(origin_lat, 6),
        rows=rows,
        cols=cols,
        n_cells=len(ids),
        index_file=index_file,
        window=WINDOW,  # type: ignore[arg-type]
        agreement_threshold=THRESHOLD,
        n_models=n_models,
        layers=layers,
    )
    layers_file = out / f"climate_layers_{iso}.json"
    layers_file.write_text(
        json.dumps(
            json.loads(model.model_dump_json()),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return [*written, layers_file]
