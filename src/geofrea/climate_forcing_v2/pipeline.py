"""F4 v2 wired as an explicit, opt-in path: forcing, `members.yaml`, hazard context and climate maps on ISIMIP3b.

The tables follow the contracts the consumers already read, so F5 and F6 read them unchanged (`forcing.parquet` of `ForcingRow`, an empty
`forcing_masked.parquet`, `members.yaml` with `member`, `gcm`, `ssp`, `window`, `channels`): only the member key differs
(`v2_<model>_<ensemble>_<ssp>_<start>_<end>`, METHODOLOGY M-F4-01) and the reference member keeps `m0`. Every product is written under a root of its own
(`GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/<phase>/...`); nothing under `outputs/` is read for writing or touched. The CMIP6 chain of
`geofrea.climate_forcing` stays the default of the orchestrator and is not imported for any write here.

Windows: the core window of `forcing.parquet` is the one of `future_window` (2041-2070, S-05); the windows of `extra_future_windows` (2071-2100,
OQ-118, DEC-106) go to a second table pair that only the climate maps read.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml
from pydantic import BaseModel, ConfigDict

from geofrea.climate_acquisition.config import load_config
from geofrea.climate_acquisition.integrity import (
    check_pinned_hazard_registry,
    check_pinned_manifest,
    gust_sha256,
    verify_files,
)
from geofrea.climate_acquisition.manifest import Manifest
from geofrea.climate_forcing.change_factors import bilinear_to_points
from geofrea.climate_forcing.forcing import (
    ForcingGapError,
    country_cells,
    isolated_native_cells,
    write_forcing,
)
from geofrea.climate_forcing.hazards import (
    HazardDataError,
    era5_gust_mean_annual_max,
    hazard_fields,
    hazard_frame,
)
from geofrea.climate_forcing.members import REFERENCE_MEMBER_ID, load_ensemble
from geofrea.climate_forcing.pipeline import ISIMIP_MAX_DISTANCE_DEG
from geofrea.climate_forcing.table_schemas import (
    CLIMATE_TABLE_SCHEMA_VERSION,
    ForcingMaskedRow,
    HazardContextRow,
)
from geofrea.core import paths as core_paths
from geofrea.core.config_loader import load_experiments
from geofrea.core.constants import REFERENCE_PERIOD
from geofrea.core.scale import scaled_name
from geofrea.core.tables import write_table
from geofrea.data_acquisition.isimip3b_registry import Isimip3bRegistry

from .contracts import MemberKey, Window
from .factors import change_factors
from .inputs import select_files
from .series import annual_mean, load_series

F4_VERSIONS = ("v1", "v2")
V2_PHASES = ("climate_forcing", "hazard_context", "climate_maps")
SSP_LABEL = {"ssp126": "SSP1-2.6", "ssp370": "SSP3-7.0", "ssp585": "SSP5-8.5"}
SENSITIVITY_STEM = "sensitivity_2071_2100"
HAZARD_VARIABLES = ("tasmax", "pr")


class F4V2Error(ValueError):
    """The v2 chain cannot be built from the inputs on disk (nothing is filled or estimated)."""


# ------------------------------------------------------------------------------------------------------------------------- locations


def outputs_root() -> Path:
    """`GEOFREA_DATA_DIR/outputs`, the root of the products of every phase; the orchestrator passes `context.outputs_dir` as `root`."""
    return core_paths.outputs_dir()


def data_dir(iso: str, phase: str, root: Path | None = None) -> Path:
    return core_paths.output_dir(iso, phase, "data", outputs=root or outputs_root())


def _aligned_mask(iso: str) -> Path:
    """The F2a raster of the historical outputs, read only (grid_alignment must have run)."""
    return core_paths.output_path(iso, "grid_alignment", "data", f"{iso}_grid_aligned.tif")


def acquisition_manifest() -> tuple[Manifest, Path, dict]:
    cfg = load_config()
    root = core_paths.fetched_raw("isimip3b", "")
    return Manifest(root / cfg["manifest_file"], root), root, cfg


# ------------------------------------------------------------------------------------------------------------------------- members


def window_of(text: str | dict) -> Window:
    if isinstance(text, dict):
        return Window(int(text["start"]), int(text["end"]))
    a, b = text.split("-")
    return Window(int(a), int(b))


def member_keys(cfg: dict, window: Window) -> list[MemberKey]:
    """Models x scenarios of the acquisition configuration for one window, model-major (the order of `forcing.parquet`)."""
    return [MemberKey(model, ssp, window) for model in cfg["gcms"] for ssp in cfg["scenarios"]]


def core_window(cfg: dict) -> Window:
    return window_of(cfg["future_window"])


def sensitivity_windows(cfg: dict) -> list[Window]:
    return [window_of(w) for w in cfg.get("extra_future_windows", [])]


def hazard_models(registry: Isimip3bRegistry, iso: str, models: list[str]) -> dict[str, bool]:
    """Per model: every file of the hazard channel (two variables x historical and three scenarios) is registered and complete for `iso`."""
    scenarios = ("historical", "ssp126", "ssp370", "ssp585")
    return {
        m: all(registry.is_complete(f"isimip3b/{m}/{s}/{v}/{iso}") for s in scenarios for v in HAZARD_VARIABLES) for m in models
    }


# ------------------------------------------------------------------------------------------------------------------------- forcing


def _annual_field(manifest: Manifest, root: Path, iso: str, model: str, scenario: str, variable: str, window: Window) -> tuple[xr.DataArray, list[Path]]:
    paths = select_files(manifest, root, country=iso, model=model, scenario=scenario, variable=variable, window=window)
    return annual_mean(load_series(paths, variable, window)), paths


def forcing_frames_v2(
    cells: pd.DataFrame,
    keys: list[MemberKey],
    manifest: Manifest,
    root: Path,
    iso: str,
    *,
    neighbourhood: int,
    dt_threshold_k: float | None,
    with_reference: bool,
    used: dict[str, list[Path]] | None = None,
) -> Iterator[pd.DataFrame]:
    """One frame per member (`ForcingRow` columns), the reference member `m0` first when asked. One model's reference fields are held at a time.

    Raises:
        F4V2Error: a cell has no valid factor (a native cell missing around it); nothing is filled.
    """
    lat, lon = cells["lat_c"].to_numpy(), cells["lon_c"].to_numpy()
    n = len(cells)
    if with_reference:
        yield pd.DataFrame(
            {
                "cell_id": cells["cell_id"].to_numpy(),
                "member": REFERENCE_MEMBER_ID,
                "delta_rsds": np.float32(1.0),
                "dT": np.float32(0.0),
                "delta_wind": np.float32(1.0),
                "dT_isolated_native_cell": False,
            }
        )
    ref_window = Window(*REFERENCE_PERIOD)
    for model in dict.fromkeys(k.model for k in keys):
        ref, ref_files = {}, []
        for variable in ("rsds", "tas", "sfcwind"):
            ref[variable], files = _annual_field(manifest, root, iso, model, "historical", variable, ref_window)
            ref_files += files
        for key in (k for k in keys if k.model == model):
            fut, fut_files = {}, []
            for variable in ("rsds", "tas", "sfcwind"):
                fut[variable], files = _annual_field(manifest, root, iso, model, key.ssp, variable, key.window)
                fut_files += files
            if used is not None:
                used[key.id] = ref_files + fut_files
            fields = change_factors(ref, fut, neighbourhood)
            values = {c: bilinear_to_points(fields[c], lat, lon) for c in ("delta_rsds", "delta_wind", "dT")}
            isolated = (
                isolated_native_cells(fields["dT"], dt_threshold_k).astype("float64") if dt_threshold_k is not None else None
            )
            frame = pd.DataFrame(
                {
                    "cell_id": cells["cell_id"].to_numpy(),
                    "member": key.id,
                    "delta_rsds": values["delta_rsds"].astype(np.float32),
                    "dT": values["dT"].astype(np.float32),
                    "delta_wind": values["delta_wind"].astype(np.float32),
                    "dT_isolated_native_cell": (bilinear_to_points(isolated, lat, lon) > 0) if isolated is not None else np.zeros(n, dtype=bool),
                }
            )
            bad = frame[["delta_rsds", "dT", "delta_wind"]].isna().any(axis=1)
            if bad.any():
                raise ForcingGapError(f"{key.id}: {int(bad.sum())} of {n} cells have no valid change factor")
            yield frame


def verify_forcing_inputs(iso: str, cfg: dict, manifest: Manifest, root: Path) -> int:
    """Check the pinned manifest and the SHA-256 of every file `build_forcing_v2` reads for `iso` (M-F4-08). Returns the number of files.

    It is also the input gate of the phase `climate_forcing` when it is about to be resumed.

    Raises:
        IntegrityError: the manifest is not the pinned one, or a file is absent, altered or without a recorded SHA-256.
    """
    check_pinned_manifest(iso, manifest.path)
    series = [("historical", Window(*REFERENCE_PERIOD))]
    series += [(ssp, window) for window in (core_window(cfg), *sensitivity_windows(cfg)) for ssp in cfg["scenarios"]]
    expected: dict[Path, str | None] = {}
    for model in cfg["gcms"]:
        for scenario, window in series:
            for variable in ("rsds", "tas", "sfcwind"):
                for path in select_files(manifest, root, country=iso, model=model, scenario=scenario, variable=variable, window=window):
                    expected[path] = manifest.entries[path.relative_to(root).as_posix()].get("sha256")
    return verify_files(expected)


def _members_manifest(
    iso: str,
    keys: list[MemberKey],
    used: dict[str, list[Path]],
    manifest: Manifest,
    root: Path,
    hazard: dict[str, bool],
    hazard_windows: list[Window],
    wind_diagnostic: dict[str, dict],
    with_reference: bool,
) -> dict:
    members: list[dict] = []
    if with_reference:
        members.append(
            {
                "member": REFERENCE_MEMBER_ID,
                "description": "reference climatology, no change (delta_rsds = delta_wind = 1, dT = 0)",
                "window": f"{REFERENCE_PERIOD[0]}-{REFERENCE_PERIOD[1]}",
                "channels": {"resource_rsds": True, "resource_tas": True, "resource_wind": True, "hazard": False},
            }
        )
    rel_of = {str(root / rel): rel for rel in manifest.entries}
    for key in keys:
        files = [{"path": rel_of[str(p)], "sha256": manifest.entries[rel_of[str(p)]]["sha256"]} for p in used[key.id]]
        members.append(
            {
                "member": key.id,
                "gcm": key.model.upper(),
                "ssp": SSP_LABEL[key.ssp],
                "window": f"{key.window.start}-{key.window.end}",
                "channels": {
                    "resource_rsds": True,
                    "resource_tas": True,
                    "resource_wind": True,
                    "hazard": bool(hazard.get(key.model)) and key.window in hazard_windows,
                },
                "realization": key.ensemble,
                "native_grid": {"lat_resolution_deg": 0.5, "lon_resolution_deg": 0.5},
                "tcr_ar6_k": None,
                "sources": files,
                "wind_factor_diagnostic": wind_diagnostic[key.id],
            }
        )
    return {
        "f4_version": "v2",
        "country": iso,
        "reference_period": f"{REFERENCE_PERIOD[0]}-{REFERENCE_PERIOD[1]}",
        "n_members": len(members),
        "members": members,
    }


def _wind_diagnostic(forcing_path: Path, diagnostic_range: tuple[float, float]) -> dict[str, dict]:
    """Per member: range of the three factors and the share of `delta_wind` outside the diagnostic interval (reported, never applied)."""
    df = pd.read_parquet(forcing_path, columns=["member", "delta_rsds", "delta_wind", "dT"])
    lo, hi = diagnostic_range
    out: dict[str, dict] = {}
    for member, g in df.groupby("member", observed=True):
        if member == REFERENCE_MEMBER_ID:
            continue
        w = g["delta_wind"].to_numpy(dtype="float64")
        out[str(member)] = {
            "delta_rsds": [float(g["delta_rsds"].min()), float(g["delta_rsds"].max())],
            "delta_wind": [float(np.nanmin(w)), float(np.nanmax(w))],
            "dT": [float(g["dT"].min()), float(g["dT"].max())],
            "range": [lo, hi],
            "fraction_outside_range": float(((w < lo) | (w > hi)).mean()),
        }
    return out


def _write_masked_empty(path: Path) -> None:
    empty = pd.DataFrame(
        {
            "cell_id": pd.Series(dtype="int64"),
            "member": pd.Series(dtype="object").astype(str),
            "delta_wind": pd.Series(dtype="float32"),
            "reason": pd.Series(dtype="object"),
        }
    )
    write_table(empty, path, schema_version=CLIMATE_TABLE_SCHEMA_VERSION, row_model=ForcingMaskedRow)


def build_forcing_v2(iso: str, experiments_yaml: Path, root: Path | None = None) -> dict:
    """`forcing.parquet`, an empty `forcing_masked.parquet` and `members.yaml` of the core window (F5/F6 contract), plus the table pair of the
    2071-2100 sensitivity window under `*_sensitivity_2071_2100*` (climate maps only). Returns a summary with the paths and row counts."""
    manifest, raw_root, cfg = acquisition_manifest()
    ensemble = load_ensemble(experiments_yaml)
    if ensemble.wind_ratio_neighbourhood_cells is None:
        raise F4V2Error("experiments.yaml gcm_ensemble.wind_ratio_neighbourhood_cells is required")
    verify_forcing_inputs(iso, cfg, manifest, raw_root)
    cells = country_cells(_aligned_mask(iso))
    out = data_dir(iso, "climate_forcing", root)
    out.mkdir(parents=True, exist_ok=True)
    registry = Isimip3bRegistry.load(core_paths.fetched_raw("isimip3b", "") / "isimip3b_registry.json")
    hazard = hazard_models(registry, iso, list(cfg["gcms"]))
    core = core_window(cfg)
    summary: dict = {"country": iso, "n_cells": len(cells), "tables": {}}
    sets = [("", core, [core], True)] + [(f"_{SENSITIVITY_STEM}", w, [core], False) for w in sensitivity_windows(cfg)]
    for suffix, window, hazard_windows, with_ref in sets:
        keys = member_keys(cfg, window)
        used: dict[str, list[Path]] = {}
        forcing_path = out / scaled_name("climate_forcing", f"forcing{suffix}.parquet")
        n_rows = write_forcing(
            forcing_frames_v2(
                cells, keys, manifest, raw_root, iso,
                neighbourhood=ensemble.wind_ratio_neighbourhood_cells,
                dt_threshold_k=ensemble.dt_isolated_native_cell_threshold_k,
                with_reference=with_ref, used=used,
            ),
            forcing_path,
        )
        diag = _wind_diagnostic(forcing_path, ensemble.wind_factor_diagnostic_range)
        doc = _members_manifest(iso, keys, used, manifest, raw_root, hazard, hazard_windows, diag, with_ref)
        members_path = out / scaled_name("climate_forcing", f"members{suffix}.yaml")
        members_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        entry = {"forcing": forcing_path, "members": members_path, "n_rows": n_rows, "n_members": len(keys), "window": f"{window.start}-{window.end}"}
        if with_ref:
            masked = out / scaled_name("climate_forcing", "forcing_masked.parquet")
            _write_masked_empty(masked)
            entry["forcing_masked"] = masked
        summary["tables"][suffix.lstrip("_") or "core"] = entry
    return summary


# ------------------------------------------------------------------------------------------------------------------------- hazard


def _isimip_hazard_file(registry: Isimip3bRegistry, iso: str, model: str, experiment: str, variable: str) -> Path:
    key = f"isimip3b/{model}/{experiment}/{variable}/{iso}"
    if not registry.is_complete(key):
        raise HazardDataError(f"hazard file of {key} is not registered or is incomplete")
    return Path(registry.entries[key].path)


def verify_hazard_inputs(iso: str, models: list[str], registry: Isimip3bRegistry) -> int:
    """Check the pins and the SHA-256 of every file `build_hazard_context_v2` reads for `iso` (M-F4-08). Returns the number of files.

    Every registered crop of the country is checked, so a file that is absent or changed in size is refused and does not turn its model into one
    without hazard channel. It is also the input gate of the phase `hazard_context` when it is about to be resumed.

    Raises:
        IntegrityError: a record is not the pinned one, or a file is absent, altered or without a recorded SHA-256.
    """
    check_pinned_hazard_registry(iso, core_paths.fetched_raw("isimip3b", "") / "isimip3b_registry.json")
    expected: dict[Path, str | None] = {
        Path(entry.path): entry.source_sha256
        for entry in registry.entries.values()
        if entry.country_code == iso and entry.gcm in models and entry.variable in HAZARD_VARIABLES
    }
    gust = core_paths.fetched_raw("era5", iso) / f"{iso}_fg10_annual_max.nc"
    expected[gust] = gust_sha256(iso, core_paths.fetched_raw("era5", "_global") / "era5_registry.json")
    return verify_files(expected)


def verify_hazard_context_inputs(iso: str) -> int:
    """`verify_hazard_inputs` with the registry and the models of the configuration."""
    cfg = load_config()
    registry = Isimip3bRegistry.load(core_paths.fetched_raw("isimip3b", "") / "isimip3b_registry.json")
    return verify_hazard_inputs(iso, list(cfg["gcms"]), registry)


def build_hazard_context_v2(iso: str, experiments_yaml: Path, root: Path | None = None) -> dict:
    """`hazard_context.parquet` for the members of the core window whose model has the whole hazard channel (five models x three SSPs when complete).

    A model without the channel is not skipped silently: the summary lists it under `models_without_hazard`.
    """
    _, _, cfg = acquisition_manifest()
    registry = Isimip3bRegistry.load(core_paths.fetched_raw("isimip3b", "") / "isimip3b_registry.json")
    verify_hazard_inputs(iso, list(cfg["gcms"]), registry)
    available = hazard_models(registry, iso, list(cfg["gcms"]))
    window = core_window(cfg)
    keys = [k for k in member_keys(cfg, window) if available[k.model]]
    if not keys:
        raise HazardDataError("no model carries the whole hazard channel")
    indicators = load_experiments(experiments_yaml).hazard_indicators
    cells = country_cells(_aligned_mask(iso))
    gust = era5_gust_mean_annual_max(
        core_paths.fetched_raw("era5", iso) / f"{iso}_fg10_annual_max.nc", cells["lat_c"].to_numpy(), cells["lon_c"].to_numpy()
    )
    frames = []
    for key in keys:
        fields = hazard_fields(
            _isimip_hazard_file(registry, iso, key.model, "historical", "tasmax"),
            _isimip_hazard_file(registry, iso, key.model, key.ssp, "tasmax"),
            _isimip_hazard_file(registry, iso, key.model, "historical", "pr"),
            _isimip_hazard_file(registry, iso, key.model, key.ssp, "pr"),
            (window.start, window.end),
            indicators,
        )
        frames.append(hazard_frame(cells, key.id, fields, gust, ISIMIP_MAX_DISTANCE_DEG))
    table = pd.concat(frames, ignore_index=True)
    table["member"] = table["member"].astype("category")
    path = data_dir(iso, "hazard_context", root) / scaled_name("hazard_context", "hazard_context.parquet")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_table(table, path, schema_version=CLIMATE_TABLE_SCHEMA_VERSION, row_model=HazardContextRow, compression="zstd")
    return {
        "country": iso,
        "n_cells": len(cells),
        "n_hazard_members": len(keys),
        "models_with_hazard": sorted({k.model for k in keys}),
        "models_without_hazard": sorted(m for m, ok in available.items() if not ok),
        "n_rows": len(table),
        "hazard_context": path,
    }


# ------------------------------------------------------------------------------------------------------------------------- phase summaries


class ForcingSummaryV2(BaseModel):
    """Output model of `climate_forcing` on the ISIMIP3b chain: the core-window tables and the 2071-2100 sensitivity pair."""

    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_cells: int
    n_members: int
    n_rows: int
    window: str
    forcing: Path
    forcing_masked: Path
    members: Path
    forcing_sensitivity: Path
    members_sensitivity: Path
    n_sensitivity_members: int
    n_sensitivity_rows: int


class HazardSummaryV2(BaseModel):
    """Output model of `hazard_context` on the ISIMIP3b chain."""

    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_cells: int
    n_hazard_members: int
    n_rows: int
    hazard_context: Path
    models_with_hazard: list[str]
    models_without_hazard: list[str]


def forcing_summary(s: dict) -> ForcingSummaryV2:
    """The `build_forcing_v2` result as the output model of the phase."""
    core, sens = s["tables"]["core"], s["tables"][SENSITIVITY_STEM]
    return ForcingSummaryV2(
        country_code=s["country"], n_cells=s["n_cells"], n_members=core["n_members"], n_rows=core["n_rows"], window=core["window"],
        forcing=core["forcing"], forcing_masked=core["forcing_masked"], members=core["members"],
        forcing_sensitivity=sens["forcing"], members_sensitivity=sens["members"],
        n_sensitivity_members=sens["n_members"], n_sensitivity_rows=sens["n_rows"],
    )


def hazard_summary(s: dict) -> HazardSummaryV2:
    """The `build_hazard_context_v2` result as the output model of the phase."""
    return HazardSummaryV2(
        country_code=s["country"], n_cells=s["n_cells"], n_hazard_members=s["n_hazard_members"], n_rows=s["n_rows"],
        hazard_context=s["hazard_context"], models_with_hazard=s["models_with_hazard"], models_without_hazard=s["models_without_hazard"],
    )
