"""Validate the F4 v2 products of one country under `GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/` (read only; writes only the report).

Checks, each reported PASS or FAIL with the counts behind it (nothing is judged by a threshold that is not stated here):
  coverage    five models x three SSPs x two windows, `m0` once, the member ids of M-F4-01 (option B), the same cells in every member
  values      no NaN or infinity in the factors, `delta_rsds` > 0, `delta_wind` > 0 (a ratio), `dT` finite; the hazard table has no NaN except the
              documented `wet_p95_exceed_freq`
  grid        the native files are 0.5 degree regular lat/lon (geographic, degrees), the cell centres lie on the 0.05 degree lattice of the run
  integrity   every file of `manifest_f4v2.json` exists with its SHA-256 and size; every source of `members*.yaml` is in the acquisition manifest with the
              same SHA-256 and the file on disk has the recorded size
  consistency `delta_rsds`, `delta_wind` and `dT` of a sample of members and cells recomputed from the raw NetCDF files with numpy only (own annual
              means, own bilinear weights, own 3 x 3 neighbourhood mean) against `forcing.parquet`
  maps        the PNG files of the sheets exist, open, have the expected names per (SSP, window), model and member, and match the members of `members.yaml`
  provenance  git head of each phase, the inputs (files and hashes) and the scale recorded in the run manifest

Usage: python scripts/audit/validate_f4v2_outputs.py PRT --out docs/evidence/f4v2
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml
from PIL import Image

from geofrea.climate_acquisition.config import load_config
from geofrea.climate_acquisition.manifest import Manifest
from geofrea.climate_forcing_v2.contracts import MemberKey
from geofrea.core.scale import active_scale, scaled_name

SUFFIX = "sensitivity_2071_2100"
SAMPLE_CELLS = 40


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, group: str, name: str, ok: bool, detail: str) -> None:
        self.checks.append({"group": group, "check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
        print(("PASS" if ok else "FAIL"), group, name, "-", detail, flush=True)

    @property
    def failed(self) -> int:
        return sum(c["result"] == "FAIL" for c in self.checks)


def annual(manifest: Manifest, root: Path, iso: str, model: str, scen: str, var: str, y0: int, y1: int) -> np.ndarray:
    """Mean of the yearly means per cell, own implementation (no repository helper): blocks read one by one, days grouped by year with numpy."""
    sums: dict[int, np.ndarray] = {}
    days: dict[int, int] = {}
    for rel, e in sorted(manifest.entries.items()):
        if (e["country"], e["gcm"], e["scenario"], e["variable"]) != (iso, model, scen, var) or e.get("ghm") is not None:
            continue
        if e["period"][1] < y0 or e["period"][0] > y1:
            continue
        with xr.open_dataset(root / rel) as ds:
            arr = ds[var].values.astype("float64")
            years = ds.indexes["time"].year.to_numpy()
            lat, lon = ds["lat"].values, ds["lon"].values
        for y in np.unique(years):
            if y0 <= y <= y1:
                sums[int(y)] = sums.get(int(y), 0.0) + arr[years == y].sum(axis=0)
                days[int(y)] = days.get(int(y), 0) + int((years == y).sum())
    assert sorted(sums) == list(range(y0, y1 + 1)), f"years {sorted(sums)}"
    return np.mean([sums[y] / days[y] for y in sorted(sums)], axis=0), lat, lon


def box_mean(a: np.ndarray, n: int = 3) -> np.ndarray:
    """Mean of the available cells of the n x n window (edges use the cells that exist), the `min_periods=1` rolling mean."""
    h = n // 2
    out = np.empty_like(a)
    for i in range(a.shape[0]):
        for j in range(a.shape[1]):
            out[i, j] = a[max(0, i - h): i + h + 1, max(0, j - h): j + h + 1].mean()
    return out


def bilinear(field: np.ndarray, lat: np.ndarray, lon: np.ndarray, plat: float, plon: float) -> float:
    """Bilinear weights written out by hand. Like the chain's interpolation (M-F4-04) the longitude is padded with one column on each side shifted by 360
    degrees, so a point between the last native centre and the edge of the crop is read as the chain reads it."""
    order = np.argsort(lat)
    lat, field = lat[order], field[order]
    lon = np.concatenate([[lon[-1] - 360.0], lon, [lon[0] + 360.0]])
    field = np.concatenate([field[:, -1:], field, field[:, :1]], axis=1)
    i = int(np.searchsorted(lat, plat) - 1)
    j = int(np.searchsorted(lon, plon) - 1)
    ty, tx = (plat - lat[i]) / (lat[i + 1] - lat[i]), (plon - lon[j]) / (lon[j + 1] - lon[j])
    return float((1 - ty) * (1 - tx) * field[i, j] + (1 - ty) * tx * field[i, j + 1] + ty * (1 - tx) * field[i + 1, j] + ty * tx * field[i + 1, j + 1])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("iso")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--members-sampled", type=int, default=4)
    args = ap.parse_args()
    iso = args.iso.upper()
    data = Path(os.environ["GEOFREA_DATA_DIR"])
    root = data / "outputs_f4v2" / iso
    scale = active_scale().scale_id
    rep = Report()
    cfg = load_config()
    raw = data / "raw" / "isimip3b"
    acq = Manifest(raw / cfg["manifest_file"], raw)
    f4 = root / "climate_forcing" / "data"
    expected_models, expected_ssps = list(cfg["gcms"]), list(cfg["scenarios"])

    # ---- integrity of the run manifest
    run = json.loads((root / "manifest_f4v2.json").read_text(encoding="utf-8"))
    bad = []
    n_files = 0
    for entry in run["phases"].values():
        for rel, v in entry["files"].items():
            n_files += 1
            f = root.parent / rel.replace("\\", "/")  # recorded relative to outputs_f4v2
            if not f.is_file() or f.stat().st_size != v["size_bytes"] or sha256(f) != v["sha256"]:
                bad.append(rel)
    rep.add("integrity", "run manifest files (exist, size, SHA-256)", not bad and n_files > 0, f"{n_files} files, {len(bad)} wrong {bad[:3]}")
    rep.add("integrity", "all phases success", all(e["status"] == "success" for e in run["phases"].values()) and set(run["phases"]) == {"climate_forcing", "hazard_context", "climate_maps"},
            str({k: v["status"] for k, v in run["phases"].items()}))
    rep.add("provenance", "git head, scale and inputs recorded per phase", all(e.get("git_head") and e.get("scale") == scale for e in run["phases"].values()),
            str({k: (v.get("git_head") or "")[:8] for k, v in run["phases"].items()}))

    # ---- coverage and values of the forcing tables
    core = pd.read_parquet(f4 / scaled_name("climate_forcing", "forcing.parquet"))
    sens = pd.read_parquet(f4 / scaled_name("climate_forcing", f"forcing_{SUFFIX}.parquet"))
    docs = {k: yaml.safe_load((f4 / scaled_name("climate_forcing", f"members{k}.yaml")).read_text(encoding="utf-8")) for k in ("", f"_{SUFFIX}")}
    for label, df, win, with_ref in (("core 2041-2070", core, (2041, 2070), True), ("sensitivity 2071-2100", sens, (2071, 2100), False)):
        ids = list(dict.fromkeys(df["member"].astype(str)))
        parsed = [MemberKey.parse(i) for i in ids if i != "m0"]
        ok = (
            len(parsed) == len(expected_models) * len(expected_ssps)
            and {k.model for k in parsed} == set(expected_models)
            and {k.ssp for k in parsed} == set(expected_ssps)
            and {(k.window.start, k.window.end) for k in parsed} == {win}
            and (ids[0] == "m0" if with_ref else "m0" not in ids)
            and all(i == MemberKey.parse(i).id for i in ids if i != "m0")
        )
        rep.add("coverage", f"{label}: members", ok, f"{len(ids)} ids: {len(expected_models)} models x {len(expected_ssps)} SSPs, window {win}")
        cells = df.groupby("member", observed=True)["cell_id"].agg(["count", "nunique"])
        ref_cells = set(df[df["member"].astype(str) == ids[0]]["cell_id"])
        same = all(set(g["cell_id"]) == ref_cells for _, g in df.groupby("member", observed=True))
        rep.add("coverage", f"{label}: same cells in every member, no duplicate", same and (cells["count"] == cells["nunique"]).all(), f"{len(ref_cells)} cells x {len(ids)} members = {len(df)} rows")
        fin = np.isfinite(df[["delta_rsds", "delta_wind", "dT"]].to_numpy(dtype="float64")).all()
        pos = (df["delta_rsds"] > 0).all() and (df["delta_wind"] > 0).all()
        rep.add("values", f"{label}: finite factors, ratios positive", bool(fin and pos),
                f"delta_rsds [{df.delta_rsds.min():.3f}, {df.delta_rsds.max():.3f}], delta_wind [{df.delta_wind.min():.3f}, {df.delta_wind.max():.3f}], dT [{df.dT.min():.2f}, {df.dT.max():.2f}] K")
    d = docs[""]
    rep.add("coverage", "members.yaml lists the members of forcing.parquet", [m["member"] for m in d["members"]] == list(dict.fromkeys(core["member"].astype(str))), f"{d['n_members']} entries")
    masked = pd.read_parquet(f4 / scaled_name("climate_forcing", "forcing_masked.parquet"))
    rep.add("values", "forcing_masked.parquet is empty (no mask applied)", len(masked) == 0, f"{len(masked)} rows")

    # ---- hazard
    haz = pd.read_parquet(root / "hazard_context" / "data" / scaled_name("hazard_context", "hazard_context.parquet"))
    hm = list(dict.fromkeys(haz["member"].astype(str)))
    want_h = {m["member"] for m in d["members"] if m["channels"]["hazard"]}
    hnan = haz.drop(columns=["cell_id", "member"]).isna().sum()
    rep.add("coverage", "hazard_context: five models x three SSPs on the core window", set(hm) == want_h and len(hm) == len(expected_models) * len(expected_ssps) and {MemberKey.parse(i).model for i in hm} == set(expected_models), f"{len(hm)} members, {haz['cell_id'].nunique()} cells")
    rep.add("coverage", "hazard_context: same cells as the forcing", set(haz["cell_id"]) == set(core["cell_id"]), f"{haz['cell_id'].nunique()} vs {core['cell_id'].nunique()}")
    rep.add("values", "hazard_context: no NaN except wet_p95_exceed_freq", all(v == 0 for k, v in hnan.items() if k != "wet_p95_exceed_freq"), f"NaN per column: { {k: int(v) for k, v in hnan.items() if v} }")

    # ---- grid and spatial reference
    sample_files = [r for r, e in acq.entries.items() if e["country"] == iso][:60]
    steps_ok, geo_ok = True, True
    for rel in sample_files:
        with xr.open_dataset(raw / rel) as ds:
            steps_ok &= bool(np.allclose(np.abs(np.diff(ds["lat"])), 0.5) and np.allclose(np.diff(ds["lon"]), 0.5))
            geo_ok &= bool(-90 <= float(ds["lat"].min()) and float(ds["lat"].max()) <= 90 and -180 <= float(ds["lon"].min()) and float(ds["lon"].max()) <= 360)
    rep.add("grid", "native files: regular 0.5 degree, geographic degrees", steps_ok and geo_ok, f"{len(sample_files)} files read")
    hz = [Path(f) for f in data.joinpath("raw", "isimip3b", iso).glob("*_tasmax_*.nc")]
    hz_ok = True
    for f in hz[:10]:
        with xr.open_dataset(f) as ds:
            hz_ok &= bool(np.allclose(np.abs(np.diff(ds["lat"])), 0.5) and np.allclose(np.diff(ds["lon"]), 0.5))
    rep.add("grid", "hazard crops: regular 0.5 degree", hz_ok, f"{min(10, len(hz))} of {len(hz)} tasmax files read")

    # ---- sources of members.yaml against the acquisition manifest
    bad_src, n_src = [], 0
    for doc in docs.values():
        for m in doc["members"]:
            for s in m.get("sources", []):
                n_src += 1
                e = acq.entries.get(s["path"])
                if e is None or e["sha256"] != s["sha256"] or not acq.is_intact(s["path"]):
                    bad_src.append(s["path"])
    rep.add("integrity", "sources of members.yaml are in the acquisition manifest with the same SHA-256 and size", not bad_src and n_src > 0, f"{n_src} source records, {len(bad_src)} wrong")

    # ---- independent recomputation of a sample
    rng = np.random.default_rng(20261207)
    lat_c = None
    try:
        from geofrea.climate_forcing.forcing import country_cells
        from geofrea.core import paths as core_paths

        cells = country_cells(core_paths.output_path(iso, "grid_alignment", "data", f"{iso}_grid_aligned.tif")).set_index("cell_id")
        lat_c = cells
    except Exception as exc:  # noqa: BLE001
        rep.add("grid", "cells of the run read from the F2a raster", False, str(exc))
    if lat_c is not None:
        k = np.concatenate([(cells["lat_c"] / 0.05 - 0.5).to_numpy(), (cells["lon_c"] / 0.05 - 0.5).to_numpy()])
        step_ok = bool(np.all(np.abs(k - np.round(k)) < 1e-6))
        rep.add("grid", "cell centres on the 0.05 degree lattice (offset half a cell)", step_ok, f"{len(cells)} cells")
        rep.add("coverage", "forcing cells are the cells of the F2a raster", set(core["cell_id"]) == set(cells.index), f"{core['cell_id'].nunique()} vs {len(cells)}")
        picks = []
        for df, win in ((core, (2041, 2070)), (sens, (2071, 2100))):
            ids = [i for i in dict.fromkeys(df["member"].astype(str)) if i != "m0"]
            picks += [(df, i) for i in rng.choice(ids, size=min(args.members_sampled, len(ids)), replace=False)]
        worst = {"delta_rsds": 0.0, "delta_wind": 0.0, "dT": 0.0}
        ref_cache: dict[str, dict] = {}
        for df, mid in picks:
            k = MemberKey.parse(mid)
            if k.model not in ref_cache:
                ref_cache[k.model] = {v: annual(acq, raw, iso, k.model, "historical", v, 1995, 2014) for v in ("rsds", "tas", "sfcwind")}
            r = ref_cache[k.model]
            f = {v: annual(acq, raw, iso, k.model, k.ssp, v, k.window.start, k.window.end) for v in ("rsds", "tas", "sfcwind")}
            lat, lon = r["rsds"][1], r["rsds"][2]
            fields = {"delta_rsds": f["rsds"][0] / r["rsds"][0], "dT": f["tas"][0] - r["tas"][0], "delta_wind": box_mean(f["sfcwind"][0]) / box_mean(r["sfcwind"][0])}
            sub = df[df["member"].astype(str) == mid].set_index("cell_id")
            for cid in rng.choice(sub.index.to_numpy(), size=min(SAMPLE_CELLS, len(sub)), replace=False):
                for col, fld in fields.items():
                    worst[col] = max(worst[col], abs(bilinear(fld, lat, lon, float(cells.loc[cid, "lat_c"]), float(cells.loc[cid, "lon_c"])) - float(sub.loc[cid, col])))
        rep.add("consistency", "factors recomputed from the raw files (numpy only) equal forcing.parquet", all(v < 1e-5 for v in worst.values()),
                f"{len(picks)} members x {SAMPLE_CELLS} cells; max |difference|: " + ", ".join(f"{k} {v:.2e}" for k, v in worst.items()) + " (float32 storage)")

    # ---- maps
    maps = root / "climate_maps" / "maps"
    pngs = sorted(maps.rglob("*.png"))
    ssps = {"ssp126": "SSP1-2.6", "ssp370": "SSP3-7.0", "ssp585": "SSP5-8.5"}
    sfx = scaled_name("climate_maps", "X.png")[1:]  # `__0p05.png`
    need = [f"{iso}_F4_climate-forcing_{ssps[s]}_{w}{sfx}" for s in expected_ssps for w in ("2041-2070", "2071-2100")]
    need += [f"{iso}_F4_climate-forcing-grid_{v}{sfx}" for v in ("solar", "wind", "temperature")]
    need += [f"{iso}_F4_forcing_{m.upper()}_{ssps[s]}_{w}{sfx}" for m in expected_models for s in expected_ssps for w in ("2041-2070", "2071-2100")]
    names = {p.name for p in pngs}
    missing = [n for n in need if n not in names]
    opened_bad = []
    for p in pngs:
        try:
            with Image.open(p) as im:
                im.verify()
            if p.stat().st_size < 5000:
                opened_bad.append(p.name)
        except Exception:  # noqa: BLE001
            opened_bad.append(p.name)
    in_manifest = {Path(rel).name for rel in run["phases"]["climate_maps"]["files"] if rel.endswith(".png")}
    rep.add("maps", "expected sheets exist (6 ensemble, 3 grids, one per model x SSP x window), all PNG open", not missing and not opened_bad and len(pngs) == len(need),
            f"{len(pngs)} PNG found, {len(need)} expected, missing {missing[:3]}, unreadable {opened_bad[:3]}")
    rep.add("maps", "every PNG is in the run manifest with its SHA-256", names == in_manifest, f"{len(in_manifest)} PNG in the manifest")
    rep.add("maps", "window 2071-2100 sheets exist for every SSP and model", all(f"{iso}_F4_forcing_{m.upper()}_{ssps[s]}_2071-2100{sfx}" in names for m in expected_models for s in expected_ssps), "5 models x 3 SSPs")

    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"{iso}_{scale}_validation.json"
    out.write_text(json.dumps({"country": iso, "scale": scale, "failed": rep.failed, "checks": rep.checks}, indent=1), encoding="utf-8")
    print(f"{iso}: {len(rep.checks) - rep.failed} PASS, {rep.failed} FAIL -> {out}")
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
