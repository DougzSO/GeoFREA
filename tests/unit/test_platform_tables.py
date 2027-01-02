"""V3-05: guarded reading of the official round, world metric, tables, parameters and the export (synthetic data only)."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from geofrea_platform.bundle import validate_bundle
from geofrea_platform.contract import MetricRow, agreement_class
from geofrea_platform.export import export
from geofrea_platform.parameters import PARAMETER_KEYS, ranges_from_scenarios
from geofrea_platform.source import RoundSource, SourceError
from geofrea_platform.tables import SPECS, cell, frame_to_table
from geofrea_platform.world import coverage_share, metric_rows

ROUND = "20990101T000000Z-aaaaaaaa"
ISO = "ZZZ"


# ---- classes at the limits of the rule of two thirds (D1, U-09) --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("neg", "expected"),
    [
        (15, "loss_all"),
        (14, "loss_most"),
        (10, "loss_most"),
        (9, "mixed"),
    ],
)
def test_class_on_the_negative_side(neg: int, expected: str) -> None:
    assert agreement_class(neg / 15, (15 - neg) / 15) == expected


@pytest.mark.parametrize(
    ("pos", "expected"),
    [
        (15, "gain_all"),
        (14, "gain_most"),
        (10, "gain_most"),
        (9, "mixed"),
    ],
)
def test_class_on_the_positive_side(pos: int, expected: str) -> None:
    assert agreement_class((15 - pos) / 15, pos / 15) == expected


def test_class_with_fewer_members_and_with_zeros() -> None:
    assert (
        agreement_class(2 / 3, 1 / 3) == "loss_most"
    )  # 10 of 15 is 2/3 of 15, and 2 of 3 members too
    assert agreement_class(1 / 3, 1 / 3) == "mixed"  # a third of the members at zero
    assert agreement_class(0.0, 0.0) == "mixed"


def test_metric_row_with_null_is_not_evaluable() -> None:
    row = MetricRow.model_validate(
        {
            "status": "not_evaluable",
            "value": None,
            "n_members_found": None,
            "n_members_expected": None,
            "share_negative": None,
            "share_positive": None,
            "worst_case": None,
            "coverage_share": None,
            "class": "not_evaluable",
        }
    )
    assert row.class_ == "not_evaluable"


# ---- a small world built from the row models of the phases -------------------------------------------------------------------------


def _members() -> pd.DataFrame:
    def row(tech: str, neg: float, pos: float, found: int = 15) -> dict:
        return {
            "country": ISO,
            "technology": tech,
            "scenario": "F0",
            "row_kind": "ensemble",
            "e_ref_mwh_yr": 1000.0,
            "delta_e_relative": -0.05,
            "n_members_found": float(found),
            "n_members_expected": 15.0,
            "share_negative": neg,
            "share_positive": pos,
            "delta_e_worst_mwh_yr": -250.0,
            "n_units": 3,
            "capacity_mw": 10.0,
        }

    return pd.DataFrame(
        [
            row("solar", 10 / 15, 5 / 15),
            row("wind", 1.0, 0.0),
            row("solar_wind", 9 / 15, 6 / 15),
            {**row("solar", 0.5, 0.5), "row_kind": "member"},
        ]
    )


def _coverage() -> pd.DataFrame:
    rows = []
    for tech, inc, total in (("solar", 6.0, 10.0), ("wind", 3.0, 30.0)):
        rows.append(
            {
                "technology": tech,
                "scenario": "F0",
                "coverage_class": "included",
                "capacity_mw": inc,
                "capacity_total_mw": total,
            }
        )
        rows.append(
            {
                "technology": tech,
                "scenario": "F0",
                "coverage_class": "no_region",
                "capacity_mw": total - inc,
                "capacity_total_mw": total,
            }
        )
    return pd.DataFrame(rows)


def _country(statuses: dict[str, str]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"technology": t, "scenario": "F0", "status": s} for t, s in statuses.items()]
    )


def test_metric_rows_values_and_classes() -> None:
    rows = metric_rows(
        _members(),
        _coverage(),
        _country({"solar": "evaluable", "wind": "evaluable", "solar_wind": "evaluable"}),
    )
    assert rows["solar"].class_ == "loss_most"
    assert rows["wind"].class_ == "loss_all"
    assert rows["solar_wind"].class_ == "mixed"
    assert rows["solar"].worst_case == pytest.approx(-0.25)
    assert rows["solar"].coverage_share == pytest.approx(0.6)


def test_coverage_of_solar_wind_sums_capacity() -> None:
    assert coverage_share(_coverage(), ("solar", "wind")) == pytest.approx(
        (6.0 + 3.0) / (10.0 + 30.0)
    )
    assert coverage_share(_coverage(), ("hydro",)) is None


def test_not_evaluable_and_missing_row() -> None:
    rows = metric_rows(
        _members(),
        _coverage(),
        _country({"solar": "not_evaluable", "wind": "evaluable", "solar_wind": "evaluable"}),
    )
    assert rows["solar"].status == "not_evaluable"
    assert rows["solar"].value is None
    only_solar = _members()[lambda d: d["technology"] == "solar"]
    assert (
        metric_rows(only_solar, _coverage(), _country({"wind": "evaluable"}))["wind"].status
        == "not_evaluable"
    )


def test_fewer_members_found_keep_a_whole_count() -> None:
    members = _members()
    members.loc[0, ["n_members_found", "share_negative", "share_positive"]] = [12.0, 0.75, 0.25]
    rows = metric_rows(
        members,
        _coverage(),
        _country({"solar": "evaluable", "wind": "evaluable", "solar_wind": "evaluable"}),
    )
    assert rows["solar"].n_members_found == 12
    assert rows["solar"].class_ == "loss_most"


# ---- tables -----------------------------------------------------------------------------------------------------------------------


def test_cell_keeps_values_and_nulls() -> None:
    import numpy as np

    assert cell(float("nan")) is None
    assert cell(None) is None
    assert cell(np.float64(0.1 + 0.2)) == 0.1 + 0.2
    assert cell(np.int64(3)) == 3
    assert cell("x") == "x"


def test_frame_to_table_filters_keeps_states_and_rejects_missing_column() -> None:
    spec = next(s for s in SPECS if s.id == "supply_gap_ensemble")
    frame = _members().assign(
        delta_e_net_mwh_yr=1.0,
        gross_loss_mwh_yr=0.0,
        gross_gain_mwh_yr=1.0,
        national_deficit_mwh_yr=0.0,
        sum_regional_deficits_mwh_yr=0.0,
        robust_sign="mixed",
    )
    table = frame_to_table(spec, frame, "f", "0" * 64)
    assert len(table.rows) == 3  # member rows are not in the table
    assert next(c.unit for c in table.columns if c.name == "capacity_mw") == "MW"
    with pytest.raises(ValueError, match="lacks the columns"):
        frame_to_table(spec, frame.drop(columns=["robust_sign"]), "f", "0" * 64)


# ---- parameters -----------------------------------------------------------------------------------------------------------------


def _scenarios() -> pd.DataFrame:
    base = {k: 1.0 for k in PARAMETER_KEYS} | {
        "opex_var_usd_per_mwh": 0.0,
        "reference_project_mw": 100.0,
        "road_cost_usd_per_km": 0.0,
        "transmission_loss_per_km": 0.0,
    }
    rows = [{"scenario_id": "S00", "parameter": None, **base}]
    rows.append(
        {"scenario_id": "S01", "parameter": "capex_usd_per_kw", **base, "capex_usd_per_kw": 0.5}
    )
    rows.append(
        {"scenario_id": "S02", "parameter": "capex_usd_per_kw", **base, "capex_usd_per_kw": 2.0}
    )
    rows.append(
        {"scenario_id": "S03", "parameter": "lifetime_years", **base, "lifetime_years": 0.8}
    )
    return pd.DataFrame(rows)


def test_ranges_from_scenarios_and_absent_range() -> None:
    ranges = ranges_from_scenarios(_scenarios())
    assert ranges["capex_usd_per_kw"] == (1.0, 0.5, 2.0)
    assert ranges["lifetime_years"] == (1.0, 0.8, 1.0)  # one-sided: the nominal value is a limit
    assert "line_cost_usd_per_km" not in ranges  # no range: not a live control (D6)


# ---- the guarded reader and the whole export -----------------------------------------------------------------------------------


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


FORCING = {
    "gcm-a": [
        {"delta_rsds": 1.10, "dT": 1.0, "delta_wind": 0.90},
        {"delta_rsds": 0.95, "dT": 2.0, "delta_wind": 1.00},
        {"delta_rsds": 1.00, "dT": 1.5, "delta_wind": 1.05},
    ],
    "gcm-b": [
        {"delta_rsds": 1.20, "dT": 3.0, "delta_wind": 0.80},
        {"delta_rsds": 1.10, "dT": 2.0, "delta_wind": 1.10},
        {"delta_rsds": 1.00, "dT": 2.5, "delta_wind": 0.95},
    ],
}


def _build(tmp: Path) -> tuple[Path, Path]:
    data = tmp / "data"
    outputs = data / "outputs"
    repo = tmp / "repo"
    (repo / "config").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "config" / "country_names.yaml").write_text(
        f'en:\n  {ISO}: "Zedland"\npt:\n  {ISO}: "Zelândia"\n', encoding="utf-8"
    )
    (repo / "docs" / "LIMITATIONS.md").write_text(
        "".join(
            f"| {lid} | Text of {lid}. | M | why | |\n"
            for lid in ("L-289", "L-313", "L-314", "L-317", "L-054", "L-316")
        ),
        encoding="utf-8",
    )
    cfg = {
        "countries": {
            ISO: {
                "technologies": {
                    t: {
                        "capex_usd_per_kw": {
                            "value": 1.0,
                            "unit": "USD/kW",
                            "source": "s",
                            "tier": 2,
                            "range": {"min": 0.5, "max": 2.0, "source": "r", "tier": 2},
                        },
                        "lifetime_years": {
                            "value": 1.0,
                            "unit": "years",
                            "source": "s",
                            "tier": 1,
                            "range": {"min": 0.8, "max": 1.0, "source": "r", "tier": 2},
                        },
                        "opex_var_usd_per_mwh": {
                            "value": 0.0,
                            "unit": "USD/MWh",
                            "source": "convention",
                            "tier": 2,
                        },
                    }
                    for t in ("solar", "wind")
                },
                "connection": {
                    "reference_project_mw": {
                        "value": 100.0,
                        "unit": "MW",
                        "source": None,
                        "note": "convention",
                        "tier": 3,
                    }
                },
            }
        }
    }
    (repo / "config" / "parameters.json").write_text(json.dumps(cfg), encoding="utf-8")

    members = _members()
    full = {
        "supply_gap_members": members.assign(
            delta_e_net_mwh_yr=1.0,
            gross_loss_mwh_yr=0.0,
            gross_gain_mwh_yr=1.0,
            national_deficit_mwh_yr=0.0,
            sum_regional_deficits_mwh_yr=0.0,
            ghm="not_applicable",
            gcm="gcm-a",
            ssp="ssp370",
            robust_sign="mixed",
        ),
        "supply_gap_coverage": _coverage().assign(
            country=ISO, n=1, n_total=2, share_n=0.5, share_capacity=0.5
        ),
        "supply_gap_country": pd.DataFrame(
            [
                {
                    "technology": t,
                    "scenario": "F0",
                    "status": "evaluable",
                    "reason": None,
                    "n_units": 1,
                    "capacity_mw": 1.0,
                    "e_ref_twh_yr": 1.0,
                    "n_members_found": 15,
                    "n_members_expected": 15,
                    "energy_basis": "b",
                }
                for t in ("solar", "wind", "solar_wind")
            ]
        ),
    }
    import geopandas as gpd
    from shapely.geometry import box

    shape = data / "raw" / "natural_earth" / "_global"
    shape.mkdir(parents=True)
    gpd.GeoDataFrame(
        {
            "ADM0_A3": [ISO, "QQQ", "ATA"],
            "NAME": ["Zedland", "Q", "Antarctica"],
            "NAME_EN": ["Zedland", "Qland", "Antarctica"],
            "NAME_PT": ["Zelândia", None, "Antártida"],
        },
        geometry=[box(0, 0, 2, 2), box(5, 5, 6, 6), box(-10, -80, 10, -70)],
        crs="EPSG:4326",
    ).to_file(shape / "ne_50m_admin_0_countries.shp")
    files: dict[str, pd.DataFrame] = {}
    for spec in SPECS:
        key = spec.file.format(iso=ISO).rsplit(".", 1)[0].replace(f"_{ISO}", "")
        if key in full:
            frame = full[key]
        else:
            frame = pd.DataFrame(
                {c: [None, 1.0] for c in spec.columns}
                | {c: ["ensemble", "ensemble"] for c, _ in spec.where}
            )
        files[f"{ISO}/{spec.phase}/data/{spec.file.format(iso=ISO)}"] = frame
    files[f"{ISO}/supply_gap/data/supply_gap_regions_{ISO}.parquet"].loc[:, "row_kind"] = "ensemble"
    scen = _scenarios()
    for tech in ("solar", "wind"):
        files[f"{ISO}/lcoe_modeling/data/lcoe_scenarios_{tech}__0p05.parquet"] = scen
    cells = [10 * 7200 + 20, 10 * 7200 + 21, 11 * 7200 + 20]
    forcing = [
        {"cell_id": c, "member": f"v2_{g}_r1i1p1f1_{ssp}_2041_2070", **FORCING[g][i]}
        for g in ("gcm-a", "gcm-b")
        for ssp in ("ssp126", "ssp370", "ssp585")
        for i, c in enumerate(cells)
    ]
    files[f"{ISO}/climate_forcing/data/forcing__0p05.parquet"] = pd.DataFrame(forcing)
    index: dict[str, list[dict]] = {}
    for rel, frame in files.items():
        path = outputs / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path)
        index.setdefault(rel.split("/")[1], []).append({"path": rel, "sha256": _sha(path)})
    maps = outputs / ISO / "climate_maps" / "maps"
    maps.mkdir(parents=True)
    (outputs / ISO / "climate_maps" / "data").mkdir()
    entries = []
    for n, variable in enumerate(("solar", "wind", "temperature")):
        name = f"{ISO}_F4_climate-forcing-grid_{variable}__0p05.png"
        image = Image.new("RGB", (40, 30), (10 * n, 20, 30))
        image.putpixel((3, 4), (255, 0, 7))
        image.save(maps / name)
        index.setdefault("climate_maps", []).append(
            {"path": f"{ISO}/climate_maps/maps/{name}", "sha256": _sha(maps / name)}
        )
        entries.append(
            {
                "file": name,
                "size_px": [40, 30],
                "title": f"Zedland {variable}",
                "subtitle": "Ensemble mean",
                "metadata": {"geofrea_agreement_threshold": "0.667"},
            }
        )
    figures_index = outputs / ISO / "climate_maps" / "data" / "figures_index__0p05.json"
    figures_index.write_text(json.dumps({"figures": entries}), encoding="utf-8")
    index["climate_maps"].append(
        {"path": f"{ISO}/climate_maps/data/figures_index__0p05.json", "sha256": _sha(figures_index)}
    )
    (outputs / "DATASET_INDEX.json").write_text(
        json.dumps({"countries": {ISO: index}}), encoding="utf-8"
    )
    product = outputs / "official" / "p.txt"
    product.parent.mkdir(parents=True)
    product.write_text("x", encoding="utf-8")
    (outputs / "official_round.json").write_text(
        json.dumps(
            {
                "complete": True,
                "dirty": False,
                "problems": [],
                "countries": [ISO],
                "invocation_id": ROUND,
                "methodology_version": "9.9.9",
                "git_commit": "c" * 40,
                "official_products": {"official/p.txt": _sha(product)},
            }
        ),
        encoding="utf-8",
    )
    return data, repo


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    data, repo = _build(tmp_path)
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(data))
    return data, repo, tmp_path


def test_export_is_valid_deterministic_and_equal_to_its_sources(world) -> None:
    data, repo, _ = world
    a = export(data, ROUND, data / "platform" / "a", repo=repo, cell_layers=False, regions=False)
    b = export(data, ROUND, data / "platform" / "b", repo=repo, cell_layers=False, regions=False)
    assert validate_bundle(a) == []
    for name in sorted(p.name for p in a.iterdir()):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    tables = json.loads((a / f"country_tables_{ISO}.json").read_text(encoding="utf-8"))
    by_id = {t["id"]: t for t in tables["tables"]}
    src = pd.read_parquet(
        data / "outputs" / ISO / "supply_gap" / "data" / f"supply_gap_country_{ISO}.parquet"
    )
    col = [c["name"] for c in by_id["supply_gap_country"]["columns"]]
    for exported, (_, original) in zip(
        by_id["supply_gap_country"]["rows"], src.iterrows(), strict=True
    ):
        for name, value in zip(col, exported, strict=True):
            truth = original[name]
            if isinstance(truth, float) and math.isnan(truth) or truth is None:
                assert value is None
            else:
                assert value == (truth.item() if hasattr(truth, "item") else truth)
    manifest = json.loads((a / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["official_round"] == ROUND
    assert manifest["bundle_kind"] == "real"
    params = json.loads((a / "parameters.json").read_text(encoding="utf-8"))["countries"][ISO]
    assert {p["name"] for p in params} == {"capex_usd_per_kw", "lifetime_years"}


def test_outlines_follow_the_registry_and_leave_antarctica_out(world) -> None:
    data, repo, _ = world
    a = export(data, ROUND, data / "platform" / "o", repo=repo, cell_layers=False, regions=False)
    b = json.loads((a / "boundaries.json").read_text(encoding="utf-8"))
    assert [c["iso3"] for c in b["countries"]] == [ISO, "QQQ"]  # largest first, no Antarctica
    assert (
        b["countries"][1]["names"]["pt-br"] == "Qland"
    )  # a missing Portuguese name falls back to English
    assert all(r[0] == r[-1] for c in b["countries"] for r in c["rings"])


def test_a_missing_outline_file_stops(world) -> None:
    data, repo, _ = world
    with pytest.raises(SourceError, match="is absent"):
        export(data, ROUND, data / "platform" / "n", repo=repo, outlines=data / "none.shp")


def test_another_round_stops(world) -> None:
    data, repo, _ = world
    with pytest.raises(SourceError, match="not 2099"):
        export(data, "2099", data / "platform" / "x", repo=repo, regions=False)


def test_a_changed_source_stops(world) -> None:
    data, repo, _ = world
    path = data / "outputs" / ISO / "supply_gap" / "data" / f"supply_gap_coverage_{ISO}.parquet"
    pd.read_parquet(path).assign(n=99).to_parquet(path)
    with pytest.raises(SourceError, match="differs from the SHA-256"):
        export(data, ROUND, data / "platform" / "x", repo=repo, regions=False)


def test_a_changed_official_product_stops(world) -> None:
    data, repo, _ = world
    (data / "outputs" / "official" / "p.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(SourceError, match="official product"):
        export(data, ROUND, data / "platform" / "x", repo=repo, regions=False)


def test_a_source_absent_from_the_index_stops(world) -> None:
    data, repo, _ = world
    index = data / "outputs" / "DATASET_INDEX.json"
    content = json.loads(index.read_text(encoding="utf-8"))
    content["countries"][ISO]["supply_gap"] = []
    index.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(SourceError, match="not in DATASET_INDEX"):
        export(data, ROUND, data / "platform" / "x", repo=repo, regions=False)


def test_a_manifest_hash_that_differs_stops(world) -> None:
    data, repo, _ = world
    rel = f"{ISO}/supply_gap/data/supply_gap_members_{ISO}.parquet"
    manifest = {
        "artifacts": {
            "supply_gap": {"path": {"root": "data", "rel": f"outputs/{rel}"}, "sha256": "0" * 64}
        }
    }
    (data / "outputs" / ISO / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(Exception, match="changed since it was registered"):
        export(data, ROUND, data / "platform" / "x", repo=repo, regions=False)


def test_output_inside_the_repository_or_outputs_is_refused(world) -> None:
    data, repo, _ = world
    from geofrea_platform.export import REPO

    with pytest.raises(SourceError, match="inside the repository"):
        export(data, ROUND, REPO / "web" / "real_bundle", repo=repo, regions=False)
    with pytest.raises(SourceError, match="read only"):
        export(data, ROUND, data / "outputs" / "platform", repo=repo, regions=False)


def test_a_country_outside_the_round_stops(world) -> None:
    data, _, _ = world
    with pytest.raises(SourceError, match="not in the official round"):
        RoundSource(data, ROUND, ["BRA"])


def test_climate_figures_keep_the_pixels_and_say_where_they_come_from(world) -> None:
    data, repo, _ = world
    out = export(data, ROUND, data / "platform" / "c", repo=repo, cell_layers=False, regions=False)
    assert validate_bundle(out) == []
    doc = json.loads((out / f"climate_figures_{ISO}.json").read_text(encoding="utf-8"))
    assert [f["variable"] for f in doc["figures"]] == ["solar", "wind", "temperature"]
    for figure in doc["figures"]:
        source = data / "outputs" / ISO / "climate_maps" / "maps"
        png = source / f"{ISO}_F4_climate-forcing-grid_{figure['variable']}__0p05.png"
        assert figure["source_sha256"] == _sha(png)
        assert figure["agreement_threshold"] == 0.667
        assert figure["sensitivity_window"] == "2071-2100"
        with Image.open(png) as a, Image.open(out / figure["file"]) as b:
            assert a.size == b.size == (figure["width_px"], figure["height_px"])
            assert list(a.convert("RGB").getdata()) == list(b.convert("RGB").getdata())


def test_a_figure_that_is_not_a_webp_or_is_missing_is_refused(world) -> None:
    data, repo, _ = world
    out = export(data, ROUND, data / "platform" / "d", repo=repo, cell_layers=False, regions=False)
    (out / f"climate_{ISO}_wind.webp").write_bytes(b"not an image at all")
    assert any("not a WebP" in p for p in validate_bundle(out))
    (out / f"climate_{ISO}_wind.webp").unlink()
    assert any("climate_" in p and "missing" in p for p in validate_bundle(out))


def test_an_image_without_an_index_entry_is_refused(world) -> None:
    data, repo, _ = world
    out = export(data, ROUND, data / "platform" / "e", repo=repo, cell_layers=False, regions=False)
    (out / "climate_QQQ_wind.webp").write_bytes((out / f"climate_{ISO}_wind.webp").read_bytes())
    problems = validate_bundle(out)
    assert any("image without an entry" in p for p in problems), problems


def test_climate_layers_are_the_ensemble_mean_change_and_the_sign_agreement(world) -> None:
    data, repo, _ = world
    out = export(data, ROUND, data / "platform" / "f", repo=repo, cell_layers=False, regions=False)
    doc = json.loads((out / f"climate_layers_{ISO}.json").read_text(encoding="utf-8"))
    assert doc["n_cells"] == 3 and doc["n_models"] == 2 and doc["window"] == "2041-2070"

    def layer(name: str) -> list[float]:
        return np.fromfile(out / f"climate_{name}_{ISO}.f32", dtype="<f4").tolist()

    assert layer("change_solar_ssp370") == pytest.approx(
        [15.0, 2.5, 0.0]
    )  # (10 and 20 percent; -5 and 10; 0 and 0)
    assert layer("change_temperature_ssp370") == pytest.approx([2.0, 2.0, 2.0])
    assert layer("change_wind_ssp126") == pytest.approx([-15.0, 5.0, 0.0])
    assert layer("agree_solar_ssp370") == pytest.approx(
        [1.0, 0.5, 1.0]
    )  # the second cell: one model up, one down
    assert layer("agree_temperature_ssp126") == pytest.approx([1.0, 1.0, 1.0])
    assert validate_bundle(out) == []


def test_a_climate_share_outside_zero_to_one_is_refused(world) -> None:
    data, repo, _ = world
    out = export(data, ROUND, data / "platform" / "g", repo=repo, cell_layers=False, regions=False)
    np.array([2.0, 0.5, 1.0], dtype="<f4").tofile(out / f"climate_agree_solar_ssp370_{ISO}.f32")
    assert any("outside 0 to 1" in p for p in validate_bundle(out))


def test_the_fixed_parameters_of_the_central_case_are_exported_and_a_road_cost_stops_the_export(
    world,
) -> None:
    data, repo, _ = world
    out = export(data, ROUND, data / "platform" / "h", repo=repo, cell_layers=False, regions=False)
    fixed = json.loads((out / "parameters.json").read_text(encoding="utf-8"))["fixed"][ISO]
    names = {(f["technology"], f["name"]): f for f in fixed}
    assert set(names) == {
        (t, n) for t in ("solar", "wind") for n in ("opex_var_usd_per_mwh", "reference_project_mw")
    }
    assert names[("solar", "reference_project_mw")]["value"] == 100.0
    assert names[("wind", "opex_var_usd_per_mwh")]["tier"] == 2
    assert validate_bundle(out) == []
    path = data / "outputs" / ISO / "lcoe_modeling" / "data" / "lcoe_scenarios_solar__0p05.parquet"
    frame = pd.read_parquet(path)
    frame["road_cost_usd_per_km"] = 5.0
    frame.to_parquet(path)
    with pytest.raises(SourceError):
        export(data, ROUND, data / "platform" / "i", repo=repo, cell_layers=False, regions=False)
