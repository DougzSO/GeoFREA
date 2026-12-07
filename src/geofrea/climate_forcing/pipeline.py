"""F4 climate_forcing end to end for one country: forcing, members.yaml, hazard context, maps (J-3, J-4, J-5).

Library functions used by the orchestrator phases in main.py and by the thin scripts in `scripts/`. Everything
reads the global CMIP6 files (registry), the ISIMIP3b crops, the ERA5 annual maxima and the F2a aligned grid of the
country, and writes under `outputs/<ISO3>/climate_forcing/`.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict

from geofrea.climate_forcing.figures import draw_country, read_members
from geofrea.climate_forcing.forcing import country_cells, forcing_frames, write_forcing
from geofrea.climate_forcing.hazards import (
    HazardDataError,
    era5_gust_mean_annual_max,
    hazard_fields,
    hazard_frame,
)
from geofrea.climate_forcing.members import (
    has_hazard_channel,
    load_ensemble,
    member_flags,
    members_manifest,
    resolve_members,
)
from geofrea.climate_forcing.table_schemas import (
    CLIMATE_TABLE_SCHEMA_VERSION,
    ForcingMaskedRow,
    HazardContextRow,
)
from geofrea.core import paths as core_paths
from geofrea.core.config_loader import load_experiments
from geofrea.core.scale import scaled_name
from geofrea.core.tables import write_table
from geofrea.data_acquisition.cmip6_registry import Cmip6Registry
from geofrea.viz.context import country_context

ISIMIP_MAX_DISTANCE_DEG = 0.4  # half the 0.5 degree diagonal (0.354) plus a margin


class ForcingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_cells: int
    n_members: int
    n_rows: int
    n_masked_cell_members: int
    n_isolated_dt_cell_members: int
    forcing: Path
    forcing_masked: Path
    members: Path
    wind_ratio_neighbourhood_cells: int | None
    wind_factor_diagnostic_range: tuple[float, float]
    n_wind_factor_values: int
    n_wind_factor_outside_range: int
    wind_factor_outside_range_fraction: float | None


class HazardSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_cells: int
    n_hazard_members: int
    n_rows: int
    hazard_context: Path


class MapsSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_figures: int
    figures: list[Path]


def aligned_mask_path(iso: str) -> Path:
    """The F2a raster whose valid pixels are the in-country pixels (grid_alignment must have run)."""
    return core_paths.output_path(iso, "grid_alignment", "data", f"{iso}_grid_aligned.tif")


def artifacts_dir(iso: str) -> Path:
    path = core_paths.output_dir(iso, "climate_forcing", "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _member_codes(column: pd.Series) -> tuple[np.ndarray, list[str]]:
    """Integer code of each row's member and the member ids: the ids are looked at once each, not as ten million strings (COMMAND 75)."""
    codes, uniques = pd.factorize(column)
    return codes, [str(u) for u in uniques]


def _ratio_qc(
    forcing_path: Path, diagnostic_range: tuple[float, float]
) -> tuple[dict, dict]:
    df = pd.read_parquet(forcing_path, columns=["member", "delta_rsds", "delta_wind"])
    codes, members = _member_codes(df["member"])
    gcm_of = {i: m for i, m in enumerate(members)}
    gcms = pd.Series(members).str.extract(r"^m_(.+)_ssp")[0]  # NaN for m0 and for any id that is not a GCM member
    out: dict = {}
    for gcm in sorted(g for g in gcms.dropna().unique()):
        rows = np.isin(codes, [i for i in gcm_of if gcms[i] == gcm])
        out[gcm] = {
            col: {"min": float(df[col][rows].min()), "max": float(df[col][rows].max())}
            for col in ("delta_rsds", "delta_wind")
        }
    values = df["delta_wind"].dropna().to_numpy(dtype="float64")
    lo, hi = diagnostic_range
    outside = int(((values < lo) | (values > hi)).sum())
    return out, {
        "range": [lo, hi],
        "denominator": int(values.size),
        "denominator_definition": "non-null delta_wind values in forcing.parquet, including the reference member",
        "n_outside_range": outside,
        "fraction_outside_range": outside / values.size if values.size else None,
    }


def _isolated_counts(forcing_path: Path) -> dict[str, int]:
    """Cell-members per member whose cell is interpolated from an isolated native dT cell (V-82); members with none are omitted."""
    df = pd.read_parquet(forcing_path, columns=["member", "dT_isolated_native_cell"])
    codes, members = _member_codes(df["member"])
    counts = np.bincount(codes[df["dT_isolated_native_cell"].to_numpy(dtype=bool)], minlength=len(members))
    return {m: int(n) for m, n in sorted(zip(members, counts, strict=True)) if n}


def build_forcing(
    iso: str, experiments_yaml: Path, registry_path: Path | None = None
) -> ForcingSummary:
    """J-3: forcing.parquet, an empty compatibility forcing_masked.parquet, and members.yaml for `iso`."""
    registry = Cmip6Registry.load(
        registry_path or core_paths.fetched_raw("cmip6", "_global") / "cmip6_registry.json"
    )
    ensemble = load_ensemble(experiments_yaml)
    members = resolve_members(ensemble)
    manifest = members_manifest(
        members, registry, ensemble.hazard_windows_available, member_flags(ensemble, members, iso)
    )  # fails loud first

    cells = country_cells(aligned_mask_path(iso))
    out_dir = artifacts_dir(iso)
    forcing_path = out_dir / scaled_name("climate_forcing", "forcing.parquet")
    masked_path = out_dir / scaled_name("climate_forcing", "forcing_masked.parquet")
    n_rows = write_forcing(
        forcing_frames(
            cells,
            members,
            registry,
            ensemble.wind_ratio_neighbourhood_cells,
            ensemble.dt_isolated_native_cell_threshold_k,
        ),
        forcing_path,
    )
    masked_df = pd.DataFrame(
        {
            "cell_id": pd.Series(dtype="int64"),
            "member": pd.Series(dtype="object"),
            "delta_wind": pd.Series(dtype="float32"),
            "reason": pd.Series(dtype="object"),
        }
    )
    masked_df["member"] = masked_df["member"].astype(str)
    masked_df["delta_wind"] = masked_df["delta_wind"].astype("float32")
    write_table(
        masked_df,
        masked_path,
        schema_version=CLIMATE_TABLE_SCHEMA_VERSION,
        row_model=ForcingMaskedRow,
    )

    factor_ranges, wind_range_diagnostic = _ratio_qc(
        forcing_path, ensemble.wind_factor_diagnostic_range
    )
    manifest.update(
        {
            "country": iso,
            "n_cells": len(cells),
            "n_rows": n_rows,
            "wind_ratio_neighbourhood_cells": ensemble.wind_ratio_neighbourhood_cells,
            "wind_factor_diagnostic_range": list(ensemble.wind_factor_diagnostic_range),
            "wind_factor_range_diagnostic": wind_range_diagnostic,
            "masked_cell_members": {
                k: int(v) for k, v in masked_df.groupby("member").size().items()
            },
            "qc_factor_ranges": factor_ranges,
            "dt_isolated_native_cell_threshold_k": ensemble.dt_isolated_native_cell_threshold_k,
            "dt_isolated_cell_members": _isolated_counts(forcing_path),
        }
    )
    members_path = out_dir / scaled_name("climate_forcing", "members.yaml")
    members_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return ForcingSummary(
        country_code=iso,
        n_cells=len(cells),
        n_members=len(members),
        n_rows=n_rows,
        n_masked_cell_members=len(masked_df),
        n_isolated_dt_cell_members=int(sum(manifest["dt_isolated_cell_members"].values())),
        forcing=forcing_path,
        forcing_masked=masked_path,
        members=members_path,
        wind_ratio_neighbourhood_cells=ensemble.wind_ratio_neighbourhood_cells,
        wind_factor_diagnostic_range=ensemble.wind_factor_diagnostic_range,
        n_wind_factor_values=wind_range_diagnostic["denominator"],
        n_wind_factor_outside_range=wind_range_diagnostic["n_outside_range"],
        wind_factor_outside_range_fraction=wind_range_diagnostic["fraction_outside_range"],
    )


def _isimip(iso: str, gcm: str, experiment: str, variable: str) -> Path:
    path = (
        core_paths.fetched_raw("isimip3b", iso)
        / f"{gcm.replace('_', '-')}_{experiment}_{variable}_{iso}.nc"
    )
    if not path.exists():
        raise HazardDataError(f"missing ISIMIP3b file {path}")
    return path


def build_hazard_context(iso: str, experiments_yaml: Path) -> HazardSummary:
    """J-4: hazard_context.parquet for the members that carry the hazard channel."""
    ensemble = load_ensemble(experiments_yaml)
    indicators = load_experiments(experiments_yaml).hazard_indicators
    members = [
        m
        for m in resolve_members(ensemble)
        if has_hazard_channel(m, ensemble.hazard_windows_available)
    ]
    if not members:
        raise HazardDataError(
            "no member carries the hazard channel (check hazard_windows_available)"
        )
    cells = country_cells(aligned_mask_path(iso))
    gust = era5_gust_mean_annual_max(
        core_paths.fetched_raw("era5", iso) / f"{iso}_fg10_annual_max.nc",
        cells["lat_c"].to_numpy(),
        cells["lon_c"].to_numpy(),
    )
    frames: list[pd.DataFrame] = []
    for m in members:
        fields = hazard_fields(
            _isimip(iso, m.gcm.cds_name, "historical", "tasmax"),
            _isimip(iso, m.gcm.cds_name, m.experiment, "tasmax"),
            _isimip(iso, m.gcm.cds_name, "historical", "pr"),
            _isimip(iso, m.gcm.cds_name, m.experiment, "pr"),
            m.window,
            indicators,
        )
        frames.append(hazard_frame(cells, m.member_id, fields, gust, ISIMIP_MAX_DISTANCE_DEG))
    out = pd.concat(frames, ignore_index=True)
    out["member"] = out["member"].astype("category")
    path = core_paths.output_path(iso, "hazard_context", "data", "hazard_context.parquet")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_table(
        out,
        path,
        schema_version=CLIMATE_TABLE_SCHEMA_VERSION,
        row_model=HazardContextRow,
        compression="zstd",
    )
    return HazardSummary(
        country_code=iso,
        n_cells=len(cells),
        n_hazard_members=len(members),
        n_rows=len(out),
        hazard_context=path,
    )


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
