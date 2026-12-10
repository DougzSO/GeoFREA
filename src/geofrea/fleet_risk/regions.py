"""Region of a plant for the regional indicators of M1 and H1 (DEC-117, OQ-130): the GADM level-1 unit that contains the plant.

The same rule applies to every country: a plant with exact coordinates takes the `NAME_1` of the GADM polygon that contains its point. A point that
falls in no polygon (a border river, the sea), or on the boundary of two polygons, is left unassigned: nothing is guessed. The GEM `subnational_unit`
stays in the plants table as `region_gem`, as the original attribute and for sensitivity comparison; it is never mixed with GADM inside a country.

The polygons are read from the pre-placed GADM 4.1 set (`<raw>/gadm/<ISO3>/gadm41_<ISO3>_shp/`), trusted only when the level-0 file matches the
recorded checksum, as for every other use of GADM. They are used in memory; no geometry is written to any output.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import geopandas as gpd
import pandas as pd

ASSIGNED, UNASSIGNED, AMBIGUOUS = "assigned", "unassigned", "ambiguous"
EXACT = "exact"


class RegionSourceError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def gadm_dir(iso: str, raw: Path) -> Path:
    return raw / "gadm" / iso / f"gadm41_{iso}_shp"


def read_region_polygons(
    iso: str, raw: Path, level: int, level0_sha256: str | None
) -> gpd.GeoDataFrame:
    """GADM polygons of `level` for the country, with `NAME_{level}` unique. Refuses a set that cannot be verified."""
    base = gadm_dir(iso, raw)
    level0, shp = base / f"gadm41_{iso}_0.shp", base / f"gadm41_{iso}_{level}.shp"
    if not level0.is_file() or not shp.is_file():
        raise RegionSourceError(f"{iso}: GADM 4.1 level 0 and level {level} not found under {base}")
    if level0_sha256 is None:
        raise RegionSourceError(f"{iso}: no recorded gadm_level0_sha256 to verify the GADM set")
    actual = _sha256(level0)
    if actual != level0_sha256:
        raise RegionSourceError(
            f"{iso}: GADM level 0 has sha256 {actual}, recorded {level0_sha256}"
        )
    name = f"NAME_{level}"
    gdf = gpd.read_file(shp, columns=[f"GID_{level}", name], engine="pyogrio")
    if gdf.crs is None or gdf.crs.to_epsg() != 4326:
        raise RegionSourceError(f"{iso}: GADM level {level} is not in EPSG:4326 ({gdf.crs})")
    if gdf[f"GID_{level}"].duplicated().any():
        raise RegionSourceError(f"{iso}: GID_{level} is not unique in GADM level {level}")
    return gdf.rename(columns={name: "region", f"GID_{level}": "region_gid"})


def assign_regions(plants: pd.DataFrame, polygons: gpd.GeoDataFrame) -> pd.DataFrame:
    """Add `region` (GADM name, None when unassigned), `region_gid` (the first polygon that holds the point) and `region_status`; the GEM label is `region_gem`.

    Only plants with exact coordinates are assigned: the coordinate of an approximate record is not a point of the plant.
    """
    out = plants.copy()
    exact = out["location_accuracy"].astype(str).str.lower().eq(EXACT)
    pts = gpd.GeoDataFrame(
        {"_i": out.index[exact]},
        geometry=gpd.points_from_xy(out.loc[exact, "lon"], out.loc[exact, "lat"]),
        crs=4326,
    )
    hit = gpd.sjoin(pts, polygons, how="left", predicate="intersects")
    # GADM draws some units in several polygons with one name (the Indian disputed parcels `Z..` carry the name of their state): a point that touches
    # several polygons of one name is in that region; a point that touches different names is ambiguous.
    n = hit.groupby("_i")["region"].agg(lambda s: int(s.dropna().nunique()))
    one = hit[hit["_i"].map(n).eq(1) & hit["region"].notna()].sort_values("region_gid")
    one = one.drop_duplicates("_i").set_index("_i")
    out["region_gem"] = plants["region"]
    out["region"] = None
    out["region_gid"] = None
    out["region_status"] = UNASSIGNED
    out.loc[one.index, "region"] = one["region"]
    out.loc[one.index, "region_gid"] = one["region_gid"]
    out.loc[one.index, "region_status"] = ASSIGNED
    out.loc[n[n > 1].index, "region_status"] = AMBIGUOUS
    return out
