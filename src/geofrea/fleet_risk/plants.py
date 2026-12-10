"""Plants of one component of one country from the canonical GEM table (M-M1-01, M-M1-05, V-06).

`split_units` is the population of M1 (DEC-122 to DEC-124): the units of one technology of the country with status `operating`, a verified licence and
coordinates. A unit with another status goes to the non-operating inventory (input of M2). A binational unit that GEM leaves without a country
(`country_iso3` missing) is `binational_unallocated` and a pumped-storage unit is excluded from the hydro statistics; both are kept, with their original
attributes, in a table of excluded units. A binational unit that GEM assigns to the country enters with that country's share of the capacity (never the total
twice). A record whose licence is `unassigned` never enters (it cannot be redistributed).

`load_hydro_plants` is the loader of the evidence scripts written before DEC-122 (statuses of M-F1-06, binational units by name); M1 does not call it.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import pandas as pd
from pydantic import BaseModel, ConfigDict

from .contracts import (
    EXCLUDED_BINATIONAL,
    EXCLUDED_PUMPED,
    LICENSE_UNASSIGNED,
    OPERATING,
    PUMPED_STORAGE,
    TECH_HYDRO,
    TECHNOLOGIES,
)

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


OPTIONAL = (
    "gem_location_id",
    "unit_name",
    "gem_country",
)  # original attributes kept for the excluded units when the table has them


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
    import pyarrow.parquet as pq

    have = set(pq.ParquetFile(path).schema_arrow.names)
    return pd.read_parquet(path, columns=[*NEEDED, *[c for c in OPTIONAL if c in have]])


class UnitsLoad(BaseModel):
    """What the population of one component of one country lost or set aside, with the capacity of each part (the coverage denominators)."""

    model_config = ConfigDict(extra="forbid")

    n_candidates: int  # units of the technology that belong to the country
    n_operating: int  # operating, licensed, not excluded: the denominator of the coverage
    capacity_operating_mw: float
    n_loaded: int  # of those, the ones with coordinates (the plants table)
    n_non_operating: int
    n_excluded_pumped: int
    n_excluded_binational: int
    dropped_no_coordinates: int
    capacity_no_coordinates_mw: float
    dropped_zero_share: int
    dropped_unassigned_licence: int


class UnitSplit(NamedTuple):
    plants: pd.DataFrame
    excluded: pd.DataFrame
    non_operating: pd.DataFrame
    load: UnitsLoad


def _opt(df: pd.DataFrame, name: str) -> pd.Series:
    return (
        df[name]
        if name in df.columns
        else pd.Series([None] * len(df), index=df.index, dtype="object")
    )


def split_units(units: pd.DataFrame, iso: str, country_name: str, technology: str) -> UnitSplit:
    """The operating plants, the excluded units and the non-operating inventory of `technology` in `iso` (see the module docstring)."""
    if technology not in TECHNOLOGIES:
        raise PlantsError(f"unknown technology {technology!r}")
    missing = sorted(set(NEEDED) - set(units.columns))
    if missing:
        raise PlantsError(f"canonical table without columns {missing}")
    tech = units[units["tech"].eq(technology)]
    binat = tech["is_binational"].fillna(False).astype(bool)
    named = tech["hydro_country_1"].eq(country_name) | tech["hydro_country_2"].eq(country_name)
    mine = tech[tech["country_iso3"].eq(iso)].copy()
    unallocated = tech[binat & named & tech["country_iso3"].isna()].copy()
    mine["capacity_mw"] = country_capacity(mine, country_name)
    licensed = ~(mine["license_record"].eq(LICENSE_UNASSIGNED) | mine["license_record"].isna())
    operating = mine["status"].eq(OPERATING)
    pumped = operating & mine["hydro_typology"].eq(PUMPED_STORAGE) & (technology == TECH_HYDRO)

    def frame(df: pd.DataFrame, reason: str | None = None) -> pd.DataFrame:
        out = pd.DataFrame(
            {
                "country": iso,
                "technology": technology,
                "gem_unit_id": df["gem_unit_id"],
                "gem_location_id": _opt(df, "gem_location_id"),
                "plant_name": df["plant_name"],
                "unit_name": _opt(df, "unit_name"),
                "gem_country": _opt(df, "gem_country"),
                "country_iso3": df["country_iso3"],
                "status": df["status"],
                "capacity_mw": df["capacity_mw"].astype("float64"),
                "hydro_typology": df["hydro_typology"],
                "is_binational": df["is_binational"].fillna(False).astype(bool),
                "hydro_country_1": df["hydro_country_1"],
                "hydro_country_2": df["hydro_country_2"],
                "hydro_capacity_1_mw": df["hydro_capacity_1_mw"],
                "hydro_capacity_2_mw": df["hydro_capacity_2_mw"],
                "lat": df["lat"],
                "lon": df["lon"],
                "location_accuracy": df["location_accuracy"],
                "license_record": df["license_record"],
            }
        )
        out["exclusion_reason"] = reason
        return out.reset_index(drop=True)

    excluded = pd.concat(
        [frame(mine[pumped], EXCLUDED_PUMPED), frame(unallocated, EXCLUDED_BINATIONAL)],
        ignore_index=True,
    )
    non_op = mine[~operating & licensed]
    non_operating = frame(non_op).drop(
        columns=[
            "gem_location_id", "unit_name", "gem_country", "country_iso3", "is_binational", "hydro_country_1",
            "hydro_country_2", "hydro_capacity_1_mw", "hydro_capacity_2_mw", "exclusion_reason",
        ]
    )  # fmt: skip
    pool = mine[operating & ~pumped]
    zero = ~(pool["capacity_mw"] > 0)
    unassigned = ~licensed.reindex(pool.index)
    pool = pool[~zero & ~unassigned]
    no_xy = pool["lat"].isna() | pool["lon"].isna()
    keep = pool[~no_xy].copy()
    keep["country"] = iso
    keep["technology"] = technology
    keep["region"] = keep["subnational_unit"]
    plants = keep[
        [
            "country", "technology", "gem_unit_id", "plant_name", "region", "hydro_typology", "status", "capacity_mw", "lat", "lon",
            "location_accuracy", "license_record",
        ]
    ].reset_index(drop=True)  # fmt: skip
    if technology != TECH_HYDRO:
        plants["hydro_typology"] = None
    load = UnitsLoad(
        n_candidates=len(mine) + len(unallocated),
        n_operating=len(pool),
        capacity_operating_mw=float(pool["capacity_mw"].sum()),
        n_loaded=len(plants),
        n_non_operating=len(non_operating),
        n_excluded_pumped=int(pumped.sum()),
        n_excluded_binational=len(unallocated),
        dropped_no_coordinates=int(no_xy.sum()),
        capacity_no_coordinates_mw=float(pool.loc[no_xy, "capacity_mw"].sum()),
        dropped_zero_share=int(zero.sum()),
        dropped_unassigned_licence=int((unassigned & ~zero).sum()),
    )
    return UnitSplit(plants, excluded, non_operating, load)
