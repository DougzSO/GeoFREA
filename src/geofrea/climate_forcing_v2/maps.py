"""The maps of the climate forcing of the ISIMIP3b chain: presentation only, in the `climate_maps` phase and in no numeric fingerprint (A-02)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from geofrea.climate_forcing.figures import draw_country, read_members
from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name
from geofrea.viz.context import country_context

from .pipeline import SENSITIVITY_STEM, data_dir, outputs_root


def maps_dir(iso: str, root: Path | None = None) -> Path:
    return core_paths.output_dir(iso, "climate_maps", "maps", outputs=root or outputs_root())


def build_maps_v2(iso: str, figures_mode: str, display_smoothing: str = "auto", root: Path | None = None) -> dict:
    """The figures of the climate forcing (the sheets of `climate_forcing/figures.py`) for the core window and the 2071-2100 sensitivity window, from the v2
    tables, under `outputs_f4v2/<ISO>/climate_maps/maps/`."""
    if figures_mode not in ("all", "summary", "none"):
        raise ValueError(f"figures must be all, summary or none, got {figures_mode!r}")
    if figures_mode == "none":
        return {"country": iso, "n_figures": 0, "figures": []}
    d = data_dir(iso, "climate_forcing", root)
    parts = [("", None)] + [(f"_{SENSITIVITY_STEM}", None)]
    forcing = pd.concat(
        [pd.read_parquet(d / scaled_name("climate_forcing", f"forcing{s}.parquet")) for s, _ in parts], ignore_index=True
    )
    members = [m for s, _ in parts for m in read_members(d / scaled_name("climate_forcing", f"members{s}.yaml"))]
    ctx = country_context(iso, forcing["cell_id"].to_numpy())
    figures = draw_country(
        iso, forcing, members, ctx, out_dir=maps_dir(iso, root), display_smoothing=display_smoothing, with_members=figures_mode == "all"
    )
    return {"country": iso, "n_figures": len(figures), "figures": [str(p) for p in figures]}
