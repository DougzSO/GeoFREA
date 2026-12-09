"""Hydro plants of one country from the canonical GEM table (M-M1-01, M-M1-05, V-06).

Filters: technology hydro, `in_m1_scope` (the statuses of M-F1-06), the country of the plant or, for a binational unit, the country named in the
GEM binational columns. A binational unit enters each country with that country's share of the capacity (never the total twice); a share of
zero or a unit without coordinates leaves with a count. A record whose licence is `unassigned` never enters (it cannot be redistributed).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict

from .contracts import LICENSE_UNASSIGNED, TECH_HYDRO

UNITS_FILE = "gem_canonical_units.parquet"
NEEDED = (
    "gem_unit_id",
    "plant_name",
    "tech",
    "country_iso3",
    "in_m1_scope",
    "status",
    "hydro_typology",
    "capacity_mw",
    "lat",
    "lon",
    "location_accuracy",
    "subnational_unit",
    "is_binational",
    "hydro_country_1",
    "hydro_country_2",
    "hydro_capacity_1_mw",
    "hydro_capacity_2_mw",
    "license_record",
)


class PlantsError(ValueError):
    pass


class PlantsLoad(BaseModel):
    model_config = ConfigDict(extra="forbid")

    n_candidates: int
    n_loaded: int
    n_binational_share: int
    dropped_no_coordinates: int
    dropped_zero_share: int
    dropped_unassigned_licence: int


def country_capacity(df: pd.DataFrame, country_name: str) -> pd.Series:
    """Capacity (MW) of each unit that belongs to the country: the total for a national unit, the country's share for a binational one."""
    cap = df["capacity_mw"].astype("float64").copy()
    binat = df["is_binational"].fillna(False).astype(bool)
    for k in (1, 2):
        mine = binat & df[f"hydro_country_{k}"].eq(country_name)
        cap = cap.where(~mine, df[f"hydro_capacity_{k}_mw"].astype("float64"))
    return cap


def load_hydro_plants(
    units: pd.DataFrame, iso: str, country_name: str
) -> tuple[pd.DataFrame, PlantsLoad]:
    """Hydro plants of `iso` (see the module docstring). `units` is the canonical table (`gem_canonical_units.parquet`)."""
    missing = sorted(set(NEEDED) - set(units.columns))
    if missing:
        raise PlantsError(f"canonical table without columns {missing}")
    hyd = units[units["tech"].eq(TECH_HYDRO) & units["in_m1_scope"].fillna(False).astype(bool)]
    binat = hyd["is_binational"].fillna(False).astype(bool)
    named = hyd["hydro_country_1"].eq(country_name) | hyd["hydro_country_2"].eq(country_name)
    mine = hyd[hyd["country_iso3"].eq(iso) | (binat & named)].copy()
    n_cand = len(mine)
    mine["capacity_mw"] = country_capacity(mine, country_name)
    n_share = int(
        (mine["is_binational"].fillna(False).astype(bool) & named.reindex(mine.index)).sum()
    )
    no_xy = mine["lat"].isna() | mine["lon"].isna()
    zero = ~(mine["capacity_mw"] > 0)
    unassigned = mine["license_record"].eq(LICENSE_UNASSIGNED) | mine["license_record"].isna()
    keep = mine[~no_xy & ~zero & ~unassigned].copy()
    keep["country"] = iso
    keep["region"] = keep["subnational_unit"]
    out = keep[
        [
            "country",
            "gem_unit_id",
            "plant_name",
            "region",
            "hydro_typology",
            "status",
            "capacity_mw",
            "lat",
            "lon",
            "location_accuracy",
            "license_record",
        ]
    ].reset_index(drop=True)
    return out, PlantsLoad(
        n_candidates=n_cand,
        n_loaded=len(out),
        n_binational_share=n_share,
        dropped_no_coordinates=int(no_xy.sum()),
        dropped_zero_share=int((zero & ~no_xy).sum()),
        dropped_unassigned_licence=int((unassigned & ~no_xy & ~zero).sum()),
    )


def read_units(canonical_dir: Path) -> pd.DataFrame:
    path = canonical_dir / UNITS_FILE
    if not path.is_file():
        raise PlantsError(f"canonical GEM table not found: {path}")
    return pd.read_parquet(path, columns=list(NEEDED))
