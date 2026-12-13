"""Local, read-only checks of the 135 future 2015soc `dis` products (no independent reference: this is NOT value equivalence)."""
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import xarray as xr

data, out = Path(sys.argv[1]) / "raw" / "isimip3b", Path(sys.argv[2])
plan = json.loads((data / "isimip3b_v2_plan.json").read_text(encoding="utf-8"))
man = json.loads((data / "isimip3b_v2_manifest.json").read_text(encoding="utf-8"))["entries"]
items = [i for i in plan["items"] if i["variable"] == "dis" and i["soc"] == "2015soc"]
fut = sorted((i for i in items if i["scenario"] != "historical"), key=lambda i: i["rel_path"])
hplan = json.loads((data / "isimip3b_v2_2015soc_plan.json").read_text(encoding="utf-8"))["items"]
hist = {(i["ghm"], i["gcm"], i["country"]): i for i in hplan if i["variable"] == "dis" and i["scenario"] == "historical"}
assert len(fut) == 135 and len(hist) == 45, (len(fut), len(hist))
def mask_of(it):
    with xr.open_dataset(data / it["rel_path"], decode_times=False) as d:
        return d["lat"].values, d["lon"].values, np.isnan(d["dis"].isel(time=0).values)
rows = []
for it in fut:
    p = data / it["rel_path"]
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    hlat, hlon, hmask = mask_of(hist[(it["ghm"], it["gcm"], it["country"])])
    with xr.open_dataset(p, decode_times=False) as d:
        v, t = d["dis"], d["time"]
        lat, lon = d["lat"].values, d["lon"].values
        units_t, cal = t.attrs.get("units", ""), t.attrs.get("calendar", "")
        dec = xr.decode_cf(d[["time"]], use_cftime=True)["time"].values
        months = [x.year * 12 + x.month - 1 for x in dec]
        mask0 = np.isnan(v.isel(time=0).values)
        mn, mx, inf, drift = np.inf, -np.inf, 0, 0
        for s in range(0, t.size, 120):
            a = v.isel(time=slice(s, s + 120)).values
            nan = np.isnan(a)
            drift += int((nan != mask0).sum())
            inf += int(np.isinf(a).sum())
            if (~nan).any():
                mn, mx = min(mn, float(a[~nan].min())), max(mx, float(a[~nan].max()))
        b = it["bbox"]
        r = {
            "product": it["rel_path"], "ghm": it["ghm"], "gcm": it["gcm"], "scenario": it["scenario"], "country": it["country"],
            "sha256": h.hexdigest(), "sha256_equals_manifest": h.hexdigest() == man[it["rel_path"]]["sha256"],
            "dims": "x".join(v.dims), "shape": "x".join(map(str, v.shape)), "dtype": str(v.dtype), "units": v.attrs.get("units"),
            "fill_value": v.encoding.get("_FillValue"), "missing_value": v.encoding.get("missing_value"),
            "calendar": cal, "time_units": units_t, "n_time": t.size, "first": f"{dec[0].year}-{dec[0].month:02d}",
            "last": f"{dec[-1].year}-{dec[-1].month:02d}", "months_contiguous": bool(np.all(np.diff(months) == 1)),
            "grid_step_0p5": bool(np.allclose(np.abs(np.diff(lat)), 0.5) and np.allclose(np.abs(np.diff(lon)), 0.5)),
            "inside_bbox": bool(lon.min() >= b[0] - 1e-6 and lon.max() <= b[1] + 1e-6 and lat.min() >= b[2] - 1e-6 and lat.max() <= b[3] + 1e-6),
            "same_grid_as_historical": bool(np.array_equal(lat, hlat) and np.array_equal(lon, hlon)),
            "nan_mask_equals_historical": bool(hmask.shape == mask0.shape and np.array_equal(hmask, mask0)),
            "nan_mask_changes_in_time": drift, "n_inf": inf, "n_values": int(v.size), "n_nan": int(mask0.sum()) * t.size, "min": mn, "max": mx,
        }
    rows.append(r)
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
from collections import Counter

for k in ("sha256_equals_manifest","dims","dtype","units","fill_value","missing_value","calendar","n_time","first","last","months_contiguous","grid_step_0p5","inside_bbox","same_grid_as_historical","nan_mask_equals_historical","nan_mask_changes_in_time","n_inf"):
    print(k, dict(Counter(str(r[k]) for r in rows)))
print("values", sum(r["n_values"] for r in rows), "min", min(r["min"] for r in rows), "max", max(r["max"] for r in rows))
