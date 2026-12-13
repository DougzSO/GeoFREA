"""The maps of the climate forcing of the CMIP6 chain (J-5): presentation only, in the `climate_maps` phase and in no numeric fingerprint (A-02)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.climate_forcing.figures import draw_country, read_members
from geofrea.climate_forcing.pipeline import artifacts_dir
from geofrea.core.scale import scaled_name
from geofrea.viz.context import country_context


class MapsSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_figures: int
    figures: list[Path]


def build_maps(iso: str, figures_mode: str, display_smoothing: str = "auto") -> MapsSummary:
    """J-5: the figures of the climate forcing under `climate_maps/maps/` (`climate_forcing/figures.py`, spec v2 T-09), from forcing.parquet and members.yaml.

    Args:
        iso: Country code.
        figures_mode: `settings.yaml` `figures` (A-08). `all` draws the ensemble sheets (one per SSP and window), the three summary grids and the
            supplementary sheets of the members under `maps/members/`; `summary` the ensemble sheets and the grids; `none` nothing.
        display_smoothing: `auto` or `off` (`experiments.yaml` `absolute_maps.display_smoothing`).
    """
    if figures_mode not in ("all", "summary", "none"):
        raise ValueError(f"figures must be all, summary or none, got {figures_mode!r}")
    if figures_mode == "none":
        return MapsSummary(country_code=iso, n_figures=0, figures=[])
    art = artifacts_dir(iso)
    forcing = pd.read_parquet(art / scaled_name("climate_forcing", "forcing.parquet"))
    members = read_members(art / scaled_name("climate_forcing", "members.yaml"))
    ctx = country_context(iso, forcing["cell_id"].to_numpy())
    figures = draw_country(
        iso,
        forcing,
        members,
        ctx,
        display_smoothing=display_smoothing,
        with_members=figures_mode == "all",
    )
    return MapsSummary(country_code=iso, n_figures=len(figures), figures=figures)
