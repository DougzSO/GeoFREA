"""L-267: is the condition behind `LOW_REFERENCE_WIND_BASELINE` present in the F4 v2 (ISIMIP3b) members? Read only.

    python scripts/audit/l267_wind_reference_check.py <out_dir>

The v1 flag (DEC-107, L-263) exists because the historical wind of one CMIP6 model over the Amazon was about 0.40 of the W5E5-anchored
one, which inflates its change factor. For F4 v2 this script measures, per country and model, (1) the 1995-2014 historical `sfcwind` mean
over the native cells of the acquired file, as a ratio to the median of the five models (the files are ISIMIP3b-BA, anchored on the same W5E5), and
(2) the distribution of `delta_wind` per member in `forcing*.parquet` and the share outside the diagnostic interval of the ensemble.
It writes `l267_reference_wind_by_model.csv` and `l267_delta_wind_by_member.csv` under `<out_dir>`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import paths as core_paths

MODELS = ["gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll"]
INTERVAL = (0.5, 1.5)


def reference_mean(data: Path, iso: str, model: str) -> float:
    files = sorted(
        (data / "raw" / "isimip3b" / "atmosphere" / iso / model / "historical" / "sfcwind").glob(
            "*.nc"
        )
    )
    if not files:
        raise FileNotFoundError(f"no historical sfcwind for {iso} {model}")
    total, count = 0.0, 0
    for path in files:
        with xr.open_dataset(path) as ds:
            da = ds["sfcwind"].sel(time=slice("1995-01-01", "2014-12-31"))
            if da.sizes["time"] == 0:
                continue
            total += float(da.astype("float64").sum(skipna=True))
            count += int(da.count())
    return total / count


def main(out: Path) -> None:
    data = core_paths.data_root()
    out.mkdir(parents=True, exist_ok=True)
    ref_rows, delta_rows = [], []
    for iso in ("BRA", "IND", "PRT"):
        means = {m: reference_mean(data, iso, m) for m in MODELS}
        median = float(np.median(list(means.values())))
        for model, value in means.items():
            ref_rows.append(
                {
                    "country": iso,
                    "model": model,
                    "sfcwind_1995_2014_mean_ms": value,
                    "ratio_to_five_model_median": value / median,
                }
            )
        root = data / "outputs_f4v2" / iso / "climate_forcing" / "data"
        for table, members_name in (
            ("forcing__0p05.parquet", "members__0p05.yaml"),
            (
                "forcing_sensitivity_2071_2100__0p05.parquet",
                "members_sensitivity_2071_2100__0p05.yaml",
            ),
        ):
            meta = {
                m["member"]: m
                for m in yaml.safe_load((root / members_name).read_text(encoding="utf-8"))[
                    "members"
                ]
            }
            frame = pd.read_parquet(root / table, columns=["member", "delta_wind"])
            for member, group in frame.groupby("member", sort=True):
                values = group["delta_wind"].to_numpy(dtype="float64")
                info = meta.get(member, {})
                delta_rows.append(
                    {
                        "country": iso,
                        "member": member,
                        "gcm": info.get("gcm"),
                        "ssp": info.get("ssp"),
                        "window": info.get("window"),
                        "n_cells": values.size,
                        "min": values.min(),
                        "p01": np.percentile(values, 1),
                        "median": np.median(values),
                        "p99": np.percentile(values, 99),
                        "max": values.max(),
                        "share_outside_0.5_1.5": float(
                            ((values < INTERVAL[0]) | (values > INTERVAL[1])).mean()
                        ),
                        "flags_in_members_yaml": ";".join(info.get("flags", [])),
                    }
                )
    pd.DataFrame(ref_rows).to_csv(out / "l267_reference_wind_by_model.csv", index=False)
    pd.DataFrame(delta_rows).to_csv(out / "l267_delta_wind_by_member.csv", index=False)
    print(pd.DataFrame(ref_rows).round(4).to_string(index=False))
    d = pd.DataFrame(delta_rows)
    print(
        d.sort_values("share_outside_0.5_1.5", ascending=False)
        .head(8)[["country", "member", "min", "max", "share_outside_0.5_1.5"]]
        .round(4)
        .to_string(index=False)
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
