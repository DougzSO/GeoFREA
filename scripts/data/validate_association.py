"""Calibration and independent verification of the plant-to-river association of M1 (M-M1-06, L-272), read-only.

Independent source: Global Dam Watch GDW v1 barriers (JRC, CC BY 4.0), whose barriers carry their own river reach (`HYRIV_ID`, HydroRIVERS v1.0) and
level-12 basin (`HYBAS_L12`, HydroBASINS v1c) and whose points are placed on the river network. A GEM hydro plant is paired with a GDW barrier by
the identity of the name (normalised token set equal, unique on both sides, inside a plausibility window); no geometry other than that window picks the pair.
The pairs are split in two halves by the parity of the sha256 of `gem_unit_id`: even = calibration, odd = verification.

- positional error of an exact GEM coordinate = distance to the paired GDW point. The distance limit is its 95th percentile in the calibration half
  (refused below 20 pairs); the verification half reports the share of pairs inside that limit.
- false pairing = a plant classified `reliable` whose basin differs from the basin of its paired GDW barrier.
- the candidate radius of a coordinate marked approximate is the same percentile over the approximate plants that were paired (refused below 20).

Nothing is written under `raw/`. Output: CSV and JSON in the directory given by `--out` (default `docs/evidence/m1_association/`).

    python scripts/data/validate_association.py [--window-km 10] [--out DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

import geopandas as gpd
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import paths as core_paths
from geofrea.core.config_loader import load_countries
from geofrea.fleet_risk.association import (
    RELIABLE,
    AssociationError,
    calibrate_max_distance,
    classify,
    coverage,
)
from geofrea.fleet_risk.plants import load_hydro_plants, read_units
from geofrea.fleet_risk.spatial import CRS_M, association_inputs

SHP = {
    "BRA": ("sa", "BRA/HydroRIVERS_v10_sa_shp/HydroRIVERS_v10_sa_shp/HydroRIVERS_v10_sa.shp"),
    "IND": ("as", "IND/HydroRIVERS_v10_as_shp/HydroRIVERS_v10_as_shp/HydroRIVERS_v10_as.shp"),
    "PRT": ("eu", "PRT/HydroRIVERS_v10_eu_shp/HydroRIVERS_v10_eu_shp/HydroRIVERS_v10_eu.shp"),
}
STOP = {
    "hydroelectric", "hydro", "hydropower", "power", "plant", "station", "dam", "reservoir", "lake", "usina", "hidreletrica",
    "hidroeletrica", "uhe", "pch", "cgh", "central", "barragem", "aproveitamento", "project", "de", "da", "do", "dos", "das", "of", "the",
    "hep", "hpp", "ps", "scheme", "complex",
}  # fmt: skip
MIN_PAIRS = 20


def norm_name(s: object) -> str | None:
    """Token set of a name without generic words (accents, case and order do not matter); None when nothing is left."""
    if not isinstance(s, str):
        return None
    t = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    toks = sorted({w for w in re.split(r"[^a-z0-9]+", t) if w and w not in STOP})
    return " ".join(toks) or None


def half(uid: str) -> str:
    return (
        "calibration"
        if int(hashlib.sha256(uid.encode()).hexdigest(), 16) % 2 == 0
        else "verification"
    )


def pair_plants(plants: pd.DataFrame, gdw: gpd.GeoDataFrame, window_m: float) -> pd.DataFrame:
    """One row per GEM plant paired with one GDW barrier (see the module docstring)."""
    keys = []
    for col in ("DAM_NAME", "RES_NAME", "ALT_NAME"):
        k = gdw[["GDW_ID", col]].assign(key=gdw[col].map(norm_name)).dropna(subset=["key"])
        keys.append(k[["GDW_ID", "key"]])
    gk = pd.concat(keys).drop_duplicates()
    pk = (
        plants[["gem_unit_id", "plant_name", "lat", "lon"]]
        .assign(key=plants["plant_name"].map(norm_name))
        .dropna(subset=["key"])
    )
    cand = pk.merge(gk, on="key")
    g = gdw.set_index("GDW_ID")
    gp = gpd.GeoSeries(g.geometry, crs=4326).to_crs(CRS_M)
    pp = gpd.GeoSeries(gpd.points_from_xy(cand["lon"], cand["lat"]), crs=4326).to_crs(CRS_M)
    cand["d_gem_gdw_m"] = pp.distance(gp.reindex(cand["GDW_ID"]).reset_index(drop=True)).to_numpy()
    cand = cand[cand["d_gem_gdw_m"] <= window_m]
    n_gem = cand.groupby("GDW_ID")["gem_unit_id"].nunique()
    n_gdw = cand.groupby("gem_unit_id")["GDW_ID"].nunique()
    ok = cand["GDW_ID"].map(n_gem).eq(1) & cand["gem_unit_id"].map(n_gdw).eq(1)
    out = cand[ok].drop_duplicates(["gem_unit_id", "GDW_ID"])
    return out.merge(g[["HYRIV_ID", "HYBAS_L12"]].reset_index(), on="GDW_ID")


def read_inputs(iso: str, plants: pd.DataFrame, raw: Path):
    reg, rel = SHP[iso]
    pad = 0.5
    bbox = (
        plants.lon.min() - pad,
        plants.lat.min() - pad,
        plants.lon.max() + pad,
        plants.lat.max() + pad,
    )
    reaches = gpd.read_file(
        raw / "hydrosheds" / rel, bbox=bbox, columns=["HYRIV_ID", "MAIN_RIV"], engine="pyogrio"
    )
    zp = (
        raw / "hydrosheds" / "_global" / "HydroBASINS_v1_standard" / f"hybas_{reg}_lev01-12_v1c.zip"
    )
    basins = gpd.read_file(
        f"zip://{zp}!hybas_{reg}_lev12_v1c.shp", bbox=bbox, columns=["HYBAS_ID"], engine="pyogrio"
    )
    return reaches, basins


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--window-km", type=float, default=10.0)
    ap.add_argument("--canonical", default="gem_canonical_v2")
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "evidence" / "m1_association")
    a = ap.parse_args(argv)
    raw = core_paths.fetched_raw("gem", "").parent
    units = read_units(raw / a.canonical)
    countries = {
        iso: c["gem_country_name"]
        for iso, c in load_countries(REPO / "config" / "countries.yaml").items()
        if iso in SHP
    }
    gdw_all = gpd.read_file(
        raw / "hydrosheds" / "_global" / "GDW_v1_delta" / "GDW_barriers_v1_delta.shp"
    )
    per: dict[str, dict] = {}
    for iso, name in countries.items():
        plants, load = load_hydro_plants(units, iso, name)
        gdw = gdw_all[(gdw_all["COUNTRY"] == name) | (gdw_all["SEC_CNTRY"] == name)]
        reaches, basins = read_inputs(iso, plants, raw)
        base = association_inputs(
            plants, reaches, basins, max_distance_m=1.0, candidate_radius_m=None
        )
        pl = plants.merge(
            base[["gem_unit_id", "dist_nearest_m", "main_riv", "basin_id"]], on="gem_unit_id"
        )
        pairs = pair_plants(plants, gdw, a.window_km * 1000)
        pairs = pairs.merge(
            pl[
                [
                    "gem_unit_id",
                    "location_accuracy",
                    "capacity_mw",
                    "dist_nearest_m",
                    "main_riv",
                    "basin_id",
                ]
            ],
            on="gem_unit_id",
        )
        pairs["split"] = pairs["gem_unit_id"].map(half)
        rv = reaches.set_index("HYRIV_ID")["MAIN_RIV"]
        pairs["basin_match"] = pairs["basin_id"].astype("float64") == pairs["HYBAS_L12"].astype(
            "float64"
        )
        pairs["river_match"] = pairs["main_riv"].astype("float64") == pairs["HYRIV_ID"].map(
            rv
        ).astype("float64")
        pairs["country"] = iso
        per[iso] = {
            "plants": plants,
            "load": load,
            "pairs": pairs,
            "reaches": reaches,
            "basins": basins,
            "n_gdw": len(gdw),
        }

    allp = pd.concat([v["pairs"] for v in per.values()], ignore_index=True)
    exact = allp[allp["location_accuracy"].eq("exact")]
    summary: dict = {
        "window_km": a.window_km,
        "gdw_version": "GDW v1 delta (JRC, CC BY 4.0)",
        "min_pairs": MIN_PAIRS,
        "countries": {},
    }

    def limit_of(df: pd.DataFrame) -> float | None:
        try:
            return calibrate_max_distance(df["d_gem_gdw_m"].to_numpy())
        except AssociationError:
            return None

    cal = exact[exact["split"].eq("calibration")]
    limits = {
        "pooled": limit_of(cal),
        **{iso: limit_of(cal[cal["country"].eq(iso)]) for iso in per},
    }
    approx_radius = None
    ap_pairs = allp[~allp["location_accuracy"].eq("exact")]
    try:
        approx_radius = calibrate_max_distance(ap_pairs["d_gem_gdw_m"].to_numpy())
    except AssociationError:
        pass
    summary["limits_m"] = limits
    summary["approximate_radius_m"] = approx_radius
    summary["n_pairs"] = {
        "exact": {iso: int((exact["country"] == iso).sum()) for iso in per},
        "approximate": {iso: int((ap_pairs["country"] == iso).sum()) for iso in per},
        "calibration_exact": {iso: int((cal["country"] == iso).sum()) for iso in per},
        "verification_exact": {
            iso: int((exact[exact["split"].eq("verification")]["country"] == iso).sum())
            for iso in per
        },
    }
    lim = limits["pooled"]
    matrix = []
    for iso, v in per.items():
        plants = v["plants"]
        entry: dict = {
            "n_plants": len(plants),
            "n_gdw_barriers": v["n_gdw"],
            "plants_load": v["load"].model_dump(),
        }
        if lim is not None:
            sp = association_inputs(
                plants,
                v["reaches"],
                v["basins"],
                max_distance_m=lim,
                candidate_radius_m=approx_radius,
            )
            cls = plants.merge(sp, on="gem_unit_id")
            cls["association"] = classify(cls, lim).to_numpy()
            cov = coverage(cls, cls["association"], by="country")
            matrix.append(cov.rename(columns={"_class": "association"}))
            prs = v["pairs"].merge(
                cls[["gem_unit_id", "association", "n_basins_within_limit"]], on="gem_unit_id"
            )
            ex = prs[prs["location_accuracy"].eq("exact")]
            for part in ("calibration", "verification"):
                h = ex[ex["split"].eq(part)]
                rel = h[h["association"].eq(RELIABLE)]
                entry[part] = {
                    "n_pairs": len(h),
                    "share_within_limit": float((h["d_gem_gdw_m"] <= lim).mean())
                    if len(h)
                    else None,
                    "n_reliable": len(rel),
                    "false_pairing_basin": int((~rel["basin_match"]).sum()),
                    "false_pairing_rate": float((~rel["basin_match"]).mean()) if len(rel) else None,
                    "river_mismatch_rate": float((~rel["river_match"]).mean())
                    if len(rel)
                    else None,
                    "missed_correct": int(
                        ((h["association"] != RELIABLE) & h["basin_match"]).sum()
                    ),
                    "d_gem_gdw_m_quantiles": {
                        str(q): float(h["d_gem_gdw_m"].quantile(q)) for q in (0.5, 0.9, 0.95, 0.99)
                    }
                    if len(h)
                    else None,
                }
            per[iso]["pairs"] = prs
        summary["countries"][iso] = entry
    args_out: Path = a.out
    args_out.mkdir(parents=True, exist_ok=True)
    pd.concat([v["pairs"] for v in per.values()], ignore_index=True)[
        [
            "country",
            "gem_unit_id",
            "GDW_ID",
            "split",
            "location_accuracy",
            "capacity_mw",
            "d_gem_gdw_m",
            "dist_nearest_m",
            "basin_match",
            "river_match",
        ]
        + (["association"] if lim is not None else [])
    ].to_csv(args_out / "pairs.csv", index=False)
    if matrix:
        pd.concat(matrix).to_csv(args_out / "class_matrix.csv", index=False)
    (args_out / "summary.json").write_text(
        json.dumps(summary, indent=1, default=str), encoding="utf-8"
    )
    print(json.dumps(summary, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
