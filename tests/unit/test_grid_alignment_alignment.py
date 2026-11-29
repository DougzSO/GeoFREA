"""Unit tests for geofrea.grid_alignment.alignment (the phase entry point)."""

from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, Polygon

import geofrea.grid_alignment.alignment as alignment_module
import geofrea.grid_alignment.layers as layers_module
import geofrea.grid_alignment.raster_alignment as raster_alignment_module
from geofrea.core import paths
from geofrea.core.config_loader import load_parameters
from geofrea.core.orchestrator import PhaseContext
from geofrea.grid_alignment.alignment import (
    _read_clipped_with_cache,
    _verify_alignment,
    run_grid_alignment_phase,
)
from geofrea.grid_alignment.reference_grid import build_reference_grid
from geofrea.grid_alignment.schemas import GridAlignmentInputs

REPO_ROOT = Path(__file__).resolve().parents[2]
PARAMETERS_JSON = REPO_ROOT / "config" / "parameters.json"


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    """Interim caches (A-08, `paths.interim()`) live under GEOFREA_DATA_DIR: isolate it per test."""
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path / "data_dir"))


_SP = 400  # samples per degree of the synthetic GLO-30 tiles (4 x 4 per 0.01 degree pixel); the real tiles have 3600


@pytest.fixture(autouse=True)
def _small_glo30_tiles(monkeypatch):
    monkeypatch.setattr(raster_alignment_module, "_GLO30_SAMPLES_PER_DEGREE", _SP)


def _inputs(**kwargs) -> GridAlignmentInputs:
    """GridAlignmentInputs with the settings.yaml-sourced fields a real run always supplies."""
    kwargs.setdefault("distance_cap_km", 100.0)
    kwargs.setdefault("resolution_deg", 0.01)
    return GridAlignmentInputs(**kwargs)


_ORIGIN_LON, _ORIGIN_LAT = -9.0, 39.0
_RES = 0.01


def _square(cx: float, cy: float, half_side: float) -> Polygon:
    return Polygon(
        [
            (cx - half_side, cy - half_side),
            (cx + half_side, cy - half_side),
            (cx + half_side, cy + half_side),
            (cx - half_side, cy + half_side),
        ]
    )


def _country_gdf(
    cx: float = _ORIGIN_LON + 0.2, cy: float = _ORIGIN_LAT - 0.2, half_side: float = 0.15
) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(geometry=[_square(cx, cy, half_side)], crs="EPSG:4326")


def _context(tmp_path: Path, country_code: str = "PRT") -> PhaseContext:
    country_params = load_parameters(PARAMETERS_JSON).countries[country_code]
    return PhaseContext(
        country_code=country_code,
        country_params=country_params,
        outputs_dir=tmp_path,
        prior_results={},
    )


def _write_dem_tile(tmp_path: Path, z: float | np.ndarray) -> list[Path]:
    """The synthetic GLO-30 tile (38 N, 9 W) that holds the test country; its first sample is on the integer corner (39 N, 9 W)."""
    data = (
        np.full((_SP, _SP), z, dtype="float32")
        if np.isscalar(z)
        else np.asarray(z, dtype="float32")
    )
    path = tmp_path / "Copernicus_DSM_COG_10_N38_00_W009_00_DEM.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=_SP,
        width=_SP,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(-9.0 - 0.5 / _SP, 39.0 + 0.5 / _SP, 1 / _SP, 1 / _SP),
    ) as dst:
        dst.write(data, 1)
    return [path]


def _write_raster(path: Path, value: float, size: int = 60) -> None:
    transform = from_origin(_ORIGIN_LON, _ORIGIN_LAT, _RES, _RES)
    data = np.full((size, size), value, dtype="float32")
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=size,
        width=size,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(data, 1)


# ─── _verify_alignment() (isolated) ───


@pytest.mark.unit
def test_verify_alignment_raises_runtime_error_on_dimension_mismatch(tmp_path):
    country_gdf = _country_gdf()
    grid = build_reference_grid(country_gdf, resolution_deg=_RES)

    bad_path = tmp_path / "bad.tif"
    transform = from_origin(_ORIGIN_LON, _ORIGIN_LAT, _RES, _RES)
    with rasterio.open(
        bad_path,
        "w",
        driver="GTiff",
        height=3,
        width=3,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(np.ones((3, 3), dtype="float32"), 1)

    with pytest.raises(RuntimeError, match="Topology mismatch"):
        _verify_alignment({"elevation": bad_path}, grid)


@pytest.mark.unit
def test_verify_alignment_passes_for_matching_dimensions_and_none_entries(tmp_path):
    country_gdf = _country_gdf()
    grid = build_reference_grid(country_gdf, resolution_deg=_RES)

    good_path = tmp_path / "good.tif"
    _write_raster(good_path, value=1.0, size=grid.width)
    # Height/width may differ if grid isn't square — force exact match.
    transform = from_origin(_ORIGIN_LON, _ORIGIN_LAT, _RES, _RES)
    with rasterio.open(
        good_path,
        "w",
        driver="GTiff",
        height=grid.height,
        width=grid.width,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(np.ones((grid.height, grid.width), dtype="float32"), 1)

    _verify_alignment({"elevation": good_path, "roads": None}, grid)  # must not raise


# ─── run_grid_alignment_phase(): RuntimeError propagation (item 2) ───


@pytest.mark.unit
def test_run_grid_alignment_phase_propagates_topology_mismatch_uncaught(tmp_path):
    country_gdf = _country_gdf()
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, 100.0), country_gdf=country_gdf)
    context = _context(tmp_path)

    def bad_elevation(tiles, grid, *args, elevation_out=None, slope_out=None, counts_out=None, **kwargs):
        transform = from_origin(_ORIGIN_LON, _ORIGIN_LAT, _RES, _RES)
        for out_path in (elevation_out, slope_out):
            with rasterio.open(
                out_path,
                "w",
                driver="GTiff",
                height=3,
                width=3,
                count=1,
                dtype="float32",
                crs="EPSG:4326",
                transform=transform,
                nodata=-9999.0,
            ) as dst:
                dst.write(np.ones((3, 3), dtype="float32"), 1)
        return {"elevation": elevation_out, "slope": slope_out, "slope_counts": None}

    with (
        patch.object(layers_module, "glo30_aligned_outputs", side_effect=bad_elevation),
        pytest.raises(RuntimeError, match="Topology mismatch"),
    ):
        run_grid_alignment_phase(context, inputs)


@pytest.mark.unit
def test_run_grid_alignment_phase_has_no_try_except_around_verify_alignment():
    # Static guard, independent of the dynamic test above: parse this
    # module's own source and confirm no try/except statement's body
    # contains the _verify_alignment call. A future edit that wraps it
    # in a broad try/except (silently reintroducing the anti-pattern
    # Passo 3 item 2 explicitly ruled out) will fail this test.
    import ast
    import inspect

    source = inspect.getsource(alignment_module.run_grid_alignment_phase)
    tree = ast.parse(source)

    class _TryVisitor(ast.NodeVisitor):
        found_verify_inside_try = False

        def visit_Try(self, node):
            for child in ast.walk(node):
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Name)
                    and child.func.id == "_verify_alignment"
                ):
                    self.found_verify_inside_try = True
            self.generic_visit(node)

    visitor = _TryVisitor()
    visitor.visit(tree)
    assert visitor.found_verify_inside_try is False


# ─── _execute_or_load()'s own cache paths (alignment-level, distinct
# from the vector-clip cache tested above) ───


@pytest.mark.unit
def test_run_grid_alignment_phase_reuses_already_aligned_raster_on_second_call(tmp_path):
    # _execute_or_load()'s own cache: a second call, with the reference
    # grid unchanged (same country_gdf/resolution), must reuse the
    # already-aligned elevation tif from the first call rather than
    # calling reproject_to_grid() again.
    country_gdf = _country_gdf()
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, 55.0), country_gdf=country_gdf)
    context = _context(tmp_path)

    first = run_grid_alignment_phase(context, inputs)
    assert first.elevation is not None and first.slope is not None

    def fail_if_called(*a, **k):
        raise AssertionError(
            "glo30_aligned_outputs() was called again — alignment cache was NOT reused!"
        )

    with patch.object(
        layers_module, "glo30_aligned_outputs", side_effect=fail_if_called
    ):
        second = run_grid_alignment_phase(context, inputs)

    assert second.elevation == first.elevation and second.slope == first.slope


@pytest.mark.unit
def test_run_grid_alignment_phase_logs_and_returns_none_when_layer_fn_yields_nothing(tmp_path):
    # condition=True (grid_source exists on disk) but the loaded data
    # has no overlap with the country bbox -> load_vector_bbox() itself
    # returns None -> rasterize_linear_distance(None, ...) returns None
    # -> _execute_or_load()'s "result is None" branch, not the
    # condition=False early-return tested elsewhere.
    country_gdf = _country_gdf()
    far_away_grid_line = gpd.GeoDataFrame(
        geometry=[LineString([(80.0, 80.0), (81.0, 81.0)])], crs="EPSG:4326"
    )
    grid_source = tmp_path / "grid_far.geojson"
    far_away_grid_line.to_file(grid_source, driver="GeoJSON")
    inputs = _inputs(grid_source=grid_source, country_gdf=country_gdf)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert result.grid is None


@pytest.mark.unit
def test_run_grid_alignment_phase_recomputes_when_cached_raster_dims_mismatch(tmp_path):
    # _execute_or_load()'s dims-mismatch branch: a pre-existing aligned
    # elevation tif with the WRONG dimensions for the current reference
    # grid must be unlinked and recomputed, not returned as-is (that
    # would silently defeat _verify_alignment()'s whole purpose).
    country_gdf = _country_gdf()
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, 55.0), country_gdf=country_gdf)
    context = _context(tmp_path)

    stale_path = (
        context.outputs_dir / "PRT" / "grid_alignment" / "artifacts" / "PRT_elevation_aligned.tif"
    )
    stale_path.parent.mkdir(parents=True)
    transform = from_origin(_ORIGIN_LON, _ORIGIN_LAT, _RES, _RES)
    with rasterio.open(
        stale_path,
        "w",
        driver="GTiff",
        height=2,
        width=2,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dst:
        dst.write(np.ones((2, 2), dtype="float32"), 1)

    result = run_grid_alignment_phase(context, inputs)

    assert result.elevation is not None
    with rasterio.open(result.elevation) as src:
        assert (src.height, src.width) == (result.grid_metadata.height, result.grid_metadata.width)


# ─── Happy path / result shape ───


@pytest.mark.unit
def test_run_grid_alignment_phase_minimal_inputs_produces_result(tmp_path):
    country_gdf = _country_gdf()
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, 123.0), country_gdf=country_gdf)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert result.country_code == "PRT"
    assert result.elevation is not None
    assert result.elevation.exists()
    with rasterio.open(result.elevation) as src:
        assert (src.height, src.width) == (result.grid_metadata.height, result.grid_metadata.width)
        assert np.nanmax(src.read(1)) == pytest.approx(123.0)
    assert result.roads is None
    assert result.grid is None


@pytest.mark.unit
def test_run_grid_alignment_phase_missing_layers_leave_none_without_error(tmp_path):
    country_gdf = _country_gdf()
    inputs = _inputs(country_gdf=country_gdf)  # nothing else provided

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    for field in (
        "elevation",
        "slope",
        "solar",
        "land_cover",
        "population",
        "roads",
        "grid",
        "lakes",
        "rivers",
    ):
        assert getattr(result, field) is None
    assert result.wind_layers == {}


@pytest.mark.unit
def test_run_grid_alignment_phase_saves_grid_metadata_json(tmp_path):
    country_gdf = _country_gdf()
    inputs = _inputs(country_gdf=country_gdf)
    context = _context(tmp_path)

    result = run_grid_alignment_phase(context, inputs)

    meta_path = (
        context.outputs_dir / "PRT" / "grid_alignment" / "artifacts" / "PRT_grid_metadata.json"
    )
    assert meta_path.exists()
    import json

    on_disk = json.loads(meta_path.read_text(encoding="utf-8"))
    assert on_disk["width"] == result.grid_metadata.width
    assert on_disk["height"] == result.grid_metadata.height


def _pixel_of_each_sample(grid):
    """Grid row and column of every sample row and column of the synthetic tile: the pixel that holds its centre, an edge going below and east."""
    lat = 39.0 - np.arange(_SP) / _SP
    lon = -9.0 + np.arange(_SP) / _SP
    res = abs(grid.transform.a)
    row = np.floor((grid.transform.f - lat) / res + 1e-6).astype(int)
    col = np.floor((lon - grid.transform.c) / res + 1e-6).astype(int)
    return row, col


@pytest.mark.unit
def test_aligned_elevation_is_the_mean_of_the_samples_of_each_pixel_with_no_displacement(tmp_path):
    country_gdf = _country_gdf()
    grid = build_reference_grid(country_gdf, resolution_deg=_RES)
    row, col = _pixel_of_each_sample(grid)
    z = (1000 + 10 * row[:, None] + col[None, :]).astype(
        "float32"
    )  # every sample carries its pixel
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, z), country_gdf=country_gdf)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    with rasterio.open(result.elevation) as src:
        elevation, nodata = src.read(1), src.nodata
    rr, cc = np.nonzero(grid.country_mask)
    # a pixel's elevation is the value its own samples carry: no pixel is shifted (the bundled file was displaced by 0.4 pixel)
    assert np.allclose(elevation[rr, cc], 1000 + 10 * rr + cc)
    assert (elevation[~grid.country_mask] == nodata).all()


@pytest.mark.unit
def test_elevation_and_slope_share_the_same_valid_pixels_and_have_no_seams(tmp_path):
    country_gdf = _country_gdf()
    grid = build_reference_grid(country_gdf, resolution_deg=_RES)
    lat = 39.0 - np.arange(_SP) / _SP
    z = np.tile((lat * 111_000.0 * 0.2)[:, None], (1, _SP))  # a uniform slope of atan(0.2)
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, z), country_gdf=country_gdf)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    with rasterio.open(result.elevation) as e, rasterio.open(result.slope) as sl:
        elevation, slope = e.read(1), sl.read(1)
        e_nodata, s_nodata = e.nodata, sl.nodata
    inside = grid.country_mask
    # no pixel of the country has a slope and no elevation, or the reverse, and neither has seam lines of missing values
    assert ((elevation[inside] != e_nodata) == (slope[inside] != s_nodata)).all()
    assert (elevation[inside] != e_nodata).all()
    assert np.allclose(slope[inside], np.degrees(np.arctan(0.2)), atol=0.3)


@pytest.mark.unit
def test_run_grid_alignment_phase_multi_polygon_country_gdf_does_not_crash(tmp_path):
    # grid_alignment does not call get_mainland_gdf()/detect_island_nation()
    # itself (see alignment.py's module docstring) — it must handle
    # whatever country_gdf it's given, single- or multi-polygon, without
    # special-casing.
    mainland = _square(_ORIGIN_LON + 0.2, _ORIGIN_LAT - 0.2, 0.15)
    islet = _square(_ORIGIN_LON + 5.0, _ORIGIN_LAT - 5.0, 0.02)
    country_gdf = gpd.GeoDataFrame(geometry=[mainland, islet], crs="EPSG:4326")

    inputs = _inputs(country_gdf=country_gdf)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert result.grid_metadata.n_valid_pixels > 0


# ─── _read_clipped_with_cache() / cache-by-path-convention reuse ───


def _seed_key(cache_path, source, country_gdf):
    """Mark a pre-seeded clip cache as produced from `source` and `country_gdf` (the cache identity)."""
    cache_path.with_suffix(".key").write_text(
        layers_module._clip_cache_key(source, country_gdf), encoding="utf-8"
    )


@pytest.mark.unit
def test_read_clipped_with_cache_computes_and_writes_when_absent(tmp_path):
    country_gdf = _country_gdf()
    src_path = tmp_path / "src.geojson"
    gpd.GeoDataFrame(
        geometry=[LineString([(_ORIGIN_LON, _ORIGIN_LAT - 0.4), (_ORIGIN_LON + 0.4, _ORIGIN_LAT)])],
        crs="EPSG:4326",
    ).to_file(src_path, driver="GeoJSON")
    cache_path = tmp_path / "cache" / "roads_clipped.gpkg"
    assert not cache_path.exists()

    result = _read_clipped_with_cache(src_path, country_gdf, cache_path)

    assert cache_path.exists()
    assert len(result) >= 0  # ran without error; content covered by geo_utils tests


@pytest.mark.unit
def test_read_clipped_with_cache_write_failure_is_logged_not_raised(tmp_path):
    # Caching is a performance optimization, not a correctness
    # requirement — a failure writing the cache file (disk full,
    # permissions, ...) must not abort alignment; the freshly-clipped
    # GeoDataFrame is still returned.
    country_gdf = _country_gdf()
    src_path = tmp_path / "src.geojson"
    gpd.GeoDataFrame(
        geometry=[LineString([(_ORIGIN_LON, _ORIGIN_LAT - 0.4), (_ORIGIN_LON + 0.4, _ORIGIN_LAT)])],
        crs="EPSG:4326",
    ).to_file(src_path, driver="GeoJSON")
    cache_path = tmp_path / "cache" / "roads_clipped.gpkg"

    def boom(*a, **k):
        raise OSError("simulated disk failure")

    with patch.object(gpd.GeoDataFrame, "to_file", side_effect=boom):
        result = _read_clipped_with_cache(src_path, country_gdf, cache_path)

    assert not cache_path.exists()
    assert result is not None


@pytest.mark.unit
def test_read_clipped_with_cache_reads_from_cache_without_calling_read_clipped_to_country(tmp_path):
    country_gdf = _country_gdf()
    cache_path = tmp_path / "cache" / "roads_clipped.gpkg"
    cache_path.parent.mkdir(parents=True)
    pre_seeded = gpd.GeoDataFrame(geometry=[LineString([(0, 0), (1, 1)])], crs="EPSG:4326")
    pre_seeded.to_file(cache_path, driver="GPKG")
    source = tmp_path / "src_never_read.geojson"
    gpd.GeoDataFrame(geometry=[LineString([(0, 0), (1, 1)])], crs="EPSG:4326").to_file(
        source, driver="GeoJSON"
    )
    _seed_key(cache_path, source, country_gdf)

    def fail_if_called(*a, **k):
        raise AssertionError("read_clipped_to_country() must not be called when cache exists")

    with patch.object(layers_module, "read_clipped_to_country", side_effect=fail_if_called):
        result = _read_clipped_with_cache(source, country_gdf, cache_path)

    assert len(result) == 1


@pytest.mark.unit
def test_read_clipped_with_cache_rebuilds_a_cache_made_from_another_source(tmp_path):
    # An empty clip cached from the wrong source file (IND roads from GRIP4 region 5, 2026-10-06) must not be
    # reused once the source changes, nor when there is no key at all.
    country_gdf = _country_gdf()
    cache_path = tmp_path / "cache" / "roads_clipped.gpkg"
    cache_path.parent.mkdir(parents=True)
    gpd.GeoDataFrame(geometry=[], crs="EPSG:4326").to_file(cache_path, driver="GPKG")
    source = tmp_path / "new_source.geojson"
    gpd.GeoDataFrame(
        geometry=[LineString([(_ORIGIN_LON, _ORIGIN_LAT - 0.4), (_ORIGIN_LON + 0.4, _ORIGIN_LAT)])],
        crs="EPSG:4326",
    ).to_file(source, driver="GeoJSON")

    keyless = _read_clipped_with_cache(source, country_gdf, cache_path)
    assert len(keyless) == 1  # rebuilt from the source, key written

    cache_path.with_suffix(".key").write_text("another-source|1|2|3", encoding="utf-8")
    gpd.GeoDataFrame(geometry=[], crs="EPSG:4326").to_file(cache_path, driver="GPKG")
    assert len(_read_clipped_with_cache(source, country_gdf, cache_path)) == 1


@pytest.mark.unit
def test_run_grid_alignment_phase_reuses_preexisting_clip_cache_without_data_quality_audit(
    tmp_path,
):
    # The core Passo 1 guarantee: if the SAME cache_path convention
    # already has a file (e.g. because data_quality_audit ran earlier in
    # a separate process), grid_alignment picks it up without ever
    # touching the raw roads_source — proving reuse is by disk-file
    # convention, not a dependency on data_quality_audit's PhaseResult.
    country_gdf = _country_gdf()
    context = _context(tmp_path)

    cache_path = paths.interim("PRT", "grid_alignment") / "roads_clipped.gpkg"
    cache_path.parent.mkdir(parents=True)
    pre_clipped = gpd.GeoDataFrame(
        geometry=[
            LineString(
                [(_ORIGIN_LON + 0.1, _ORIGIN_LAT - 0.3), (_ORIGIN_LON + 0.3, _ORIGIN_LAT - 0.1)]
            )
        ],
        crs="EPSG:4326",
    )
    pre_clipped.to_file(cache_path, driver="GPKG")
    roads_source = tmp_path / "roads_source_never_read.shp"
    gpd.GeoDataFrame(geometry=[LineString([(0, 0), (1, 1)])], crs="EPSG:4326").to_file(roads_source)
    _seed_key(cache_path, roads_source, country_gdf)

    # roads_source must still exist on disk (the same real acquisition
    # file both phases would read in production — Passo 1 argues
    # against depending on data_quality_audit's PhaseResult, not
    # against the raw source file being present), but must NEVER
    # actually be read: read_clipped_to_country() is mocked to fail
    # loudly if called, proving the cache is what actually got used.
    inputs = _inputs(roads_source=roads_source, country_gdf=country_gdf)

    def fail_if_called(*a, **k):
        raise AssertionError("read_clipped_to_country() was called — cache was NOT reused!")

    cache_bytes = cache_path.read_bytes()
    cache_mtime = cache_path.stat().st_mtime_ns
    with patch.object(layers_module, "read_clipped_to_country", side_effect=fail_if_called):
        result = run_grid_alignment_phase(context, inputs)

    assert result.roads is not None
    assert result.roads.exists()
    assert cache_path.read_bytes() == cache_bytes  # the cache was read, not rewritten
    assert cache_path.stat().st_mtime_ns == cache_mtime
    with rasterio.open(result.roads) as src:  # the distance raster comes from the cached line
        data = src.read(1)
    assert (data[data != -9999.0] == 0).any() or data[data != -9999.0].min() < 5.0


@pytest.mark.unit
def test_run_grid_alignment_phase_lakes_and_rivers_also_use_cache_convention(tmp_path):
    country_gdf = _country_gdf()
    context = _context(tmp_path)
    processed_dir = paths.interim("PRT", "grid_alignment")
    processed_dir.mkdir(parents=True)

    lake = gpd.GeoDataFrame(
        geometry=[_square(_ORIGIN_LON + 0.2, _ORIGIN_LAT - 0.2, 0.03)], crs="EPSG:4326"
    )
    lake.to_file(processed_dir / "lakes_clipped.gpkg", driver="GPKG")
    river = gpd.GeoDataFrame(
        geometry=[
            LineString(
                [(_ORIGIN_LON + 0.1, _ORIGIN_LAT - 0.3), (_ORIGIN_LON + 0.3, _ORIGIN_LAT - 0.1)]
            )
        ],
        crs="EPSG:4326",
    )
    river.to_file(processed_dir / "rivers_clipped.gpkg", driver="GPKG")

    lakes_source = tmp_path / "lakes_source_never_read.shp"
    rivers_source = tmp_path / "rivers_source_never_read.shp"
    gpd.GeoDataFrame(geometry=[Polygon([(0, 0), (1, 0), (1, 1)])], crs="EPSG:4326").to_file(
        lakes_source
    )
    gpd.GeoDataFrame(geometry=[LineString([(0, 0), (1, 1)])], crs="EPSG:4326").to_file(
        rivers_source
    )
    _seed_key(processed_dir / "lakes_clipped.gpkg", lakes_source, country_gdf)
    _seed_key(processed_dir / "rivers_clipped.gpkg", rivers_source, country_gdf)
    inputs = _inputs(lakes_path=lakes_source, rivers_path=rivers_source, country_gdf=country_gdf)

    def fail_if_called(*a, **k):
        raise AssertionError("read_clipped_to_country() was called — cache was NOT reused!")

    with patch.object(layers_module, "read_clipped_to_country", side_effect=fail_if_called):
        result = run_grid_alignment_phase(context, inputs)

    assert result.lakes is not None and result.lakes.exists()
    assert result.rivers is not None and result.rivers.exists()


# ─── land_cover cache filename mismatch (fixed 2026-09-09) ───


@pytest.mark.unit
def test_run_grid_alignment_phase_land_cover_hits_alignment_cache_on_second_run(tmp_path):
    # Was test_run_grid_alignment_phase_land_cover_never_hits_alignment_cache,
    # documenting the finding reported in Passo 3 (see alignment.py's
    # module docstring): _execute_or_load("land_cover", ...) checked for
    # "{code}_land_cover_aligned.tif" but mosaic_land_cover() wrote
    # "{code}_lc_aligned.tif" — the two never matched, so land_cover
    # recomputed on every call. Fixed 2026-09-09 (Passo 6, authorized
    # after live PRT+BRA validation measured the real cost: 529.7s
    # recomputed every grid_alignment run for BRA). Flipped from
    # call_count == 2 to == 1 — this now locks in the FIXED behavior;
    # without the fix in alignment.py, this assertion fails (confirmed
    # by running it against the pre-fix source: call_count == 2).
    country_gdf = _country_gdf()
    context = _context(tmp_path)

    tile = tmp_path / "tile.tif"
    transform = from_origin(_ORIGIN_LON, _ORIGIN_LAT, _RES, _RES)
    with rasterio.open(
        tile,
        "w",
        driver="GTiff",
        height=60,
        width=60,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
        nodata=0,
    ) as dst:
        dst.write(np.full((60, 60), 10, dtype="uint8"), 1)

    inputs = _inputs(land_cover_tiles=[tile], country_gdf=country_gdf)

    call_count = {"n": 0}
    real_mosaic = layers_module.mosaic_land_cover

    def counting_mosaic(*args, **kwargs):
        call_count["n"] += 1
        return real_mosaic(*args, **kwargs)

    with patch.object(layers_module, "mosaic_land_cover", side_effect=counting_mosaic):
        run_grid_alignment_phase(context, inputs)
        run_grid_alignment_phase(context, inputs)

    # Cache now works: the second call hits _execute_or_load's cache
    # check and skips recomputation entirely, so mosaic_land_cover() is
    # only ever called once.
    assert call_count["n"] == 1


# ─── resolution mode: fixed default vs. "adaptive" opt-in (2026-09-09, grid_alignment Passo 4 item 3) ───


@pytest.mark.unit
def test_run_grid_alignment_phase_defaults_to_fixed_0_01_resolution(tmp_path):
    # GridAlignmentInputs.resolution_deg defaults to 0.01 (not
    # "adaptive") — matches the value that generated the frozen PRT/BRA
    # baseline. No target_pixels/min_deg/adaptive_pixel_ceiling_deg
    # formula involved when this default is used.
    country_gdf = _country_gdf()
    inputs = _inputs(country_gdf=country_gdf)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert result.grid_metadata.resolution_deg == pytest.approx(0.01)


@pytest.mark.unit
def test_run_grid_alignment_phase_honors_explicit_fixed_resolution(tmp_path):
    country_gdf = _country_gdf()
    inputs = _inputs(country_gdf=country_gdf, resolution_deg=0.02)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert result.grid_metadata.resolution_deg == pytest.approx(0.02)


# ─── distance_cap_km: flag threshold shared by roads/grid/rivers (OQ-040, M-F2a-03) ───


@pytest.mark.unit
def test_run_grid_alignment_phase_passes_inputs_distance_cap_km_to_roads_and_rivers(tmp_path):
    # roads/grid/rivers read one threshold, inputs.distance_cap_km (it only sets the
    # `distance_capped` flag, never truncates) — confirmed here with a non-default value,
    # captured via mocks rather than assumed.
    country_gdf = _country_gdf()
    roads_source = tmp_path / "roads_source.shp"
    gpd.GeoDataFrame(
        geometry=[
            LineString(
                [(_ORIGIN_LON + 0.1, _ORIGIN_LAT - 0.3), (_ORIGIN_LON + 0.3, _ORIGIN_LAT - 0.1)]
            )
        ],
        crs="EPSG:4326",
    ).to_file(roads_source)
    rivers_source = tmp_path / "rivers_source.shp"
    gpd.GeoDataFrame(
        geometry=[
            LineString(
                [(_ORIGIN_LON + 0.1, _ORIGIN_LAT - 0.3), (_ORIGIN_LON + 0.3, _ORIGIN_LAT - 0.1)]
            )
        ],
        crs="EPSG:4326",
    ).to_file(rivers_source)
    inputs = _inputs(
        roads_source=roads_source,
        rivers_path=rivers_source,
        country_gdf=country_gdf,
        distance_cap_km=77.0,
    )

    real_rasterize = layers_module.rasterize_linear_distance
    real_align_rivers = layers_module.align_rivers
    captured: dict[str, float] = {}

    def spy_rasterize(gdf, out_path, country_gdf_arg, grid, label, distance_cap_km, **checkpoint):
        if label == "roads":
            captured["roads"] = distance_cap_km
        return real_rasterize(gdf, out_path, country_gdf_arg, grid, label, distance_cap_km, **checkpoint)

    def spy_align_rivers(gdf, out_path, grid, distance_cap_km, **checkpoint):
        captured["rivers"] = distance_cap_km
        return real_align_rivers(gdf, out_path, grid, distance_cap_km, **checkpoint)

    with (
        patch.object(layers_module, "rasterize_linear_distance", side_effect=spy_rasterize),
        patch.object(layers_module, "align_rivers", side_effect=spy_align_rivers),
    ):
        result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert result.roads_distance_capped is not None and result.rivers_distance_capped is not None
    assert result.grid_distance_capped is None  # no grid source in this run
    assert captured["roads"] == 77.0
    assert captured["rivers"] == 77.0


@pytest.mark.unit
def test_run_grid_alignment_phase_aligns_each_wind_height_on_its_own_without_combining(tmp_path):
    """M-F2a-04 (G-2): one aligned raster per product and height; no cross-height combination."""
    country_gdf = _country_gdf()
    sources = {}
    for key, value in (("wind_speed_100m", 5.0), ("wind_speed_200m", 7.0), ("weibull_k_150m", 2.0)):
        path = tmp_path / f"{key}.tif"
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            height=60,
            width=60,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=from_origin(_ORIGIN_LON, _ORIGIN_LAT, 0.01, 0.01),
            nodata=-9999.0,
        ) as dst:
            dst.write(np.full((60, 60), value, dtype="float32"), 1)
        sources[key] = path
    inputs = _inputs(country_gdf=country_gdf, wind_layers=sources)

    result = run_grid_alignment_phase(_context(tmp_path), inputs)

    assert set(result.wind_layers) == set(sources)  # exactly the heights/products given
    means = {}
    for key, path in result.wind_layers.items():
        with rasterio.open(path) as src:
            data = src.read(1)
        valid = data[data != src.nodata]
        means[key] = float(valid.mean())
    assert means["wind_speed_100m"] == pytest.approx(
        5.0, abs=1e-3
    )  # not blended with the 200 m layer
    assert means["wind_speed_200m"] == pytest.approx(7.0, abs=1e-3)
    assert means["weibull_k_150m"] == pytest.approx(2.0, abs=1e-3)


@pytest.mark.unit
def test_the_clip_key_is_by_content_so_moving_or_touching_the_source_keeps_the_cache(tmp_path):
    """OQ-026: the key holds the SHA-256 of the source, not its path, size or mtime."""
    import os
    import shutil

    from geofrea.core.geo_utils import clip_cache_key

    country_gdf = _country_gdf()
    a = tmp_path / "a" / "src.geojson"
    a.parent.mkdir()
    gpd.GeoDataFrame(
        geometry=[LineString([(_ORIGIN_LON, _ORIGIN_LAT - 0.4), (_ORIGIN_LON + 0.4, _ORIGIN_LAT)])],
        crs="EPSG:4326",
    ).to_file(a, driver="GeoJSON")
    key = clip_cache_key(a, country_gdf)
    b = tmp_path / "elsewhere" / "src.geojson"
    b.parent.mkdir()
    shutil.copyfile(a, b)
    os.utime(b, (1_000_000_000, 1_000_000_000))  # another mtime
    assert clip_cache_key(b, country_gdf) == key
    b.write_bytes(b.read_bytes() + b" ")  # another content
    assert clip_cache_key(b, country_gdf) != key
    other = gpd.GeoDataFrame(
        geometry=[_square(_ORIGIN_LON, _ORIGIN_LAT - 0.1, 0.05)], crs="EPSG:4326"
    )
    assert clip_cache_key(a, other) != key  # another polygon


@pytest.mark.unit
def test_the_clip_key_of_a_shapefile_includes_its_sidecars(tmp_path):
    from geofrea.core.geo_utils import clip_cache_key

    country_gdf = _country_gdf()
    shp = tmp_path / "roads.shp"
    gpd.GeoDataFrame(
        {"gp_rtp": [1]},
        geometry=[LineString([(_ORIGIN_LON, _ORIGIN_LAT - 0.4), (_ORIGIN_LON + 0.4, _ORIGIN_LAT)])],
        crs="EPSG:4326",
    ).to_file(shp)
    key = clip_cache_key(shp, country_gdf)
    dbf = shp.with_suffix(".dbf")
    dbf.write_bytes(dbf.read_bytes() + b"\0")
    assert clip_cache_key(shp, country_gdf) != key


@pytest.mark.unit
def test_a_clip_cache_survives_the_move_of_its_source_without_being_recomputed(tmp_path):
    import shutil

    country_gdf = _country_gdf()
    old = tmp_path / "shared" / "src.geojson"
    old.parent.mkdir()
    gpd.GeoDataFrame(
        geometry=[LineString([(_ORIGIN_LON, _ORIGIN_LAT - 0.4), (_ORIGIN_LON + 0.4, _ORIGIN_LAT)])],
        crs="EPSG:4326",
    ).to_file(old, driver="GeoJSON")
    cache_path = tmp_path / "cache" / "roads_clipped.gpkg"
    first = _read_clipped_with_cache(old, country_gdf, cache_path)
    new = tmp_path / "data" / "raw" / "src.geojson"
    new.parent.mkdir(parents=True)
    shutil.move(str(old), str(new))

    def fail_if_called(*a, **k):
        raise AssertionError("the clip was recomputed after the source moved")

    with patch.object(layers_module, "read_clipped_to_country", side_effect=fail_if_called):
        again = _read_clipped_with_cache(new, country_gdf, cache_path)
    assert len(again) == len(first)


@pytest.mark.unit
def test_the_glo30_pass_gets_its_checkpoint_and_the_phase_clears_it_once_the_rasters_are_recorded(tmp_path):
    """COMMAND 98: the key of the layer is the key of the checkpoint; the groups of rows stay until the keys of the rasters are written."""
    from pathlib import Path

    from geofrea.core.cache_key import cache_is_current

    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, 55.0), country_gdf=_country_gdf())
    seen: dict = {}
    real = layers_module.glo30_aligned_outputs

    def spy(*args, **kwargs):
        seen.update(kwargs)
        out = real(*args, **kwargs)
        seen["there_when_the_pass_ends"] = Path(kwargs["checkpoint_dir"]).is_dir()
        return out

    with patch.object(layers_module, "glo30_aligned_outputs", side_effect=spy):
        result = run_grid_alignment_phase(_context(tmp_path), inputs)

    checkpoint = Path(seen["checkpoint_dir"])
    assert checkpoint.name == "glo30_ckpt" and len(seen["checkpoint_key"]) == 64
    assert seen["there_when_the_pass_ends"] is True
    assert not checkpoint.exists()  # cleared by the phase after the keys were written
    assert cache_is_current(result.elevation, seen["checkpoint_key"])


# ─── COMMAND 101 (D-F2a-028): the slope from FABDEM through the phase, the elevation untouched ───


def _fabdem_surface() -> np.ndarray:
    rng = np.random.default_rng(101)
    return np.cumsum(rng.normal(0, 2.0, (_SP, _SP)), axis=1) + np.cumsum(rng.normal(0, 2.0, (_SP, _SP)), axis=0) + 500.0


def _acquire_fake_fabdem(z: np.ndarray) -> Path:
    """One FABDEM tile (38 N, 9 W) pinned in the manifest under the data root of the test, as `scripts/data/acquire_fabdem.py` leaves it."""
    import json

    from geofrea.data_acquisition.fetchers import fabdem

    dest = fabdem.fabdem_dir()
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / "N38W009_FABDEM_V1-2.tif"
    with rasterio.open(
        path, "w", driver="GTiff", height=_SP, width=_SP, count=1, dtype="float32", crs="EPSG:4326", nodata=-9999.0,
        transform=from_origin(-9.0 - 0.5 / _SP, 39.0 + 0.5 / _SP, 1 / _SP, 1 / _SP),
    ) as dst:  # fmt: skip
        dst.write(z.astype("float32"), 1)
    (dest / "fabdem_manifest.json").write_text(json.dumps({"tiles": {"N38W009": {"bytes": path.stat().st_size}}, "absent_tiles": {}}), encoding="utf-8")
    return path


@pytest.mark.unit
def test_with_a_fabdem_tile_the_phase_takes_the_slope_and_the_bins_from_it_and_leaves_the_elevation_on_glo30(tmp_path):
    from geofrea.core.content_hash import content_hash

    z = _fabdem_surface()
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, z), country_gdf=_country_gdf())
    context = _context(tmp_path)
    reference = run_grid_alignment_phase(context, inputs)  # no FABDEM tile acquired: GLO-30 for everything, as before
    assert reference.slope_source is None and "fabdem" not in Path(reference.slope_counts).name
    elevation_before = content_hash(Path(reference.elevation))

    _acquire_fake_fabdem(z * 0.5)
    result = run_grid_alignment_phase(context, inputs)
    assert "slope_counts_fabdem" in Path(result.slope_counts).name and "slope_fabdem" in Path(result.slope).name
    assert result.slope is not None and result.slope_counts is not None
    assert content_hash(Path(result.elevation)) == elevation_before  # the elevation layer was not touched
    assert result.slope_source["squares_fabdem"] == 1 and result.slope_source["squares_glo30_fallback"] == [] and result.slope_source["fallback_area_km2"] == 0.0
    assert content_hash(Path(result.slope_counts)) != content_hash(Path(reference.slope_counts))  # the flatter surface gives other bins
    with rasterio.open(result.slope) as a, rasterio.open(reference.slope) as b:
        sa, sb = a.read(1), b.read(1)
        ok = (sa != a.nodata) & (sb != b.nodata)
        assert sa[ok].mean() < sb[ok].mean()


@pytest.mark.unit
def test_a_second_run_with_fabdem_finds_the_slope_layers_and_the_elevation_cached(tmp_path):
    import json

    from geofrea.core import paths as core_paths

    z = _fabdem_surface()
    inputs = _inputs(slope_dem_tiles=_write_dem_tile(tmp_path, z), country_gdf=_country_gdf())
    context = _context(tmp_path)
    _acquire_fake_fabdem(z * 0.5)
    run_grid_alignment_phase(context, inputs)
    run_grid_alignment_phase(context, inputs)
    ledger = json.loads((core_paths.interim("PRT", "grid_alignment") / "layers.json").read_text(encoding="utf-8"))
    status = {row["layer"]: row["status"] for row in ledger}
    assert status["elevation"] == "cached" and status["slope_fabdem"] == "cached" and status["slope_counts_fabdem"] == "cached"
