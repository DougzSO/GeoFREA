"""Audit of the region source of H1 (OQ-130, DEC-117): GADM level 1 against the GEM `subnational_unit`, for BRA, PRT and IND.

    python scripts/data/audit_m1_regions.py <out_dir>

Read-only on GEM and GADM; writes only to `<out_dir>`: `gadm_provenance.json` (file hashes, CRS, feature counts, level-0 check against
`config/countries.yaml`), `region_audit_summary.csv`, `region_audit_plants.csv` (one row per plant, no GADM geometry), `region_audit_divergences.csv`
and `region_audit.txt`. The assignment is the operational one (`geofrea.fleet_risk.regions`): point in polygon on the GADM set as published,
exact coordinates only, nothing guessed for a point outside every polygon or on a boundary. The earlier audit (`region_audit_v1_mainland.csv`, which used the
`_1_mainland` files) is kept; the `mainland` variant is repeated here to explain any difference.

Eligibility (METHODOLOGY M-F7-14): at least 5 plants and at least 5% of the capacity of the population. The population is the plants with a `reliable`
association; where no limit is registered (PRT, IND) there are none, so the counts there are over the exact-coordinate plants, which do not depend on
the association (a proxy, not the population of H1). Brazil is also counted over its reliable plants at the registered limit.
"""

from __future__ import annotations

import hashlib
import json
import sys
import unicodedata
from pathlib import Path

import geopandas as gpd
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import paths as core_paths
from geofrea.fleet_risk.config import load_config
from geofrea.fleet_risk.inputs import CANONICAL_DIR, read_reaches_basins
from geofrea.fleet_risk.pipeline import classify_plants
from geofrea.fleet_risk.plants import load_hydro_plants, read_units
from geofrea.fleet_risk.regions import assign_regions, gadm_dir, read_region_polygons

MIN_PLANTS, MIN_SHARE = 5, 0.05
SUFFIXES = (".shp", ".dbf", ".shx", ".prj", ".cpg")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm(s: object) -> str:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    t = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return " ".join(t.replace("-", " ").split())


def eligible(df: pd.DataFrame, col: str) -> pd.DataFrame:
    d = df[df[col].notna()]
    g = d.groupby(col)["capacity_mw"].agg(n="size", capacity_mw="sum")
    g["share"] = g["capacity_mw"] / df["capacity_mw"].sum()  # share of the whole population, plants without a region included
    g["eligible"] = (g["n"] >= MIN_PLANTS) & (g["share"] >= MIN_SHARE)
    g["share_of_assigned"] = g["capacity_mw"] / d["capacity_mw"].sum()
    g["eligible_share_of_assigned"] = (g["n"] >= MIN_PLANTS) & (g["share_of_assigned"] >= MIN_SHARE)
    return g


def main(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cn = yaml.safe_load((REPO / "config" / "countries.yaml").read_text(encoding="utf-8"))
    cfg = load_config(REPO / "config" / "fleet_risk.yaml")
    raw = core_paths.fetched_raw("gem", "").parent
    units = read_units(raw / CANONICAL_DIR)
    prov, summ, plants_out, div_out, log = {}, [], [], [], []
    for iso in ("BRA", "PRT", "IND"):
        base = gadm_dir(iso, raw)
        prov[iso] = {
            "version": "GADM 4.1 (file names gadm41_*; as published, 'mainland' variants are derived in this project)",
            "level0_sha256_recorded": cn[iso]["gadm_level0_sha256"],
            "level0_sha256_actual": sha256(base / f"gadm41_{iso}_0.shp"),
        }
        prov[iso]["level0_matches_record"] = (
            prov[iso]["level0_sha256_recorded"] == prov[iso]["level0_sha256_actual"]
        )
        for lvl in (0, 1):
            g = gpd.read_file(base / f"gadm41_{iso}_{lvl}.shp", engine="pyogrio")
            prov[iso][f"level{lvl}"] = {
                "features": len(g),
                "crs": str(g.crs),
                "valid_geometries": int(g.geometry.is_valid.sum()),
                "files_sha256": {
                    f"gadm41_{iso}_{lvl}{s}": sha256(base / f"gadm41_{iso}_{lvl}{s}")
                    for s in SUFFIXES
                    if (base / f"gadm41_{iso}_{lvl}{s}").is_file()
                },
            }
        poly = read_region_polygons(iso, raw, 1, cn[iso]["gadm_level0_sha256"])
        main_shp = raw / "gadm" / iso / f"gadm41_{iso}_1_mainland.shp"
        poly_main = gpd.read_file(main_shp, engine="pyogrio").rename(
            columns={"NAME_1": "region", "GID_1": "region_gid"}
        )
        prov[iso]["level1_mainland_sha256_shp"] = sha256(main_shp)
        pl, _ = load_hydro_plants(units, iso, cn[iso]["gem_country_name"])
        a = assign_regions(pl, poly)
        am = assign_regions(pl, poly_main)
        a["region_mainland"] = am["region"]
        a["exact"] = a["location_accuracy"].astype(str).str.lower().eq("exact")
        a["gem_eq_gadm"] = [norm(x) == norm(y) for x, y in zip(a["region_gem"], a["region"], strict=True)]
        ex = a[a["exact"]]
        log.append(f"== {iso}: plants {len(pl)}, exact {len(ex)}, GADM level-1 units {len(poly)}")
        log.append(f"   region_status of the exact plants: {ex['region_status'].value_counts().to_dict()}")
        for _, r in ex[ex["region_status"] != "assigned"].iterrows():
            log.append(
                f"   not assigned: {r['plant_name']} ({r['capacity_mw']:.0f} MW, {r['lat']:.4f}, {r['lon']:.4f}), GEM label {r['region_gem']!r}, status {r['region_status']}"
            )
        sets = {"gadm_published": (ex, "region"), "gadm_mainland": (ex, "region_mainland"), "gem_label": (ex, "region_gem")}
        pop = {"exact_plants": ex}
        if iso in cfg.max_distance_m:
            rch, bas = read_reaches_basins(iso, pl, raw, cfg.hydrosheds_region.get(iso))
            cls = classify_plants(pl, rch, bas, max_distance_m=cfg.max_distance_m[iso], candidate_radius_m=None)
            a = a.merge(cls[["gem_unit_id", "association"]], on="gem_unit_id", how="left")
            pop["reliable_at_registered_limit"] = a[a["association"].eq("reliable")]
        else:
            a["association"] = "no_limit_registered"
        for pname, d in pop.items():
            for sname, (_, col) in sets.items():
                e = eligible(d, col)
                unassigned = d[d[col].isna()]
                summ.append(
                    {
                        "country": iso,
                        "population": pname,
                        "region_source": sname,
                        "plants": len(d),
                        "capacity_mw": float(d["capacity_mw"].sum()),
                        "regions_with_plants": len(e),
                        "regions_eligible": int(e["eligible"].sum()),
                        "eligible_list": "; ".join(sorted(e.index[e["eligible"]])),
                        "regions_eligible_share_of_assigned_capacity": int(e["eligible_share_of_assigned"].sum()),
                        "eligible_list_share_of_assigned_capacity": "; ".join(sorted(e.index[e["eligible_share_of_assigned"]])),
                        "plants_without_region": len(unassigned),
                        "capacity_without_region_mw": float(unassigned["capacity_mw"].sum()),
                        "capacity_share_without_region": float(unassigned["capacity_mw"].sum() / d["capacity_mw"].sum()),
                    }
                )
        plants_out.append(
            a[
                ["country", "gem_unit_id", "plant_name", "capacity_mw", "lat", "lon", "location_accuracy",
                 "region_gem", "region", "region_gid", "region_status", "region_mainland", "association"]
            ]
        )
        dv = ex[(ex["region_status"] == "assigned") & ~ex["gem_eq_gadm"]].copy()
        dv["gem_label_empty"] = dv["region_gem"].isna()
        div_out.append(
            dv[["country", "gem_unit_id", "plant_name", "capacity_mw", "lat", "lon", "region_gem", "region", "gem_label_empty"]]
        )
        log.append(
            f"   GEM label disagrees with the containing GADM unit (accent and case ignored): {int((~dv['gem_label_empty']).sum())} plants with a GEM label, "
            f"{int(dv['gem_label_empty'].sum())} with no GEM label"
        )
        mm = ex[(ex["region"] != ex["region_mainland"]) & ~(ex["region"].isna() & ex["region_mainland"].isna())]
        log.append(f"   published against mainland file: {len(mm)} exact plants differ")
    s = pd.DataFrame(summ)
    s.to_csv(out_dir / "region_audit_summary.csv", index=False)
    pd.concat(plants_out).to_csv(out_dir / "region_audit_plants.csv", index=False)
    pd.concat(div_out).to_csv(out_dir / "region_audit_divergences.csv", index=False)
    (out_dir / "gadm_provenance.json").write_text(json.dumps(prov, indent=1), encoding="utf-8")
    log.append("\n" + s.to_string(index=False))
    (out_dir / "region_audit.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
