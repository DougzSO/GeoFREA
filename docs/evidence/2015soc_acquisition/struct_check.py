import json, sys, collections
from pathlib import Path
import xarray as xr
root = Path("D:/Douglas/DOUTORADO/GeoFREA_data/raw/isimip3b")
plan = json.loads((root/"isimip3b_v2_2015soc_plan.json").read_text(encoding="utf-8"))
items = [i for i in plan["items"] if i["status"]=="download" or True]
bad=[]; rows=[]; cnt=collections.Counter()
for it in items:
    p = root/it["rel_path"]
    if not p.is_file(): bad.append((it["rel_path"],"missing")); continue
    with xr.open_dataset(p) as ds:
        var = it["variable"] if it.get("variable") in ds.data_vars else list(ds.data_vars)[0]
        t = ds["time"]; n=t.size
        y0=int(t.dt.year.min()); y1=int(t.dt.year.max())
        b = it["bbox"]
        lat=ds["lat"].values; lon=ds["lon"].values
        v = ds[var]
        sample = v.isel(time=[0, n//2, n-1]).values
        allnan = bool((~(sample==sample)).all())
        ok = n==1980 and y0==1850 and y1==2014 and lon.min()>=b[0]-1e-6 and lon.max()<=b[1]+1e-6 and lat.min()>=b[2]-1e-6 and lat.max()<=b[3]+1e-6 and not allnan
        if not ok: bad.append((it["rel_path"],dict(n=n,y0=y0,y1=y1,allnan=allnan,lon=[float(lon.min()),float(lon.max())],lat=[float(lat.min()),float(lat.max())],bbox=b)))
        cnt[(it["country"],it.get("model") or it["rel_path"].split("/")[2],var)]+=1
print("checked",len(items),"bad",len(bad)); print(json.dumps(bad[:5],indent=1))
print(sorted({k[0] for k in cnt}),sorted({k[1] for k in cnt}),sorted({k[2] for k in cnt}))
