"""Sensitivity of the solar and wind components of M1 (METHODOLOGY M-M1-02, M-F5-02, M-F5-03; DEC-121).

Solar: `S = delta_rsds (1 + gamma dT) - 1`, the relative change of `CF_m / CF_0` of M-F5-02 (the reference `CF_0` of the pixel cancels).
Wind: `S = CF_m / CF_m0 - 1`, the F5 kernel (`wind_cf_member`, unchanged) evaluated on the Weibull resources of the 0.01 degree pixel that contains the plant,
for the member and for the reference member `m0` (no change). `eta_loss` multiplies both capacity factors and cancels in the ratio. No proxy such as
`delta_wind - 1` is used, and a plant whose pixel, member inputs or reference capacity factor is missing has no sensitivity: the value stays missing.

The pixel of a plant is read from the F2b resource rasters, not from the F5 cell reader: that reader keeps only the pixels that F3 finds eligible, and
an existing plant may stand on one that is not.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
import rasterio.transform
from rasterio.windows import Window

from geofrea.technical_potential.cf_models import CfSettings
from geofrea.technical_potential.cf_table import cf_integral
from geofrea.technical_potential.weibull_cf import wind_cf_member
from geofrea.technical_potential.wind_profile import resource_at_hub_height

_LAYER = re.compile(r"^(weibull_a|weibull_k|air_density)_(\d+)m$")
FLAG_NO_PIXEL = "no_resource_pixel"  # the plant is outside the resource rasters or on a missing value of a layer
FLAG_NO_REFERENCE_CF = (
    "reference_cf_zero"  # the capacity factor of `m0` is zero: the ratio is undefined
)


class AtmosphericError(ValueError):
    """The inputs do not define the sensitivity (nothing is filled)."""


def solar_sensitivity(delta_rsds: np.ndarray, d_t: np.ndarray, gamma: float) -> np.ndarray:
    """`S = delta_rsds (1 + gamma dT) - 1`. NaN stays NaN; a negative irradiance ratio or a negative temperature factor is not physical and raises."""
    r = np.asarray(delta_rsds, dtype="float64")
    t = np.asarray(d_t, dtype="float64")
    if not np.isfinite(gamma):
        raise AtmosphericError("gamma must be finite")
    factor = 1.0 + gamma * t
    if np.any(r[np.isfinite(r)] < 0):
        raise AtmosphericError("delta_rsds must not be negative")
    if np.any(factor[np.isfinite(factor)] < 0):
        raise AtmosphericError("1 + gamma * dT must not be negative")
    return r * factor - 1.0


@dataclass(frozen=True)
class WindPixelInputs:
    """The F5 settings of the wind technology and the F2b resource rasters (`<layer>.tif`, 0.01 degree) named by `settings.resource_layers`."""

    settings: CfSettings
    resource_paths: Mapping[str, Path]


def _heights(settings: CfSettings) -> dict[str, dict[float, str]]:
    by: dict[str, dict[float, str]] = {"weibull_a": {}, "weibull_k": {}, "air_density": {}}
    for name in settings.resource_layers:
        m = _LAYER.match(name)
        if m is None:
            raise AtmosphericError(
                f"resource layer {name!r} is not <weibull_a|weibull_k|air_density>_<height>m"
            )
        by[m.group(1)][float(m.group(2))] = name
    return by


def sample_layers(
    paths: Mapping[str, Path], lon: np.ndarray, lat: np.ndarray
) -> dict[str, np.ndarray]:
    """Value of every raster at each point (float32 cast to float64 as in F5): the pixel that contains the point, NaN outside the raster or on nodata."""
    lon, lat = np.asarray(lon, dtype="float64"), np.asarray(lat, dtype="float64")
    out: dict[str, np.ndarray] = {}
    for name, path in paths.items():
        values = np.full(lon.shape, np.nan)
        with rasterio.open(path) as src:
            rows, cols = rasterio.transform.rowcol(src.transform, lon, lat)
            rows, cols = np.asarray(rows), np.asarray(cols)
            for i in np.flatnonzero(
                (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
            ):
                v = src.read(
                    1, window=Window(int(cols[i]), int(rows[i]), 1, 1), masked=True
                ).astype("float32")
                values[i] = float(np.ma.filled(v.astype("float64"), np.nan)[0, 0])
        out[name] = values
    return out


def plant_resources(
    inputs: WindPixelInputs, lon: np.ndarray, lat: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """`(A_H, k_H, rho_H, ok)` at the pixel of each plant; `ok` is False where a layer is missing (the three arrays are NaN there)."""
    heights = _heights(inputs.settings)
    layers = sample_layers(
        {name: inputs.resource_paths[name] for name in inputs.settings.resource_layers}, lon, lat
    )
    ok = (
        np.logical_and.reduce([np.isfinite(v) for v in layers.values()])
        if layers
        else np.zeros(np.shape(lon), bool)
    )
    n = len(ok)
    a_h, k_h, rho_h = (np.full(n, np.nan) for _ in range(3))
    if ok.any():
        pick = {p: {h: layers[name][ok] for h, name in hs.items()} for p, hs in heights.items()}
        a_h[ok], k_h[ok], rho_h[ok] = resource_at_hub_height(
            pick["weibull_a"],
            pick["weibull_k"],
            pick["air_density"],
            float(inputs.settings.parameters["hub_height_m"]),
        )
    return a_h, k_h, rho_h, ok


def wind_cf_ratio(
    a_h: np.ndarray,
    k_h: np.ndarray,
    rho_h: np.ndarray,
    d_t: np.ndarray,
    delta_wind: np.ndarray,
    settings: CfSettings,
) -> np.ndarray:
    """`CF_m / CF_m0` per row (one row per plant and member, 1-D arrays of one length). NaN where an input is missing or `CF_m0` is not positive."""
    a_h, k_h, rho_h, d_t, delta_wind = (
        np.asarray(x, dtype="float64") for x in (a_h, k_h, rho_h, d_t, delta_wind)
    )
    if settings.curve is None:
        raise AtmosphericError("the wind sensitivity needs the reference turbine curve")
    valid = (
        np.isfinite(a_h)
        & np.isfinite(k_h)
        & np.isfinite(rho_h)
        & np.isfinite(d_t)
        & np.isfinite(delta_wind)
        & (a_h > 0)
        & (k_h > 0)
    )
    out = np.full(a_h.shape, np.nan)
    if not valid.any():
        return out
    curve = settings.curve
    rho0 = (
        settings.rho0
        if curve.reference_density_kg_m3 is None
        else float(curve.reference_density_kg_m3)
    )
    eta = float(settings.parameters["eta_loss"])
    integral = (
        None
        if settings.wind_cf_integral == "exact"
        else cf_integral(curve, settings.wind_cf_integral)
    )
    args = (curve, eta, rho0, settings.t_star_k, integral)
    cf_m = wind_cf_member(
        a_h[valid], k_h[valid], rho_h[valid], d_t[valid], delta_wind[valid], *args
    )
    cf_0 = wind_cf_member(
        a_h[valid], k_h[valid], rho_h[valid], np.zeros(valid.sum()), np.ones(valid.sum()), *args
    )
    out[valid] = np.where(cf_0 > 0, cf_m / np.where(cf_0 > 0, cf_0, 1.0), np.nan)
    return out
