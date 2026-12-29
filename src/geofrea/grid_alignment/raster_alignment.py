"""Raster reprojection/combination logic for the grid_alignment phase.

Ported from geoworld_framework's src/processors/grid_aligner.py
(`_reproject_to_grid()` L196-261, `_mosaic_land_cover()` L458-543)
with no logic changes — see docs/DECISIONS.md 2026-09-08,
grid_alignment Passo 3.

Wind products are aligned per height by `reproject_to_grid()` (M-F2a-04); the legacy AHP combination across heights
(`compute_ahp_weights`, `combine_wind_layers`) was removed in G-2 (2026-10-06).
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window, from_bounds

from geofrea.core.checkpoint import CheckpointStore, make_key
from geofrea.core.constants import (
    NODATA_FLOAT,
    NODATA_UINT8,
)
from geofrea.core.geodesy import wgs84_km_per_degree
from geofrea.core.raster_io import (
    RasterStream,
    open_raster_stream,
    safe_raster_open,
    safe_raster_write,
)
from geofrea.core.run_logging import PeriodicProgress
from geofrea.grid_alignment.reference_grid import GridContext

logger = logging.getLogger(__name__)


# Peak size of one source window read by reproject_to_grid(), in bytes of the source dtype. Bounds memory:
# BRA's population raster is (46814, 54172) float32 = 9.45 GiB, which a whole-raster read cannot allocate on
# a 6 GB machine (docs/phases/F2a_grid_alignment.md known issue, 2026-09-22).
_REPROJECT_WINDOW_BYTES = 64_000_000

# Working memory GDAL may use for one warp chunk, MB (rasterio `warp_mem_limit`). Its default left `Resampling.sum` on the BRA population
# raster at 1.7 GB for a 49 MB window (2.8 GB for a 400 MB one) and stopped the cold F2a of BRA on a 6 GB machine; with 16 MB the same strip
# peaks at about 0.5 GB and the output is byte for byte the same (COMMAND 87, tag v1.1: docs/_audit/population_memory_87.md).
_WARP_MEM_LIMIT_MB = 16


class MissingSourceCrsError(ValueError):
    """A source raster has no CRS and the caller supplied none (A-09: never guess a projection)."""


def _source_window(
    src, grid: GridContext, row_start: int, row_end: int, pad_px: int, src_crs
) -> Window | None:
    """Window of `src` covering destination rows [row_start, row_end) plus `pad_px` pixels, or None if disjoint."""
    left, top = grid.transform * (0, row_start)
    right, bottom = grid.transform * (grid.width, row_end)
    bounds = transform_bounds(grid.crs, src_crs, left, bottom, right, top, densify_pts=21)
    win = from_bounds(*bounds, transform=src.transform)
    col_off = max(int(np.floor(win.col_off)) - pad_px, 0)
    row_off = max(int(np.floor(win.row_off)) - pad_px, 0)
    col_end = min(int(np.ceil(win.col_off + win.width)) + pad_px, src.width)
    row_end_src = min(int(np.ceil(win.row_off + win.height)) + pad_px, src.height)
    if col_end <= col_off or row_end_src <= row_off:
        return None
    return Window(col_off, row_off, col_end - col_off, row_end_src - row_off)


def reproject_to_grid(
    src_path,
    out_path,
    grid: GridContext,
    resampling: Resampling = Resampling.bilinear,
    nodata_out: float = NODATA_FLOAT,
    dtype_out: str = "float32",
    max_window_bytes: int = _REPROJECT_WINDOW_BYTES,
    src_crs=None,
    warp_mem_limit_mb: int = _WARP_MEM_LIMIT_MB,
):
    """Reproject a source raster into the GridContext reference frame.

    The source is read through windows, never whole: the destination is processed in horizontal
    strips, each strip reading only the source window it covers (plus a pad wide enough for the
    resampling kernel, so strip seams give the same values as a single pass), sized so one window
    stays under `max_window_bytes`. A source whose window for the whole grid already fits is read
    in one piece.

    Args:
        src_path: Path to the source raster.
        out_path: Path for the reprojected output raster.
        grid: Target GridContext.
        resampling: Rasterio resampling algorithm.
        nodata_out: NoData value for the output raster.
        dtype_out: Output data type ("float32" or "uint8").
        max_window_bytes: Upper bound on one source window read, in bytes.
        src_crs: CRS to use when the source file declares none (the caller must have verified it; see
            layers.py::gwa_crs_for). A source with no CRS and no `src_crs` raises MissingSourceCrsError.
        warp_mem_limit_mb: Working memory GDAL may use for one warp chunk, MB (`geospatial.warp_mem_limit_mb`).

    Returns:
        Path to the reprojected output raster.

    Implements: M-F2a-05 (with `Resampling.sum` for the layers that hold counts).
    """
    if dtype_out == "uint8":
        data_out = np.zeros((grid.height, grid.width), dtype=np.uint8)
        nd_out = int(nodata_out) if nodata_out else 0
    else:
        data_out = np.full((grid.height, grid.width), nodata_out, dtype=np.float32)
        nd_out = nodata_out

    with safe_raster_open(src_path) as src:
        crs_in = src.crs or src_crs
        if crs_in is None:
            raise MissingSourceCrsError(
                f"{src_path}: the raster declares no CRS and none was supplied"
            )
        src_nodata = src.nodata
        itemsize = np.dtype(src.dtypes[0]).itemsize
        # Pad: the resampling footprint (destination pixel size in source pixels) plus a margin.
        src_res = max(abs(src.transform.a), 1e-12)
        pad_px = int(np.ceil(abs(grid.transform.a) / src_res)) + 4

        # Data-integrity guard (docs/DECISIONS.md 2026-09-11, "elevation
        # NaN leak"): some source rasters declare a finite nodata
        # sentinel (e.g. -9999) but actually encode nodata as literal
        # IEEE NaN cells instead -- a mismatch between the file's own
        # metadata and its own data, not something GeoFREA writes (e.g.
        # BRA's raw elevation raster: 0 cells equal -9999, but ~26% are
        # literal NaN). GDAL's warp only recognises `src_nodata`, so
        # those NaN cells are treated as real elevation and
        # bilinear-blended into neighbouring destination pixels,
        # leaking actual NaN -- not `nodata_out` -- into the aligned
        # output. Fixed at the source (this function, shared by every
        # float raster grid_alignment reprojects) instead of papering
        # over the symptom in each downstream consumer. Inert whenever
        # the source has no such mismatch, and left alone when the
        # source's OWN declared nodata is itself NaN (some DEM products
        # legitimately encode nodata that way, and GDAL already handles
        # that case correctly). Applied per window now (not on a whole-raster read).
        sanitize_nan = dtype_out != "uint8" and src_nodata is not None and not np.isnan(src_nodata)

        full = _source_window(src, grid, 0, grid.height, pad_px, crs_in)
        if full is not None:
            n_strips = max(1, int(np.ceil(full.width * full.height * itemsize / max_window_bytes)))
            strip_rows = int(np.ceil(grid.height / n_strips))
            nan_total = 0
            for row_start in range(0, grid.height, strip_rows):
                row_end = min(row_start + strip_rows, grid.height)
                win = _source_window(src, grid, row_start, row_end, pad_px, crs_in)
                if win is None:
                    continue
                block = src.read(1, window=win)
                if sanitize_nan:
                    nan_mask = np.isnan(block)
                    if nan_mask.any():
                        nan_total += int(nan_mask.sum())
                        # in place: np.where(...).astype(...) made two more copies of the window (one in float64) and
                        # took the population window of BRA to 2.8 GB of RSS (COMMAND 87)
                        block[nan_mask] = src_nodata
                    del nan_mask
                reproject(
                    source=block,
                    destination=data_out[row_start:row_end],
                    src_transform=src.window_transform(win),
                    src_crs=crs_in,
                    dst_transform=grid.transform * rasterio.Affine.translation(0, row_start),
                    dst_crs=grid.crs,
                    resampling=resampling,
                    src_nodata=src_nodata,
                    dst_nodata=nd_out,
                    warp_mem_limit=warp_mem_limit_mb,
                )
            if nan_total:
                logger.info(
                    "    %s: %d source pixels are literal NaN despite a finite "
                    "declared nodata (%s) -- sanitized to nodata before reproject "
                    "(expected for the DEM, decision D-F2a-020).",
                    Path(src_path).name,
                    nan_total,
                    src_nodata,
                )

    data_out[~grid.country_mask] = nd_out

    _write_grid_raster(data_out, out_path, grid, dtype_out, nd_out)

    return out_path


def _overlap_weights(dst_edges: np.ndarray, src_lo: int, src_hi: int):
    """Sparse (n_dst x (src_hi - src_lo)) matrix: the fraction of each source pixel that lies inside each destination pixel.

    Both axes are in source-pixel units (pixel i spans [i, i + 1]); `dst_edges` holds the n_dst + 1 edges of the destination pixels, increasing.
    """
    from scipy import sparse

    n = len(dst_edges) - 1
    first = np.clip(np.floor(dst_edges[:-1]).astype(np.int64), src_lo, src_hi)
    last = np.clip(np.ceil(dst_edges[1:]).astype(np.int64), src_lo, src_hi)
    counts = np.maximum(last - first, 0)
    rows = np.repeat(np.arange(n), counts)
    offsets = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
    cols = np.repeat(first, counts) + offsets
    lo = np.maximum(np.repeat(dst_edges[:-1], counts), cols)
    hi = np.minimum(np.repeat(dst_edges[1:], counts), cols + 1)
    return sparse.csr_matrix((np.clip(hi - lo, 0.0, None), (rows, cols - src_lo)), shape=(n, src_hi - src_lo))


def sum_to_grid(
    src_path,
    out_path,
    grid: GridContext,
    nodata_out: float = NODATA_FLOAT,
    max_window_bytes: int = _REPROJECT_WINDOW_BYTES,
    src_crs=None,
):
    """Sum a count raster onto the grid: each target pixel is the sum of the source pixels under it, each weighted by the fraction of its area inside.

    This is the exact form of `reproject_to_grid(..., Resampling.sum)` for a source in the CRS of the grid with north-up axes (M-F2a-05). GDAL's
    warp resolves a source edge that falls within a few thousandths of a pixel of the middle of a source pixel (BRA population: 0.4996 of a pixel,
    docs/evidence/infrastructure/memory_budget_88.md) according to the origin of its chunk, so the value of that pixel changed with the size of the window; the
    weights here come from the pixel edges alone, every pixel is computed from the same operands in float64 whatever the strips, and the total is kept.

    Source pixels equal to the declared nodata, or not finite, add nothing; a target pixel with no valid source pixel under it is `nodata_out`
    (as the warp left it). A source in another CRS, or rotated, goes through `reproject_to_grid` with `Resampling.sum`.

    Returns:
        Path to the output raster (float32).
    """
    with safe_raster_open(src_path) as src:
        crs_in = src.crs or src_crs
        if crs_in is None:
            raise MissingSourceCrsError(f"{src_path}: the raster declares no CRS and none was supplied")
        t, g = src.transform, grid.transform
        regular = crs_in == grid.crs and t.b == 0 and t.d == 0 and t.a > 0 and t.e < 0 and g.b == 0 and g.d == 0 and g.a > 0 and g.e < 0
        if not regular:
            return reproject_to_grid(src_path, out_path, grid, Resampling.sum, nodata_out, "float32", max_window_bytes, src_crs, _WARP_MEM_LIMIT_MB)
        data_out = np.full((grid.height, grid.width), nodata_out, dtype=np.float32)
        nodata = src.nodata
        # destination edges in source-pixel units (x grows with the column, y with the row, as in the file)
        x_edges = (g.c + np.arange(grid.width + 1) * g.a - t.c) / t.a
        y_edges = (g.f + np.arange(grid.height + 1) * g.e - t.f) / t.e
        col_lo, col_hi = int(np.clip(np.floor(x_edges[0]), 0, src.width)), int(np.clip(np.ceil(x_edges[-1]), 0, src.width))
        if col_hi > col_lo:
            wx = _overlap_weights(x_edges, col_lo, col_hi)
            # float64 copies of the window (values and validity) outweigh the float32 read: 2 x 8 bytes against 4
            window_rows = max(1, int(max_window_bytes // (4 * (col_hi - col_lo))))
            nan_total = 0
            row_start = 0
            while row_start < grid.height:
                row_end = row_start + 1
                # grow the strip while the source rows it covers stay within the window
                while row_end < grid.height and np.ceil(y_edges[row_end + 1]) - np.floor(y_edges[row_start]) <= window_rows:
                    row_end += 1
                lo = int(np.clip(np.floor(y_edges[row_start]), 0, src.height))
                hi = int(np.clip(np.ceil(y_edges[row_end]), 0, src.height))
                if hi > lo:
                    block = src.read(1, window=Window(col_lo, lo, col_hi - col_lo, hi - lo))
                    valid = np.isfinite(block)
                    if nodata is not None and not np.isnan(nodata):
                        valid &= block != nodata
                    nan_total += int(np.isnan(block).sum()) if nodata is not None and not np.isnan(nodata) else 0
                    values = np.where(valid, block, 0.0).astype(np.float64)
                    del block
                    wy = _overlap_weights(y_edges[row_start : row_end + 1], lo, hi)
                    total = (wx @ (wy @ values).T).T
                    del values
                    weight = (wx @ (wy @ valid.astype(np.float64)).T).T
                    got = weight > 1e-12
                    data_out[row_start:row_end][got] = total[got].astype(np.float32)
                row_start = row_end
            if nan_total:
                logger.info("    %s: %d source pixels are literal NaN despite a finite declared nodata (%s): they add nothing.", Path(src_path).name, nan_total, nodata)

    data_out[~grid.country_mask] = nodata_out
    _write_grid_raster(data_out, out_path, grid, "float32", nodata_out)
    return out_path


def _write_grid_raster(data_out: np.ndarray, out_path, grid: GridContext, dtype_out: str, nd_out) -> None:
    profile = {
        "driver": "GTiff",
        "dtype": dtype_out,
        "width": grid.width,
        "height": grid.height,
        "count": 1,
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": nd_out,
        "compress": "lzw",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    with safe_raster_write(out_path, **profile) as dst:
        dst.write(data_out, 1)


_SLOPE_BLOCK_HEIGHT = 512


def derive_slope_from_dem(dem_path, out_path):
    """Compute a slope-in-degrees raster from a DEM, at the DEM's own resolution.

    Ported from legacy geoworld_framework's
    src/processors/raster_processor.py::RasterProcessor.calculate_slope
    (L27-95), called by legacy main.py L598-609 on the RAW downloaded DEM
    BEFORE any reprojection. grid_alignment then reprojects this native
    output onto the reference grid with bilinear resampling, exactly like
    elevation — see run_grid_alignment_phase(). Computing slope on the
    native DEM and then resampling (rather than resampling the DEM first
    and computing slope on the target grid) is the legacy's deliberate
    order; kept as STRUCTURAL_PRESERVE (docs/DECISIONS.md 2026-09-11).

    Method (STRUCTURAL_PRESERVE except the pixel spacing, see G-1 below):
      - central-difference gradient via numpy.gradient, NOT the Horn
        8-neighbour method gdaldem uses;
      - GEODESIC pixel spacing per row (M-F2a-02, G-1, 2026-10-06): the
        metres per degree of latitude and longitude at the row's latitude
        come from core.geodesy.wgs84_km_per_degree() (WGS84 ellipsoid), so
        dy = res_y * lat_m(lat) and dx = res_x * lon_m(lat). The legacy
        used one flat constant (111.32 km/deg) for dy and 111.32*cos(lat)
        for dx, a spherical approximation that the rest of F2a no longer
        uses;
      - slope_deg = degrees(arctan(hypot(dz/dx, dz/dy))) — degrees, not
        percent or radians;
      - processed in 512-row blocks with +/-1 row of padding so the
        gradient is correct across block seams; padding discarded before
        writing.

    Data-integrity correction (DELIBERATE DIVERGENCE from legacy — same
    class of fix applied this session to solar_pvout_weight and
    biomass_resource's land_cover==255; see docs/DECISIONS.md 2026-09-11):
    the legacy fed the raw nodata sentinel (-9999) into numpy.gradient as
    if it were a real elevation, so every VALID pixel adjacent to a
    nodata pixel got a garbage-contaminated slope. Here the DEM's nodata
    cells are set to NaN BEFORE the gradient, so NaN propagates one cell
    and any slope pixel whose stencil touched nodata is written as nodata
    rather than a wrong number. The output is then masked in two places:
    (1) where the gradient came out non-finite (the adjacency
    contamination the legacy left in), and (2) at the original nodata
    cells themselves — numpy.gradient's central difference never reads
    the centre cell, so a nodata centre still gets a finite gradient from
    its neighbours and must be re-masked, exactly as the legacy's final
    `slope_deg[elev == nodata] = nodata` did.

    Args:
        dem_path: Path to the source DEM raster (native resolution).
        out_path: Path to write the slope raster to.

    Returns:
        Path to the written slope raster (float32, degrees, LZW, tiled),
        or None if the DEM has fewer than 2 rows/columns (numpy.gradient
        needs at least 2 samples per axis).
    """
    with safe_raster_open(dem_path) as src:
        if src.height < 2 or src.width < 2:
            logger.warning(
                "    slope: DEM %sx%s too small for a gradient, skipping.",
                src.height,
                src.width,
            )
            return None

        res_x, res_y = src.res
        nodata_val = float(src.nodata) if src.nodata is not None else NODATA_FLOAT

        profile = src.profile.copy()
        profile.update(
            dtype=rasterio.float32,
            count=1,
            nodata=nodata_val,
            compress="lzw",
            tiled=True,
            blockxsize=256,
            blockysize=256,
        )

        with safe_raster_write(out_path, **profile) as dst:
            for y in range(0, src.height, _SLOPE_BLOCK_HEIGHT):
                h = min(_SLOPE_BLOCK_HEIGHT, src.height - y)

                win_y_start = max(0, y - 1)
                win_y_end = min(src.height, y + h + 1)
                win_h = win_y_end - win_y_start

                elev_block = src.read(1, window=Window(0, win_y_start, src.width, win_h)).astype(
                    np.float32
                )

                # Data-integrity correction: exclude nodata from the
                # gradient entirely (NaN propagates one cell), instead of
                # the legacy's "let -9999 act as an elevation, mask the
                # centre afterwards".
                finite_in = np.isfinite(elev_block) & (elev_block != nodata_val)
                work = np.where(finite_in, elev_block, np.nan)

                rows_idx = np.arange(win_y_start, win_y_end)
                _xs, y_coords = src.xy(rows_idx, np.zeros(len(rows_idx)))
                lat_grid = np.asarray(y_coords, dtype=np.float64).reshape(-1, 1)
                lat_km, lon_km = wgs84_km_per_degree(lat_grid)
                dx_block = res_x * lon_km * 1000.0  # metres per pixel, E-W, at each row's latitude
                dy_block = res_y * lat_km * 1000.0  # metres per pixel, N-S, at each row's latitude

                dz_drow, dz_dcol = np.gradient(work, 1.0, 1.0)
                dz_dx = dz_dcol / dx_block
                dz_dy = dz_drow / dy_block

                slope_deg = np.degrees(np.arctan(np.sqrt(dz_dx**2 + dz_dy**2)))
                # (1) non-finite gradient = stencil touched nodata; (2)
                # the nodata cells themselves (gradient never reads the
                # centre, so they'd otherwise keep a neighbour-derived
                # value) — same final mask the legacy applied.
                slope_deg = np.where(
                    np.isfinite(slope_deg) & finite_in, slope_deg, nodata_val
                ).astype(np.float32)

                offset_top = 1 if y > 0 else 0
                final_block = slope_deg[offset_top : offset_top + h, :]
                dst.write(final_block, 1, window=Window(0, y, src.width, h))

    return out_path


_ESA_WORLDCOVER_TILE_ID_RE = re.compile(r"([NS])(\d{2})([EW])(\d{3})")
_ESA_WORLDCOVER_TILE_SIZE_DEG = 3.0


def _esa_worldcover_tile_bounds(filename: str) -> tuple[float, float, float, float] | None:
    """Nominal (left, bottom, right, top) bbox for an ESA WorldCover tile filename.

    Used ONLY as a fallback when a tile can't be opened at all
    (corrupted file), so its REAL bounds can't be read from its own
    metadata. ESA WorldCover bakes the tile's SW corner into every
    filename (e.g. "S36W060" in
    ESA_WorldCover_10m_2020_v100_S36W060_Map.tif) on the product's fixed
    3x3 degree tiling grid. Returns None if the filename doesn't match
    the expected pattern — footprint genuinely unknown then, not assumed
    safe.
    """
    m = _ESA_WORLDCOVER_TILE_ID_RE.search(filename)
    if m is None:
        return None
    ns, lat_str, ew, lon_str = m.groups()
    lat0 = float(lat_str) * (-1.0 if ns == "S" else 1.0)
    lon0 = float(lon_str) * (-1.0 if ew == "W" else 1.0)
    return (
        lon0,
        lat0,
        lon0 + _ESA_WORLDCOVER_TILE_SIZE_DEG,
        lat0 + _ESA_WORLDCOVER_TILE_SIZE_DEG,
    )


def _bbox_overlaps(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> bool:
    """True if two (left, bottom, right, top) bboxes intersect."""
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


SLOPE_BINS = 41  # 1 degree bins 0-1 ... 39-40 and a last one for 40 degrees and above
SLOPE_COUNT_NODATA = 65535
_GLO30_SAMPLES_PER_DEGREE = 3600
_GLO30_TILE_RE = re.compile(r"_([NS])(\d{2})_00_([EW])(\d{3})_00_DEM")
_SLOPE_STRIP_GRID_ROWS = 1
_OUTPUT_BLOCK_ROWS = 256  # rows of the grid held and written at once by `glo30_aligned_outputs`: a multiple of the strip and of the 256-pixel tile
_CHECKPOINT_UNIT_ROWS = 32  # rows of the grid whose result is stored when done (COMMAND 98): divides the output block, so a stop loses at most this many rows


def _glo30_tile_index(tiles: list) -> dict[tuple[int, int], Path]:
    """South-west corner (lat0, lon0) -> path, from the Copernicus GLO-30 file names."""
    index = {}
    for tile in tiles:
        m = _GLO30_TILE_RE.search(Path(tile).name)
        if m is None:
            raise ValueError(f"{Path(tile).name!r} is not a Copernicus GLO-30 tile name")
        lat0 = int(m.group(2)) * (1 if m.group(1) == "N" else -1)
        lon0 = int(m.group(4)) * (1 if m.group(3) == "E" else -1)
        index[(lat0, lon0)] = Path(tile)
    return index


class _TileHandles:
    """Open GLO-30 datasets kept for the strip loop, at most `limit` at a time, the least recently used closed first (COMMAND 77, item 8).

    Each strip of the grid reads a block of every tile it touches, and the tiles of one strip are the tiles of the next: opening the file
    again for each block was 55 opens for 19 tiles in PRT (docs/evidence/infrastructure/profile_76.md B.1). The read itself is unchanged, so the samples are too.
    A strip of a wide country touches more than 12 tiles (19 to 27 in IND), and a smaller limit reopens and reads them all again for every row, so the
    default is 64; the blocks themselves stay in the GDAL cache only if it is large enough (`layers.SLOPE_LAYER_CACHE_BYTES`).
    """

    def __init__(self, limit: int = 64) -> None:
        self._limit = limit
        self._open: OrderedDict[Path, Any] = OrderedDict()

    def get(self, path: Path):
        if path in self._open:
            self._open.move_to_end(path)
            return self._open[path]
        while len(self._open) >= self._limit:
            self._open.popitem(last=False)[1].close()
        self._open[path] = rasterio.open(path)
        return self._open[path]

    def close(self) -> None:
        while self._open:
            self._open.popitem(last=False)[1].close()


def _read_dem_block(
    index: dict[tuple[int, int], Path],
    g0: int,
    g1: int,
    c0: int,
    c1: int,
    sp: int,
    handles: _TileHandles | None = None,
) -> np.ndarray:
    """DEM samples for global rows g0..g1-1 and columns c0..c1-1 (NaN where no tile covers them).

    Global indices count samples from 90 N and 180 W: row G has its centre at latitude 90 - G/sp, column C at longitude
    C/sp - 180, which is how a GLO-30 tile lays out its samples (the first sample of a tile sits on its integer corner).
    """
    out = np.full((g1 - g0, c1 - c0), np.nan, dtype=np.float32)
    for lat0 in range(int(np.floor(90 - g1 / sp)), int(np.ceil(90 - g0 / sp)) + 1):
        for lon0 in range(int(np.floor(c0 / sp - 180)), int(np.ceil(c1 / sp - 180)) + 1):
            path = index.get((lat0, lon0))
            if path is None:
                continue
            tg0, tc0 = (
                (90 - (lat0 + 1)) * sp,
                (lon0 + 180) * sp,
            )  # global index of the tile's first sample
            r0, r1 = max(g0, tg0), min(g1, tg0 + sp)
            q0, q1 = max(c0, tc0), min(c1, tc0 + sp)
            if r0 >= r1 or q0 >= q1:
                continue
            with contextlib.nullcontext(handles.get(path)) if handles is not None else rasterio.open(path) as src:
                if (src.height, src.width) != (sp, sp):
                    raise ValueError(
                        f"{Path(path).name}: expected {sp} x {sp} samples, got {src.height} x {src.width}"
                    )
                block = src.read(1, window=Window(q0 - tc0, r0 - tg0, q1 - q0, r1 - r0)).astype(
                    np.float32
                )
                if src.nodata is not None:
                    block[block == src.nodata] = np.nan
            out[r0 - g0 : r1 - g0, q0 - c0 : q1 - c0] = block
    return out


def _glo30_strip_samples(
    index: dict[tuple[int, int], Path],
    grid: GridContext,
    r0: int,
    r1: int,
    sp: int,
    handles: _TileHandles | None = None,
):
    """The 30 m samples whose centre lies in grid rows r0..r1-1, or None if no tile covers the strip.

    Returns (elevation, slope in degrees, grid row of each sample row relative to r0, grid column of each sample column), the elevation and
    slope as 2-D arrays over the kept sample rows and columns (NaN where there is no sample). Slope is by central differences with WGS84
    geodesic spacing per row, as in `derive_slope_from_dem`; a sample is counted into the grid pixel that contains its centre, centres exactly
    on a pixel edge going to the pixel below and to the east. One rule for the elevation and the slope, so that they share the same lattice.
    """
    res = abs(grid.transform.a)
    g_left, g_top = grid.transform.c, grid.transform.f
    lat_hi, lat_lo = g_top - r0 * res, g_top - r1 * res
    g_lo = int(np.floor((90 - lat_hi) * sp)) - 1
    g_hi = int(np.ceil((90 - lat_lo) * sp)) + 1
    c_lo = int(np.floor((g_left + 180) * sp)) - 1
    c_hi = int(np.ceil((g_left + grid.width * res + 180) * sp)) + 1
    z = _read_dem_block(
        index, g_lo - 1, g_hi + 1, c_lo - 1, c_hi + 1, sp, handles
    )  # one extra sample all round for the stencil
    if not np.isfinite(z).any():
        return None
    lat_c = 90 - np.arange(g_lo - 1, g_hi + 1) / sp
    lat_km, lon_km = wgs84_km_per_degree(lat_c.reshape(-1, 1))
    dz_drow, dz_dcol = np.gradient(z, 1.0, 1.0)
    dz_dy = -dz_drow / (lat_km * 1000.0 / sp)  # rows run southwards
    dz_dx = dz_dcol / (lon_km * 1000.0 / sp)
    slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))[1:-1, 1:-1]
    slope[~np.isfinite(z[1:-1, 1:-1])] = np.nan
    rows_c = 90 - np.arange(g_lo, g_hi) / sp
    cols_c = np.arange(c_lo, c_hi) / sp - 180
    grow = np.floor((g_top - rows_c) / res + 1e-6).astype(np.int64) - r0
    gcol = np.floor((cols_c - g_left) / res + 1e-6).astype(np.int64)
    keep_r, keep_c = (grow >= 0) & (grow < r1 - r0), (gcol >= 0) & (gcol < grid.width)
    ix = np.ix_(keep_r, keep_c)
    return z[1:-1, 1:-1][ix], slope[ix], grow[keep_r], gcol[keep_c]


def glo30_aligned_outputs(
    dem_tiles: list,
    grid: GridContext,
    *,
    elevation_out=None,
    slope_out=None,
    counts_out=None,
    samples_per_degree: int | None = None,
    nodata_out: float = NODATA_FLOAT,
    checkpoint_dir: Path | None = None,
    checkpoint_key: str | None = None,
) -> dict[str, Path | None]:
    """The aligned elevation, the aligned slope and the slope bins of the grid from ONE pass over the Copernicus GLO-30 tiles (COMMAND 75).

    `elevation_and_slope_from_glo30` and `slope_class_counts` each walked the strips of the grid, read the same tiles and computed the same
    slope; the strip is now read and differentiated once and feeds the means (elevation, slope) and the 1 degree bins. Every output is what
    the two functions wrote before (the same samples, the same pixel rule, the same order of summation): byte-identical rasters. An output
    whose path is None is not computed or written.

    Returns a dict with the keys `elevation`, `slope` and `slope_counts`: the written path, or None when it was not asked for or no valid
    sample exists for it (elevation and slope: no valid elevation sample; counts: no valid slope sample).

    With `checkpoint_dir` and `checkpoint_key` (the key of the layer: its inputs, grid and code) the finished result of every group of
    `_CHECKPOINT_UNIT_ROWS` grid rows is stored (`core.checkpoint`), and a run that starts again after an interruption takes those groups from
    the store instead of computing them: each row is a function of its own samples only, so what is written is the same, value for value. The
    caller clears the directory once the rasters are recorded.

    Implements: M-F2a-07, M-F2a-08.
    """
    index = _glo30_tile_index(dem_tiles)
    sp = (
        samples_per_degree or _GLO30_SAMPLES_PER_DEGREE
    )  # a tile has this many samples per side (tests use smaller synthetic tiles)
    want_means = elevation_out is not None or slope_out is not None
    want_counts = counts_out is not None
    if not (want_means or want_counts):
        return {"elevation": None, "slope": None, "slope_counts": None}

    # Nothing the size of the grid is held (COMMAND 88): a strip of grid rows is final once it is processed, so its rows go to the output rasters in
    # blocks of `_OUTPUT_BLOCK_ROWS` (a whole number of strips and of 256-pixel tile rows, so no tile is written twice). The 41-band count array alone
    # was 1.26 GB for BRA. Each pixel's values come from the same samples summed in the same order as before: the rasters are the same.
    width = grid.width
    block_rows = _OUTPUT_BLOCK_ROWS
    mean_profile = {
        "driver": "GTiff",
        "dtype": "float32",
        "width": width,
        "height": grid.height,
        "count": 1,
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": nodata_out,
        "compress": "lzw",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    counts_profile = {
        "driver": "GTiff",
        "dtype": "uint16",
        "width": width,
        "height": grid.height,
        "count": SLOPE_BINS,
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": SLOPE_COUNT_NODATA,
        "compress": "deflate",
        "predictor": 2,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    progress = PeriodicProgress(
        logger, -(-grid.height // _SLOPE_STRIP_GRID_ROWS), "elevation, slope and slope bins from GLO-30"
    )
    streams: dict[str, RasterStream] = {}
    any_elevation = any_counts = False
    written: dict[str, Path | None] = {"elevation": None, "slope": None, "slope_counts": None}
    store = None
    if checkpoint_dir is not None and checkpoint_key is not None:
        store = CheckpointStore(
            checkpoint_dir,
            make_key(
                layer=checkpoint_key,
                outputs=[elevation_out is not None, slope_out is not None, want_counts],
                block_rows=block_rows,
                unit_rows=_CHECKPOINT_UNIT_ROWS,
                strip_rows=_SLOPE_STRIP_GRID_ROWS,
                samples_per_degree=sp,
                nodata=nodata_out,
                shape=[grid.height, width],
            ),
            label="elevation, slope and slope bins",
        )

    def compute_unit(u0: int, u1: int, handles) -> tuple[dict[str, np.ndarray], dict[str, bool]]:
        """The final rows `u0:u1` of the elevation, the slope and the bins: the same values the whole block gave row by row."""
        rows_u = u1 - u0
        sums = {k: np.zeros((rows_u, width)) for k in ("z", "slope")} if want_means else {}
        n = {k: np.zeros((rows_u, width), dtype=np.int64) for k in ("z", "slope")} if want_means else {}
        counts = np.zeros((SLOPE_BINS, rows_u, width), dtype=np.uint16) if want_counts else None
        for r0 in range(u0, u1, _SLOPE_STRIP_GRID_ROWS):
            progress.step()
            r1 = min(r0 + _SLOPE_STRIP_GRID_ROWS, u1)
            strip = _glo30_strip_samples(index, grid, r0, r1, sp, handles)
            if strip is None:
                continue
            z, slope, grow, gcol = strip
            lo, hi = r0 - u0, r1 - u0
            if want_means:
                pixel = grow[:, None] * width + gcol[None, :]
                for name, values in (("z", z), ("slope", slope)):
                    ok = np.isfinite(values)
                    if not ok.any():
                        continue
                    size = (r1 - r0) * width
                    total = np.bincount(pixel[ok], weights=values[ok].astype(np.float64), minlength=size)
                    count = np.bincount(pixel[ok], minlength=size)
                    sums[name][lo:hi] = total.reshape(r1 - r0, width)
                    n[name][lo:hi] = count.reshape(r1 - r0, width)
            if want_counts:
                valid = np.isfinite(slope)
                if not valid.any():
                    continue
                bins = np.clip(np.floor(np.where(valid, slope, 0)), 0, SLOPE_BINS - 1).astype(np.int32)
                key = (grow[:, None] * width + gcol[None, :]) * SLOPE_BINS + bins
                flat = np.bincount(key[valid], minlength=(r1 - r0) * width * SLOPE_BINS)
                counts[:, lo:hi, :] = flat.reshape(r1 - r0, width, SLOPE_BINS).transpose(2, 0, 1).astype(np.uint16)
        outside = ~grid.country_mask[u0:u1]
        result: dict[str, np.ndarray] = {}
        flags = {"has_z": False, "has_counts": False}
        if want_means:
            flags["has_z"] = bool(n["z"].any())
            for name in ("z", "slope"):
                data = np.full((rows_u, width), nodata_out, dtype=np.float32)
                has = n[name] > 0
                data[has] = (sums[name][has] / n[name][has]).astype(np.float32)
                data[outside] = nodata_out
                result[name] = data
        if want_counts:
            flags["has_counts"] = bool(counts.any())
            counts[:, outside] = SLOPE_COUNT_NODATA
            result["counts"] = counts
        return result, flags

    resumed = 0
    with contextlib.ExitStack() as stack, contextlib.closing(_TileHandles()) as handles:
        if want_means:
            for name, out in (("elevation", elevation_out), ("slope", slope_out)):
                if out is not None:
                    streams[name] = stack.enter_context(open_raster_stream(out, **mean_profile))
        if want_counts:
            streams["slope_counts"] = stack.enter_context(open_raster_stream(counts_out, **counts_profile))
        for b0 in range(0, grid.height, block_rows):
            b1 = min(b0 + block_rows, grid.height)
            rows = b1 - b0
            block: dict[str, np.ndarray] = {}
            if want_means:
                block["z"] = np.full((rows, width), nodata_out, dtype=np.float32)
                block["slope"] = np.full((rows, width), nodata_out, dtype=np.float32)
            if want_counts:
                block["counts"] = np.zeros((SLOPE_BINS, rows, width), dtype=np.uint16)
            for u0 in range(b0, b1, _CHECKPOINT_UNIT_ROWS):
                u1 = min(u0 + _CHECKPOINT_UNIT_ROWS, b1)
                lo, hi = u0 - b0, u1 - b0
                unit = u0 // _CHECKPOINT_UNIT_ROWS
                stored = store.load_arrays(unit) if store is not None else None
                if stored is not None and all(
                    stored[0].get(name) is not None and stored[0][name].shape[-2:] == (u1 - u0, width) for name in block
                ):
                    result, flags = stored[0], stored[1]
                    resumed += 1
                    for _ in range(u1 - u0):
                        progress.step()
                else:
                    result, flags = compute_unit(u0, u1, handles)
                    if store is not None:
                        store.save_arrays(unit, result, flags)
                if want_means:
                    block["z"][lo:hi] = result["z"]
                    block["slope"][lo:hi] = result["slope"]
                    any_elevation = any_elevation or bool(flags["has_z"])
                if want_counts:
                    block["counts"][:, lo:hi, :] = result["counts"]
                    any_counts = any_counts or bool(flags["has_counts"])
            window = Window(0, b0, width, rows)
            if want_means:
                for name, key_name in (("z", "elevation"), ("slope", "slope")):
                    if key_name in streams:
                        streams[key_name].dataset.write(block[name], 1, window=window)
            if want_counts:
                streams["slope_counts"].dataset.write(block["counts"], window=window)
        if resumed:
            logger.info("elevation, slope and slope bins: %d groups of rows taken from the checkpoint.", resumed)
        if want_means and any_elevation:
            for name in ("elevation", "slope"):
                if name in streams:
                    streams[name].dataset.update_tags(
                        source="Copernicus GLO-30, mean of the 30 m samples per pixel", samples_per_degree=str(sp)
                    )
                    written[name] = streams[name].commit()
        if want_counts and any_counts:
            streams["slope_counts"].dataset.update_tags(slope_bins_deg="1", last_bin_open="true", samples_per_degree=str(sp))
            written["slope_counts"] = streams["slope_counts"].commit()
    return written


def elevation_and_slope_from_glo30(
    dem_tiles: list,
    elevation_out,
    slope_out,
    grid: GridContext,
    samples_per_degree: int | None = None,
    nodata_out: float = NODATA_FLOAT,
):
    """Aligned elevation (m) and slope (degrees) of the grid, both as the mean of the 30 m Copernicus GLO-30 samples inside each pixel.

    One source and one pixel rule for both rasters (D-F2a-021, COMMAND 55): the samples are counted into the pixel that contains their
    centre exactly as in `slope_class_counts`, so the elevation has a value wherever the slope has one (a pixel that has a sample has an
    elevation; the slope also needs the stencil) and neither is displaced against the other. A pixel with no valid sample, and every pixel
    outside the country mask, is `nodata_out`. Returns (elevation path, slope path), or (None, None) if no sample was valid.

    Implements: M-F2a-08. The work is `glo30_aligned_outputs`, which also gives the slope bins from the same pass.
    """
    out = glo30_aligned_outputs(
        dem_tiles,
        grid,
        elevation_out=elevation_out,
        slope_out=slope_out,
        samples_per_degree=samples_per_degree,
        nodata_out=nodata_out,
    )
    return out["elevation"], out["slope"]


def slope_class_counts(
    dem_tiles: list,
    out_path,
    grid: GridContext,
    samples_per_degree: int | None = None,
):
    """Per grid pixel, how many 30 m DEM samples have a slope in each 1 degree bin (D-F2a-016).

    Slope is computed on the native 30 m samples (central differences with WGS84 geodesic spacing per row, as in
    `derive_slope_from_dem`) and each sample is counted into the grid pixel that contains its centre; centres exactly on a pixel
    edge go to the pixel below and to the east. Band i holds the samples with slope in [i, i+1) degrees; the last band holds
    40 degrees and above. A sample whose stencil touches a missing value is counted in no band, so a pixel with no valid sample
    has all bands zero. Because the slope is kept as a distribution, the share above any threshold can be read later, which is
    what lets the slope maximum be a range. Pixels outside the country are SLOPE_COUNT_NODATA. Returns the output path, or
    None if no sample was valid.

    Implements: M-F2a-07. The work is `glo30_aligned_outputs`, which also gives the elevation and the slope from the same pass.
    """
    return glo30_aligned_outputs(
        dem_tiles, grid, counts_out=out_path, samples_per_degree=samples_per_degree
    )["slope_counts"]


WORLDCOVER_CLASSES = (10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100)
LAND_COVER_COUNT_NODATA = 65535
_STRIP_GRID_ROWS = 8  # grid rows read at once from a tile (8 x 120 source rows)
_COUNT_THREADS = 4  # WorldCover tiles counted at the same time; each holds one strip of its tile in memory


class LandCoverCountNotExactError(RuntimeError):
    """The land-cover tiles of a country cannot be block-counted exactly on the analysis grid (M-F2a-06): stop and report."""


def _exact_block_factor(src, grid: GridContext) -> int | None:
    """k if the grid pixel is k x k source pixels and the tile edges sit on grid pixel edges (exact block counting), else None."""
    grid_res = abs(grid.transform.a)
    t_res = abs(src.transform.a)
    k = round(grid_res / t_res)
    if (
        k < 1
        or abs(k * t_res - grid_res) > 1e-9 * grid_res
        or abs(abs(src.transform.e) - t_res) > 1e-12
    ):
        return None
    off_c = (src.transform.c - grid.transform.c) / grid_res
    off_r = (grid.transform.f - src.transform.f) / grid_res
    if abs(off_c - round(off_c)) > 1e-6 or abs(off_r - round(off_r)) > 1e-6:
        return None
    return k


def _count_region(src, grid: GridContext, k: int) -> tuple[int, int, int, int, int, int] | None:
    """The window of the grid that block-counting one tile fills, `(gr0, gr1, gc0, gc1, r_t, c_t)`, or None if the tile does not touch the grid."""
    c_t = round((src.transform.c - grid.transform.c) / abs(grid.transform.a))
    r_t = round((grid.transform.f - src.transform.f) / abs(grid.transform.a))
    t_cols, t_rows = src.width // k, src.height // k
    gr0, gr1 = max(r_t, 0), min(r_t + t_rows, grid.height)
    gc0, gc1 = max(c_t, 0), min(c_t + t_cols, grid.width)
    if gr0 >= gr1 or gc0 >= gc1:
        return None
    return gr0, gr1, gc0, gc1, r_t, c_t


def _count_exact(src, counts: np.ndarray, grid: GridContext, k: int, lut: np.ndarray) -> bool:
    """Block-count one tile into `counts` (class bands only); False if the tile does not touch the grid."""
    n_classes = len(WORLDCOVER_CLASSES)
    region = _count_region(src, grid, k)
    if region is None:
        return False
    gr0, gr1, gc0, gc1, r_t, c_t = region
    n_c = gc1 - gc0
    rb = (np.arange(_STRIP_GRID_ROWS * k) // k)[:, None]
    cb = (np.arange(n_c * k) // k)[None, :]
    base = ((rb * n_c + cb) * (n_classes + 1)).astype(np.int32)
    for r in range(gr0, gr1, _STRIP_GRID_ROWS):
        nr = min(_STRIP_GRID_ROWS, gr1 - r)
        win = Window((gc0 - c_t) * k, (r - r_t) * k, n_c * k, nr * k)
        key = lut[src.read(1, window=win)].astype(np.int32) + base[: nr * k]
        per = np.bincount(key.ravel(), minlength=nr * n_c * (n_classes + 1)).reshape(
            nr, n_c, n_classes + 1
        )
        for i in range(n_classes):
            counts[i, r : r + nr, gc0:gc1] = per[:, :, i + 1]
    return True


def _windows_disjoint(tiles: list, grid: GridContext, k: int) -> bool:
    """True if no two tiles fill the same pixel of the grid when block-counted."""
    filled = np.zeros((grid.height, grid.width), dtype=bool)
    for tile in tiles:
        with rasterio.open(str(tile)) as src:
            region = _count_region(src, grid, k)
        if region is None:
            continue
        gr0, gr1, gc0, gc1 = region[:4]
        if filled[gr0:gr1, gc0:gc1].any():
            return False
        filled[gr0:gr1, gc0:gc1] = True
    return True


def land_cover_class_counts(
    lc_tiles: list,
    out_path,
    grid: GridContext,
    country_gdf,
    checkpoint_dir: Path | None = None,
    checkpoint_key: str | None = None,
):
    """Per grid pixel, how many ESA WorldCover samples fall in each class (D-F2a-015).

    The point-sample mosaic (`mosaic_land_cover`) labels a 1.1 km pixel with the class of the one source sample under
    its centre, which makes every cell share noisy (about +-10 percentage points at a 50 % share). Here the samples under each
    pixel are counted instead: band i holds the number of samples of class WORLDCOVER_CLASSES[i] (uint16).

    Implements: M-F2a-06.

    The count is an exact block count: every in-country tile must be a whole fraction of the grid pixel and sit on its edges (the
    10 m global tiles on the 0.05 degree lattice: 120 x 120 samples per 0.01 degree pixel). Samples of no class (open sea) are in no
    band (the tag `samples_per_pixel` gives the full pixel). Pixels outside the country are LAND_COVER_COUNT_NODATA in every band.

    Raises:
        LandCoverCountNotExactError: an in-country tile cannot be block-counted exactly on the grid (no approximate mode exists).
        RuntimeError: a tile that cannot be read overlaps the country, as in `mosaic_land_cover`.

    With `checkpoint_dir` and `checkpoint_key` (the key of the layer) the counts of every finished tile are stored (`core.checkpoint`) and a run
    that starts again after an interruption takes them from the store: a tile fills its own window of the grid completely, so the window is the
    same however the tiles are ordered. The caller clears the directory once the raster is recorded.

    Returns the output path, or None if no tile overlapped.
    """
    bounds_main = tuple(float(b) for b in country_gdf.total_bounds)
    n_classes = len(WORLDCOVER_CLASSES)
    in_country = []
    exact_k: set[int | None] = set()
    for tile in lc_tiles:
        tile_path = Path(tile)
        tile_bounds = None
        try:
            with rasterio.open(str(tile)) as src:
                tile_bounds = tuple(float(b) for b in src.bounds)
                if _bbox_overlaps(tile_bounds, bounds_main):
                    in_country.append(tile_path)
                    exact_k.add(_exact_block_factor(src, grid))
        except Exception as exc:
            footprint = tile_bounds or _esa_worldcover_tile_bounds(tile_path.name)
            if footprint is not None and _bbox_overlaps(footprint, bounds_main):
                raise RuntimeError(
                    f"land_cover_class_counts: tile {tile_path.name!r} could not be read ({type(exc).__name__}: {exc}) and its "
                    f"footprint {footprint} overlaps the country, which would leave a coverage gap."
                ) from exc
            logger.warning(
                "    Land cover tile %s skipped (%s: %s).", tile_path.name, type(exc).__name__, exc
            )
    if not in_country:
        return None
    if None in exact_k or len(exact_k) != 1:
        raise LandCoverCountNotExactError(
            f"land_cover_class_counts: the in-country tiles cannot be block-counted exactly on the {abs(grid.transform.a)} degree grid "
            f"(samples per pixel side found: {sorted(k for k in exact_k if k is not None)}, tiles off the grid or not a whole "
            f"fraction of the pixel: {None in exact_k}); no approximate mode exists (M-F2a-06)."
        )
    n_bands = n_classes
    counts = np.zeros((n_bands, grid.height, grid.width), dtype=np.uint16)
    lut = np.zeros(256, dtype=np.uint8)  # 0 = no class, i + 1 = class i
    for i, cls in enumerate(WORLDCOVER_CLASSES):
        lut[cls] = i + 1
    progress = PeriodicProgress(logger, len(in_country), "land_cover class counts")
    block_factor = next(iter(exact_k))
    store = None
    if checkpoint_dir is not None and checkpoint_key is not None:
        store = CheckpointStore(
            checkpoint_dir,
            make_key(
                layer=checkpoint_key,
                tiles=[p.name for p in in_country],
                block_factor=block_factor,
                shape=[n_bands, grid.height, grid.width],
            ),
            label="land_cover class counts",
        )
    used = 0
    pending: list[Path] = []
    for tile_path in in_country:
        stored = store.load_arrays(tile_path.stem) if store is not None else None
        if stored is None:
            pending.append(tile_path)
            continue
        progress.step()
        arrays, meta = stored
        if meta["touched"]:
            gr0, gr1, gc0, gc1 = meta["window"]
            counts[:, gr0:gr1, gc0:gc1] = arrays["counts"]
        used += int(meta["touched"])

    def count_tile(tile_path: Path) -> bool:
        with rasterio.open(str(tile_path)) as src:
            region = _count_region(src, grid, block_factor)
            touched = _count_exact(src, counts, grid, block_factor, lut)
        # Stored by the thread that counted it: an interruption keeps every finished tile, whatever the order they finish in.
        if store is not None:
            if touched:
                gr0, gr1, gc0, gc1 = region[:4]
                store.save_arrays(
                    tile_path.stem,
                    {"counts": counts[:, gr0:gr1, gc0:gc1]},
                    {"touched": True, "window": [gr0, gr1, gc0, gc1]},
                )
            else:
                store.save_arrays(tile_path.stem, {}, {"touched": False})
        return touched

    # Each tile fills its own window of `counts`, so tiles can be counted at the same time. Where two windows overlap the later
    # tile wins, so such a set is counted one tile at a time, in the order of the list.
    workers = _COUNT_THREADS if _windows_disjoint(pending, grid, block_factor) else 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for touched in pool.map(count_tile, pending):
            progress.step()
            used += int(touched)
    logger.info("    Land cover class counts (exact blocks): %d tiles used.", used)
    if used == 0:
        return None
    spp = next(iter(exact_k)) ** 2
    counts[:, ~grid.country_mask] = LAND_COVER_COUNT_NODATA
    profile = {
        "driver": "GTiff",
        "dtype": "uint16",
        "width": grid.width,
        "height": grid.height,
        "count": n_bands,
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": LAND_COVER_COUNT_NODATA,
        "compress": "deflate",
        "predictor": 2,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    with safe_raster_write(out_path, **profile) as dst:
        dst.write(counts)
        dst.update_tags(
            worldcover_classes=",".join(str(c) for c in WORLDCOVER_CLASSES),
            samples_per_pixel=str(spp),
        )
    return Path(out_path)


def _nonzero_window(part: np.ndarray) -> list[int] | None:
    """`[row0, row1, col0, col1]` of the smallest window that holds every non-zero cell of `part`, or None when it is all zero."""
    rows = np.flatnonzero(part.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(part.any(axis=0))
    return [int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1]


def _merge_first_wins(lc_out: np.ndarray, part: np.ndarray, window: list[int]) -> None:
    """Put the cells of `part` (the tile, in `window` of the mosaic) that are not zero where the mosaic is still zero: the first tile to cover a pixel keeps it."""
    r0, r1, c0, c1 = window
    target = lc_out[r0:r1, c0:c1]
    fill = (part > 0) & (target == 0)
    target[fill] = part[fill]


def mosaic_land_cover(
    lc_tiles: list,
    out_path,
    grid: GridContext,
    country_gdf,
    warp_mem_limit_mb: int = 1024,
    checkpoint_dir: Path | None = None,
    checkpoint_key: str | None = None,
):
    """Build an ESA WorldCover mosaic from multiple tiles.

    Reprojects and merges tiles onto the reference grid (nearest-
    neighbour). Tiles whose (real, opened) bounds don't overlap the
    country are skipped without being opened for reprojection.

    A tile that fails to open/read/reproject (corrupted file) is a
    different matter (docs/DECISIONS.md 2026-09-11, "mosaic_land_cover
    fail-loud on in-country gaps" — same fail-loud policy as the WDPA
    data-integrity check): if its footprint overlaps the country being
    processed, this raises rather than silently leaving that area at
    the mosaic's zero-initialized fill value (which is NOT the output
    raster's declared nodata — see `run_grid_alignment_phase`, which
    nodata-masks everything outside the country afterward, but never
    touches gaps left INSIDE it). A skipped tile that is genuinely
    outside the country (the common case — e.g. the 6 corrupted BRA
    tiles this session, all outside Brazil's mainland) is not an error;
    it is logged for traceability instead. Since a file that won't even
    open has no readable bounds of its own, that overlap check falls
    back to the tile's NOMINAL bounds parsed from its ESA WorldCover
    filename (`_esa_worldcover_tile_bounds`) — if the filename doesn't
    match the expected pattern either, the footprint is genuinely
    unknown and this degrades to the same warn-and-skip as before,
    rather than guessing.

    Args:
        lc_tiles: ESA WorldCover tile paths.
        out_path: Output path for the mosaicked raster.
        grid: Target GridContext.
        country_gdf: Country GeoDataFrame, for the tile-overlap bounds check.
        warp_mem_limit_mb: Working memory of one GDAL warp chunk, MB. Nearest-neighbour takes the value of one source pixel, so the chunking
            decides the memory and never a value.
        checkpoint_dir: With `checkpoint_key` (the key of the layer), where the part of the mosaic each finished tile contributed is stored
            (`core.checkpoint`); a run that starts again after an interruption takes those parts from the store and merges them in the same
            order, so the first tile to cover a pixel still keeps it. The caller clears the directory once the raster is recorded.
        checkpoint_key: The key of the layer; the list of tiles in order and the warp memory limit are added to it.

    Returns:
        Path to the mosaicked land-cover raster, or None if no tile was used.

    Raises:
        RuntimeError: If a tile can't be read AND its footprint (real or
            nominal) overlaps the country being processed — the gap
            would otherwise be silent and indistinguishable from
            legitimate "no data here" downstream.
    """
    lc_out = np.zeros((grid.height, grid.width), dtype=np.uint8)
    bounds_main = tuple(float(b) for b in country_gdf.total_bounds)
    used = skipped = 0

    # A periodic INFO line (COMMAND ADJ-7), not a progress bar: this loop
    # has taken up to ~66 minutes for BRA (155 tiles), and a bar's
    # carriage-return redraw is unreadable once the console is
    # redirected to a log file (CONVENTIONS.md "Long-running scripts").
    progress = PeriodicProgress(logger, len(lc_tiles), "land_cover mosaic")
    store = None
    if checkpoint_dir is not None and checkpoint_key is not None:
        store = CheckpointStore(
            checkpoint_dir,
            make_key(
                layer=checkpoint_key,
                tiles=[Path(t).name for t in lc_tiles],  # the order decides which tile keeps a pixel two tiles cover
                warp_mem_limit_mb=warp_mem_limit_mb,  # the chunking of a warp changed 180 pixels of BRA (COMMAND 88)
                shape=[grid.height, grid.width],
            ),
            label="land_cover mosaic",
        )

    for tile in lc_tiles:
        progress.step()
        tile_path = Path(tile)
        tile_bounds: tuple[float, float, float, float] | None = None
        stored = store.load_arrays(tile_path.stem) if store is not None else None
        if stored is not None:
            arrays, meta = stored
            if meta["window"] is not None:
                _merge_first_wins(lc_out, arrays["part"], meta["window"])
            used += 1
            continue
        try:
            with rasterio.open(str(tile)) as src:
                tile_bounds = tuple(float(b) for b in src.bounds)
                if not _bbox_overlaps(tile_bounds, bounds_main):
                    skipped += 1
                    continue

                tile_reprojected = np.zeros((grid.height, grid.width), dtype=np.uint8)
                reproject(
                    source=rasterio.band(src, 1),
                    destination=tile_reprojected,
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=grid.transform,
                    dst_crs=grid.crs,
                    resampling=Resampling.nearest,
                    src_nodata=0,
                    dst_nodata=0,
                    warp_mem_limit=warp_mem_limit_mb,
                )
                mask_fill = (tile_reprojected > 0) & (lc_out == 0)
                lc_out[mask_fill] = tile_reprojected[mask_fill]
                used += 1
                if store is not None:
                    window = _nonzero_window(tile_reprojected)
                    part = {} if window is None else {"part": tile_reprojected[window[0] : window[1], window[2] : window[3]]}
                    store.save_arrays(tile_path.stem, part, {"window": window})
        except Exception as exc:
            footprint = tile_bounds or _esa_worldcover_tile_bounds(tile_path.name)
            if footprint is not None and _bbox_overlaps(footprint, bounds_main):
                raise RuntimeError(
                    f"mosaic_land_cover: tile {tile_path.name!r} could not be read "
                    f"({type(exc).__name__}: {exc}), and its {'real' if tile_bounds else 'nominal'} "
                    f"footprint {footprint} overlaps the country being mosaicked — this "
                    "would silently leave a land-cover coverage gap inside the study "
                    "area. Fix or remove the file."
                ) from exc
            skipped += 1
            logger.warning(
                "    Land cover tile %s could not be read (%s: %s) — skipped (%s).",
                tile_path.name,
                type(exc).__name__,
                exc,
                "no bbox overlap with the country"
                if footprint is not None
                else "footprint unknown, filename didn't match the expected tile pattern",
            )

    logger.info("    Land cover mosaic: %d tiles used, %d skipped.", used, skipped)

    if used == 0:
        return None

    lc_out[~grid.country_mask] = NODATA_UINT8

    profile = {
        "driver": "GTiff",
        "dtype": "uint8",
        "width": grid.width,
        "height": grid.height,
        "count": 1,
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": NODATA_UINT8,
        "compress": "lzw",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    with safe_raster_write(out_path, **profile) as dst:
        dst.write(lc_out, 1)

    return out_path
