"""Technical proof, on synthetic fixtures only, that the F5 wind kernel can be evaluated at the 0.01 degree pixel of a plant (Session 4B, D-A1).

The proof calls the F5 kernel unchanged (`resource_at_hub_height`, `wind_cf_member`) on the resources of the pixel that contains the plant and
forms `CF(member) / CF(m0)` at that pixel. It checks coordinates and raster transform, nodata, plants outside the raster, pixels the F3
eligibility mask would drop, the `m0` denominator, the member inputs of F4 and the role of `eta_loss`. No empirical value is produced. The sampler
below is a test-local helper: the production module is written only after the decisions of the session are recorded.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rasterio
import rasterio.transform

from geofrea.core.constants import (
    CELL_DEG,
    CELL_NESTING_PIXELS,
    CELL_ORIGIN_LAT,
    CELL_ORIGIN_LON,
    ISA_T0_K,
    RHO0_KG_M3,
)
from geofrea.land_eligibility.cells import cell_id, cell_row_col, pixel_row_area_km2
from geofrea.technical_potential.pixel_inputs import read_cell_pixels
from geofrea.technical_potential.power_curve import load_power_curve
from geofrea.technical_potential.weibull_cf import wind_cf_member
from geofrea.technical_potential.wind_profile import resource_at_hub_height
from tests.oracles.weibull_cf import member_cf_ratio

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CURVE = load_power_curve(REPO / "tests" / "fixtures" / "power_curves" / "synthetic_curve.yaml")
K = CELL_NESTING_PIXELS
PIXEL_DEG = CELL_DEG / K
ROW0, COL0 = 1000, 2000
H, W = 2 * K, 3 * K
X0, Y0 = CELL_ORIGIN_LON + COL0 * CELL_DEG, CELL_ORIGIN_LAT - ROW0 * CELL_DEG
TRANSFORM = rasterio.Affine(PIXEL_DEG, 0.0, X0, 0.0, -PIXEL_DEG, Y0)
HEIGHTS = (100, 150, 200)
PRODUCTS = ("weibull_a", "weibull_k", "air_density")
LAYERS = tuple(f"{p}_{h}m" for p in PRODUCTS for h in HEIGHTS)
HUB_M = 125.0
NODATA = -9999.0


def _write(path: Path, grid: np.ndarray) -> Path:
    with rasterio.open(
        path, "w", driver="GTiff", dtype="float32", count=1, nodata=NODATA, crs="EPSG:4326", transform=TRANSFORM, height=H, width=W
    ) as dst:  # fmt: skip
        dst.write(np.where(np.isfinite(grid), grid, NODATA).astype("float32"), 1)
    return path


@pytest.fixture
def world(tmp_path):
    rng = np.random.default_rng(4242)
    fraction = rng.uniform(0.2, 1.0, (H, W))
    fraction[7, 8] = 0.0  # a pixel the F3 mask drops although its resources are finite
    base = {"weibull_a": rng.uniform(5.0, 11.0, (H, W)), "weibull_k": rng.uniform(1.6, 2.8, (H, W)), "air_density": rng.uniform(1.0, 1.2, (H, W))}
    grids = {
        f"{p}_{h}m": base[p] * (1.0 + slope * (h - 100) / 50.0)
        for p, slope in {"weibull_a": 0.08, "weibull_k": 0.03, "air_density": -0.01}.items()
        for h in HEIGHTS
    }
    # the plant pixel (2, 3) has no value in one layer of the stack
    grids["weibull_k_150m"] = grids["weibull_k_150m"].copy()
    grids["weibull_k_150m"][2, 3] = np.nan
    paths = {name: _write(tmp_path / f"{name}.tif", g) for name, g in grids.items()}
    paths["fraction"] = _write(tmp_path / "fraction.tif", fraction)
    return {"paths": paths, "grids": grids, "fraction": fraction}


def pixel_of(lon: float, lat: float) -> tuple[int, int]:
    """Row and column of the pixel containing a point: the independent definition (floor of the offset in pixels, north-up grid)."""
    return int(np.floor((Y0 - lat) / PIXEL_DEG)), int(np.floor((lon - X0) / PIXEL_DEG))


def sample_layers(paths: dict[str, Path], lon: float, lat: float) -> dict[str, float]:
    """Value of every resource layer at a point, NaN outside the raster or on nodata. Test-local sampler (the pixel is `rowcol`, not a cell mean)."""
    out = {}
    for name in LAYERS:
        with rasterio.open(paths[name]) as src:
            r, c = rasterio.transform.rowcol(src.transform, lon, lat)
            if not (0 <= r < src.height and 0 <= c < src.width):
                out[name] = np.nan
                continue
            v = src.read(1, window=((r, r + 1), (c, c + 1)), masked=True)
            out[name] = float(np.ma.filled(v.astype("float64"), np.nan)[0, 0])
    return out


def plant_cf(values: dict[str, float], d_t: float, delta_wind: float, eta: float = 0.85) -> float:
    by = {p: {float(h): np.array([values[f"{p}_{h}m"]]) for h in HEIGHTS} for p in PRODUCTS}
    if not all(np.isfinite(v) for v in values.values()):
        return np.nan
    a_h, k_h, rho_h = resource_at_hub_height(by["weibull_a"], by["weibull_k"], by["air_density"], HUB_M)
    return float(wind_cf_member(a_h, k_h, rho_h, np.array([d_t]), np.array([delta_wind]), CURVE, eta, RHO0_KG_M3, ISA_T0_K)[0])


def plant_ratio(values: dict[str, float], d_t: float, delta_wind: float, eta: float = 0.85) -> float:
    """`CF(member) / CF(m0)` at the plant pixel; NaN when a resource is missing or when the denominator is not positive (no proxy, no zero)."""
    base = plant_cf(values, 0.0, 1.0, eta)
    if not np.isfinite(base) or base <= 0:
        return np.nan
    return plant_cf(values, d_t, delta_wind, eta) / base


def center(row: int, col: int) -> tuple[float, float]:
    return X0 + (col + 0.5) * PIXEL_DEG, Y0 - (row + 0.5) * PIXEL_DEG


def test_the_pixel_of_a_point_agrees_with_the_independent_definition_and_the_stored_value(world):
    rng = np.random.default_rng(1)
    for _ in range(25):
        r, c = int(rng.integers(0, H)), int(rng.integers(0, W))
        if (r, c) == (2, 3):
            continue
        lon = X0 + (c + rng.uniform(0.02, 0.98)) * PIXEL_DEG
        lat = Y0 - (r + rng.uniform(0.02, 0.98)) * PIXEL_DEG
        assert pixel_of(lon, lat) == (r, c)
        got = sample_layers(world["paths"], lon, lat)
        for name in LAYERS:
            assert got[name] == float(world["grids"][name][r, c].astype("float32")), (name, r, c)


def test_the_west_and_north_edges_belong_to_the_first_pixel_and_a_point_beyond_the_raster_is_missing(world):
    assert pixel_of(X0, Y0) == (0, 0)
    assert all(np.isfinite(v) for v in sample_layers(world["paths"], X0 + 1e-9, Y0 - 1e-9).values())
    for lon, lat in ((X0 - 0.001, Y0 - 0.02), (X0 + W * PIXEL_DEG + 0.001, Y0 - 0.02), (X0 + 0.02, Y0 + 0.001), (X0 + 0.02, Y0 - H * PIXEL_DEG - 0.001)):
        values = sample_layers(world["paths"], lon, lat)
        assert all(np.isnan(v) for v in values.values())  # not clamped to the nearest edge pixel
        assert np.isnan(plant_ratio(values, 1.0, 0.9))


def test_nodata_in_one_layer_gives_a_missing_ratio_and_not_zero_one_or_a_proxy(world):
    lon, lat = center(2, 3)
    values = sample_layers(world["paths"], lon, lat)
    assert np.isnan(values["weibull_k_150m"]) and np.isfinite(values["weibull_a_100m"])
    assert np.isnan(plant_ratio(values, 1.0, 0.9))
    assert np.isnan(plant_cf(values, 0.0, 1.0))


def test_a_pixel_dropped_by_the_f3_mask_is_still_evaluated_at_the_plant_but_not_served_by_the_cell_reader(world):
    assert world["fraction"][7, 8] == 0.0
    values = sample_layers(world["paths"], *center(7, 8))
    assert all(np.isfinite(v) for v in values.values()) and np.isfinite(plant_ratio(values, 1.0, 0.9))
    finite = np.logical_and.reduce([np.isfinite(world["grids"][n].astype("float32")) for n in LAYERS])
    area = np.where((world["fraction"] > 0) & finite, world["fraction"], 0.0).astype("float32").astype("float64") * pixel_row_area_km2(TRANSFORM, H)[:, None]
    rows, cols = np.meshgrid(np.arange(2), np.arange(3), indexing="ij")
    cells = pd.DataFrame({"cell_id": cell_id(ROW0 + rows.ravel(), COL0 + cols.ravel()), "row": ROW0 + rows.ravel(), "col": COL0 + cols.ravel()})
    cells["eligible_area_km2"] = area.reshape(2, K, 3, K).sum(axis=(1, 3)).ravel()
    pixels = read_cell_pixels(cells, world["paths"]["fraction"], {n: world["paths"][n] for n in LAYERS})
    assert pixels.counts[4] == K * K - 1  # cell (1, 1) lost the pixel (7, 8): the reader serves eligible pixels only, so a plant needs its own sampler
    assert pixels.counts[0] == K * K - 1  # cell (0, 0) lost the pixel (2, 3), which has a missing layer


def test_the_plant_ratio_is_the_kernel_at_the_pixel_over_the_kernel_of_m0_and_matches_the_f5_oracle_at_zero_warming(world):
    lon, lat = center(5, 11)
    values = sample_layers(world["paths"], lon, lat)
    by = {p: {float(h): np.array([values[f"{p}_{h}m"]]) for h in HEIGHTS} for p in PRODUCTS}
    a_h, k_h, rho_h = resource_at_hub_height(by["weibull_a"], by["weibull_k"], by["air_density"], HUB_M)
    for delta_wind in (0.85, 0.97, 1.0, 1.05, 1.2):
        oracle = member_cf_ratio(a_h, k_h, rho_h, np.array([delta_wind]), CURVE, RHO0_KG_M3)[0]
        assert plant_ratio(values, 0.0, delta_wind) == pytest.approx(oracle, rel=1e-12)


def test_the_reference_member_has_ratio_one_and_sensitivity_zero(world):
    values = sample_layers(world["paths"], *center(4, 9))
    assert plant_ratio(values, 0.0, 1.0) == 1.0


def test_warming_lowers_the_density_and_the_ratio_by_the_f5_density_law(world):
    values = sample_layers(world["paths"], *center(3, 6))
    by = {p: {float(h): np.array([values[f"{p}_{h}m"]]) for h in HEIGHTS} for p in PRODUCTS}
    a_h, k_h, rho_h = resource_at_hub_height(by["weibull_a"], by["weibull_k"], by["air_density"], HUB_M)
    d_t, dw = 2.5, 0.98
    rho_m = rho_h * ISA_T0_K / (ISA_T0_K + d_t)
    a_m = a_h * (rho_m / RHO0_KG_M3) ** (1 / 3) * dw
    from geofrea.technical_potential.weibull_cf import weibull_capacity_factor

    expected = weibull_capacity_factor(a_m, k_h, CURVE)[0] / weibull_capacity_factor(a_h * (rho_h / RHO0_KG_M3) ** (1 / 3), k_h, CURVE)[0]
    assert plant_ratio(values, d_t, dw) == pytest.approx(expected, rel=1e-12)


def test_eta_loss_cancels_in_the_ratio_so_the_central_value_does_not_change_the_sensitivity(world):
    values = sample_layers(world["paths"], *center(6, 2))
    ratios = [plant_ratio(values, 1.5, 0.95, eta) for eta in (0.5, 0.7, 0.85, 1.0)]
    assert max(ratios) - min(ratios) < 1e-13
    assert plant_cf(values, 1.5, 0.95, 0.85) == pytest.approx(0.85 * plant_cf(values, 1.5, 0.95, 1.0), rel=1e-14)


def test_the_plant_pixel_ratio_differs_from_the_ratio_of_the_cell_mean_resource_so_the_pixel_is_needed(world):
    r, c = 5, 7  # a pixel of the cell (1, 1)
    values = sample_layers(world["paths"], *center(r, c))
    block = {n: float(world["grids"][n][K : 2 * K, K : 2 * K].astype("float32").mean()) for n in LAYERS}
    assert abs(plant_ratio(values, 3.0, 0.9) - plant_ratio(block, 3.0, 0.9)) > 1e-4


def test_a_zero_reference_capacity_factor_leaves_the_ratio_undefined(world):
    values = {n: (0.05 if n.startswith("weibull_a") else 2.0 if n.startswith("weibull_k") else 1.1) for n in LAYERS}
    assert plant_cf(values, 0.0, 1.0) == 0.0
    assert np.isnan(plant_ratio(values, 0.0, 1.2))


def test_the_member_inputs_are_those_of_the_f4_cell_of_the_plant_and_an_absent_cell_member_is_missing(world):
    lon, lat = center(7, 8)
    row, col = cell_row_col(lat, lon)  # the F4 cell is the one of the active lattice that contains the plant
    cid = int(cell_id(row, col))
    assert (int(row), int(col)) == (ROW0 + 1, COL0 + 1)
    forcing = pd.DataFrame(
        {"cell_id": [cid, cid, cid + 1], "member": ["m0", "m_a", "m_a"], "dT": [0.0, 2.0, 9.0], "delta_wind": [1.0, 0.9, 0.5]}
    )
    values = sample_layers(world["paths"], lon, lat)

    def ratio_of(member: str) -> float:
        hit = forcing[(forcing["cell_id"] == cid) & (forcing["member"] == member)]
        if hit.empty or not np.isfinite(hit["delta_wind"].iloc[0]):
            return np.nan
        return plant_ratio(values, float(hit["dT"].iloc[0]), float(hit["delta_wind"].iloc[0]))

    assert ratio_of("m0") == 1.0  # the reference row of F4 is d_t = 0, delta_wind = 1
    assert ratio_of("m_a") == plant_ratio(values, 2.0, 0.9)  # not the row of the neighbour cell
    assert np.isnan(ratio_of("m_missing"))
    forcing.loc[1, "delta_wind"] = np.nan  # a member without a wind channel
    assert np.isnan(ratio_of("m_a"))
