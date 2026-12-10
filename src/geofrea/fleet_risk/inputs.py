"""Real inputs of M1 and the entry point of the phase: reads the files, applies the registered configuration, calls `build_fleet_risk`.

Files (all read-only): the canonical GEM table (`raw/gem_canonical_v2/`, DEC-124), GADM level 1, HydroRIVERS v1.0 and HydroBASINS v1c level 12 (as acquired, the
basin file is read inside its original zip), the `hydrology_forcing` table of the country, and for the solar and wind components the F4 `forcing.parquet`
with the F5 settings and the F2b resource rasters (`atmosphere_inputs`). The distance limit and the H1 / H2 rules come from `config/fleet_risk.yaml`; there is no
default for any of them. A country without a registered limit has its hydro component `not_evaluable` (the limit of another country is never used, no
guess is made); it does not stop the solar and wind components.
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import pandas as pd

from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name
from geofrea.hydrology_forcing.pipeline import table_path as hydrology_table_path

from .atmospheric import WindPixelInputs
from .config import FleetRiskConfig
from .contracts import TECH_HYDRO
from .hypotheses import H1Rule, H2Rule
from .pipeline import AtmosphereInputs, FleetRiskError, FleetRiskSummary, build_fleet_risk
from .plants import read_units, split_units
from .regions import read_region_polygons

CANONICAL_DIR = (
    "gem_canonical_v2"  # the table with the licence enriched by `Other IDs (unit/phase)` (OQ-120)
)
PAD_DEG = 0.5
LOG = logging.getLogger(__name__)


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


def atmosphere_inputs(
    iso: str,
    *,
    climate_dir: Path,
    siting_dir: Path,
    solar: object | None,
    wind: object | None,
) -> AtmosphereInputs:
    """Inputs of the solar and wind components: the F4 forcing of the country, `gamma` of the resolved solar technology and the wind pixel inputs.

    `solar` and `wind` are the `ResolvedTechnology` of F5 (`technical_potential.pipeline.resolve_technology`) or None when the parameters of that
    technology are absent: the component is then `not_evaluable` with a reason, and nothing is assumed in place of a parameter.
    """
    path = Path(climate_dir) / scaled_name("climate_forcing", "forcing.parquet")
    if not path.is_file():
        raise FleetRiskError(f"{iso}: the F4 forcing is missing, F4 must have run: {path}")
    forcing = pd.read_parquet(path, columns=["cell_id", "member", "delta_rsds", "dT", "delta_wind"])
    gamma = float(solar.settings.parameters["gamma"]) if solar is not None else None
    pixels = (
        WindPixelInputs(
            settings=wind.settings,
            resource_paths={
                n: Path(siting_dir) / f"{n}.tif" for n in wind.settings.resource_layers
            },
        )
        if wind is not None
        else None
    )
    return AtmosphereInputs(forcing=forcing, gamma=gamma, wind=pixels)


def run_country(
    iso: str,
    *,
    cfg: FleetRiskConfig,
    country_name: str,
    root: Path | None = None,
    raw: Path | None = None,
    gadm_level0_sha256: str | None = None,
    atmosphere: AtmosphereInputs | None = None,
) -> FleetRiskSummary:
    """Run M1 for one country from the files and the registered configuration."""
    if cfg.region_gadm_level is None:
        raise FleetRiskError(
            "fleet_risk.yaml has no region_gadm_level (the region of a plant is the GADM unit, DEC-117)"
        )
    raw = raw or core_paths.fetched_raw("gem", "").parent
    polygons = read_region_polygons(iso, raw, cfg.region_gadm_level, gadm_level0_sha256)
    units = read_units(raw / CANONICAL_DIR)
    limit = cfg.max_distance_m.get(iso)
    hydro_plants = split_units(units, iso, country_name, TECH_HYDRO).plants
    reaches = basins = hydro = None
    if limit is None:
        LOG.warning(
            "%s: no association limit in fleet_risk.yaml max_distance_m: the hydro component is not_evaluable",
            iso,
        )
    elif not hydro_plants.empty:
        reaches, basins = read_reaches_basins(
            iso, hydro_plants, raw, cfg.hydrosheds_region.get(iso)
        )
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
        max_distance_m=limit,
        candidate_radius_m=cfg.candidate_radius_m.get(iso),
        h1_rule=h1,
        h2_rule=h2,
        root=root,
        region_polygons=polygons,
        atmosphere=atmosphere,
    )
