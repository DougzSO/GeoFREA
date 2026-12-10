"""Real inputs of M1 and the entry point of the phase: reads the files, applies the registered configuration, calls `build_fleet_risk`.

Files (all read-only): the canonical GEM table (`raw/gem_canonical_v2/`), HydroRIVERS v1.0 and HydroBASINS v1c level 12 (as acquired, the basin file is
read inside its original zip), and the `hydrology_forcing` table of the country. The distance limit and the H1 / H2 rules come from
`experiments.fleet_risk`; there is no default for any of them. A country without a registered limit is refused, never run with a guess.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from geofrea.core import paths as core_paths
from geofrea.hydrology_forcing.pipeline import table_path as hydrology_table_path

from .config import FleetRiskConfig
from .hypotheses import H1Rule, H2Rule
from .pipeline import FleetRiskError, FleetRiskSummary, build_fleet_risk
from .plants import load_hydro_plants, read_units
from .regions import read_region_polygons

CANONICAL_DIR = (
    "gem_canonical_v2"  # the table with the licence enriched by `Other IDs (unit/phase)` (OQ-120)
)
PAD_DEG = 0.5


def reaches_path(iso: str, raw: Path, r: str) -> Path:
    return (
        raw
        / "hydrosheds"
        / iso
        / f"HydroRIVERS_v10_{r}_shp"
        / f"HydroRIVERS_v10_{r}_shp"
        / f"HydroRIVERS_v10_{r}.shp"
    )


def basins_uri(r: str, raw: Path) -> str:
    zp = raw / "hydrosheds" / "_global" / "HydroBASINS_v1_standard" / f"hybas_{r}_lev01-12_v1c.zip"
    return f"zip://{zp}!hybas_{r}_lev12_v1c.shp"


def read_reaches_basins(
    iso: str, plants: pd.DataFrame, raw: Path, region: str | None
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Reaches and level-12 basins inside the extent of the plants plus a margin (never the whole continent)."""
    if not region:
        raise FleetRiskError(f"{iso}: no HydroSHEDS region in fleet_risk.yaml hydrosheds_region")
    bbox = (
        plants["lon"].min() - PAD_DEG,
        plants["lat"].min() - PAD_DEG,
        plants["lon"].max() + PAD_DEG,
        plants["lat"].max() + PAD_DEG,
    )
    rp = reaches_path(iso, raw, region)
    if not rp.is_file():
        raise FleetRiskError(f"HydroRIVERS not found: {rp}")
    reaches = gpd.read_file(rp, bbox=bbox, columns=["HYRIV_ID", "MAIN_RIV"], engine="pyogrio")
    basins = gpd.read_file(
        basins_uri(region, raw), bbox=bbox, columns=["HYBAS_ID"], engine="pyogrio"
    )
    return reaches, basins


def run_country(
    iso: str,
    *,
    cfg: FleetRiskConfig,
    country_name: str,
    root: Path | None = None,
    raw: Path | None = None,
    gadm_level0_sha256: str | None = None,
) -> FleetRiskSummary:
    """Run M1 for one country from the files and the registered configuration."""
    if iso not in cfg.max_distance_m:
        raise FleetRiskError(
            f"{iso}: no association limit in fleet_risk.yaml max_distance_m (the limit is registered after the independent verification)"
        )
    if cfg.region_gadm_level is None:
        raise FleetRiskError(
            "fleet_risk.yaml has no region_gadm_level (the region of a plant is the GADM unit, DEC-117)"
        )
    raw = raw or core_paths.fetched_raw("gem", "").parent
    polygons = read_region_polygons(iso, raw, cfg.region_gadm_level, gadm_level0_sha256)
    units = read_units(raw / CANONICAL_DIR)
    plants, _ = load_hydro_plants(units, iso, country_name)
    if plants.empty:
        raise FleetRiskError(f"{iso}: no hydro plant after the filters")
    reaches, basins = read_reaches_basins(iso, plants, raw, cfg.hydrosheds_region.get(iso))
    hydro = pd.read_parquet(hydrology_table_path(iso, root))
    h1 = H1Rule(**cfg.h1.model_dump()) if cfg.h1 else None
    h2 = H2Rule(**cfg.h2.model_dump()) if cfg.h2 else None
    return build_fleet_risk(
        iso,
        units=units,
        country_name=country_name,
        hydrology=hydro,
        reaches=reaches,
        basins=basins,
        max_distance_m=cfg.max_distance_m[iso],
        candidate_radius_m=cfg.candidate_radius_m.get(iso),
        h1_rule=h1,
        h2_rule=h2,
        root=root,
        region_polygons=polygons,
    )
