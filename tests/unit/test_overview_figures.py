"""Overview figures and tables (visual QC): built from small synthetic outputs, nothing recomputed."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import rasterio
import yaml
from rasterio.transform import from_origin

from geofrea.overview.figures import ALIGNED_PANELS, build_overview

ISO = "ZZZ"


def _cell_ids(n_rows=4, n_cols=5):
    row0, col0 = 1000, 2000
    return np.array(
        [(row0 + r) * 7200 + (col0 + c) for r in range(n_rows) for c in range(n_cols)],
        dtype=np.int64,
    )


def _write_aligned(base, skip=None):
    art = base / "outputs" / ISO / "grid_alignment" / "data"
    art.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    for stem, *_ in ALIGNED_PANELS:
        if stem == skip:
            continue
        data = rng.uniform(1, 10, (20, 30)).astype("float32")
        if stem == "land_cover":  # classes of the ESA product
            data = rng.choice([10, 30, 40, 80], size=(20, 30)).astype("float32")
        data[0, 0] = -9999.0
        with rasterio.open(
            art / f"{ISO}_{stem}_aligned.tif",
            "w",
            driver="GTiff",
            height=20,
            width=30,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=from_origin(10.0, 5.0, 0.01, 0.01),
            nodata=-9999.0,
        ) as dst:
            dst.write(data, 1)


def _write_climate(base):
    art = base / "outputs" / ISO / "climate_forcing" / "data"
    art.mkdir(parents=True, exist_ok=True)
    ids = _cell_ids()
    rng = np.random.default_rng(1)
    members = ["m0", "m_a_ssp126_2041_2070", "m_a_ssp370_2041_2070"]
    forcing = pd.concat(
        [
            pd.DataFrame(
                {
                    "cell_id": ids,
                    "member": m,
                    "delta_rsds": 1.0 + 0.01 * rng.random(len(ids)),
                    "dT": 2.0 * rng.random(len(ids)),
                    "delta_wind": 1.0 + 0.02 * rng.random(len(ids)),
                    "dT_isolated_native_cell": False,
                }
            )
            for m in members
        ]
    )
    forcing.to_parquet(art / "forcing__0p05.parquet", index=False)
    pd.DataFrame(
        {"cell_id": ids[:2], "member": "m_a_ssp370_2041_2070", "delta_wind": 3.0, "reason": "test"}
    ).to_parquet(art / "forcing_masked__0p05.parquet", index=False)
    grid = {"lat_resolution_deg": 1.0, "lon_resolution_deg": 1.25}
    (art / "members__0p05.yaml").write_text(
        yaml.safe_dump(
            {
                "members": [
                    {"member": "m0", "window": "1995-2014"},
                    {
                        "member": "m_a_ssp126_2041_2070",
                        "gcm": "GCM-A",
                        "ssp": "SSP1-2.6",
                        "window": "2041-2070",
                        "native_grid": grid,
                    },
                    {
                        "member": "m_a_ssp370_2041_2070",
                        "gcm": "GCM-A",
                        "ssp": "SSP3-7.0",
                        "window": "2041-2070",
                        "native_grid": grid,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    hazard = pd.concat(
        [
            pd.DataFrame(
                {
                    "cell_id": ids,
                    "member": m,
                    "tx35_days": 10 + 5 * rng.random(len(ids)),
                    "tx35_days_ref": 5.0,
                    "tx40_days": 1.0,
                    "tx40_days_ref": 0.5,
                    "rx5day_mm": 90 + rng.random(len(ids)),
                    "rx5day_mm_ref": 85.0,
                    "wet_p95_exceed_freq": 0.05,
                    "wet_days_per_year_ref": 100.0,
                    "gust_mean_annual_max_ms": 25.0,
                }
            )
            for m in members[1:]
        ]
    )
    context = base / "outputs" / ISO / "hazard_context" / "data"
    context.mkdir(parents=True, exist_ok=True)
    hazard.to_parquet(context / "hazard_context__0p05.parquet", index=False)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path))
    return tmp_path


def test_overview_writes_two_figures_and_a_table(data_dir):
    _write_aligned(data_dir)
    _write_climate(data_dir)
    result = build_overview(ISO, "all")
    assert [p.name for p in result.figures] == [
        f"{ISO}_F2a_aligned-layers_terrain-and-land__0p05.png",
        f"{ISO}_F2a_aligned-layers_distances__0p05.png",
        f"{ISO}_F2a_aligned-layers_resource__0p05.png",
        f"{ISO}_F2a_land-cover__0p05.png",
        f"{ISO}_F4_hazard-context__0p05.png",
    ]
    assert all(p.exists() and p.stat().st_size > 5000 for p in result.figures)
    text = result.table.read_text(encoding="utf-8")
    assert "Masked cell-members in total: 2" in text
    assert (
        "m_a_ssp370_2041_2070" in text
        and "m0" not in text.split("## Climate members")[1].split("Masked")[0]
    )


def test_a_missing_layer_is_shown_as_missing_not_hidden(data_dir):
    _write_aligned(data_dir, skip="slope")
    _write_climate(data_dir)
    result = build_overview(ISO, "all")
    text = result.table.read_text(encoding="utf-8")
    assert "| Slope (degrees) | missing |" in text


def test_eligibility_figure_is_added_when_f3_cell_tables_exist(data_dir):
    _write_aligned(data_dir)
    _write_climate(data_dir)
    art = data_dir / "outputs" / ISO / "land_eligibility" / "data"
    art.mkdir(parents=True)
    ids = _cell_ids()
    for tech in ("solar", "wind"):
        rows, cols = ids // 7200, ids % 7200
        pd.DataFrame(
            {
                "cell_id": ids,
                "row": rows,
                "col": cols,
                "cell_area_km2": 30.0,
                "eligible_area_km2": np.linspace(0, 30, len(ids)),
                **{f"excluded_area_km2_E{i}": 0.5 * i for i in range(1, 7)},
                "dominant_exclusion": ["E5"] * 10 + [None] * 5 + ["E3"] * 5,
            }
        ).to_parquet(art / f"cells_{tech}__central__0p05.parquet", index=False)
    pd.DataFrame({"cell_0p1deg_id": [0]}).to_parquet(
        art / "cells_0p1deg_solar__0p05.parquet", index=False
    )  # must be ignored
    result = build_overview(ISO, "all")
    names = [p.name for p in result.figures]
    assert f"{ISO}_F3_land-eligibility_solar_central__0p05.png" in names
    assert f"{ISO}_F3_land-eligibility_wind_central__0p05.png" in names
    assert f"{ISO}_F3_exclusion-contribution_central__0p05.png" in names


# --- COMMAND 75: the tables of the overview group by member without copying the table or turning the member ids into strings -----------------


@pytest.mark.parametrize("categorical", [True, False])
@pytest.mark.parametrize("skip", [None, "m0"])
def test_by_member_gives_the_groups_of_the_string_version_in_its_order(categorical, skip):
    from geofrea.overview.figures import _by_member

    rng = np.random.default_rng(75)
    ids = ["m_z_ssp370", "m0", "m_a_ssp126", "m_b_ssp126"]
    table = pd.DataFrame({"member": rng.choice(ids, 500), "value": rng.normal(size=500)})
    if categorical:
        table["member"] = pd.Categorical(table["member"], categories=ids)  # not in the order of the strings, with every id used
    reference = table.copy()
    reference["member"] = reference["member"].astype(str)
    if skip:
        reference = reference[reference["member"] != skip]
    want = [(m, g) for m, g in reference.groupby("member")]
    got = list(_by_member(table, skip=skip))
    assert [m for m, _ in got] == [m for m, _ in want]
    for (_, a), (_, b) in zip(got, want, strict=True):
        assert a["value"].tolist() == b["value"].tolist()  # the same rows in the same order
