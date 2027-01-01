"""V3-11: outlines of the M2 regions, their validation against the tables, and the invented tables of the synthetic bundle."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from pydantic import ValidationError
from shapely.geometry import box

from geofrea_platform.bundle import _check_regions, validate_bundle
from geofrea_platform.contract import CountryTables, RegionOutline, RegionOutlines
from geofrea_platform.outlines import region_outlines

ROOT = Path(__file__).resolve().parents[2]


def _ne() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "adm0_a3": ["ZZZ", "ZZZ", "ZZZ", "QQQ"],
            "adm1_code": ["ZZZ-1", "ZZZ-2", "ZZZ-3", "QQQ-1"],
            "code_hasc": ["ZZ.AA", "ZZ.BB", "ZZ.BB", "QQ.AA"],
            "iso_3166_2": ["ZZ-A", "ZZ-B", "ZZ-B2", "QQ-A"],
        },
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1), box(2, 0, 3, 1), box(9, 9, 10, 10)],
        crs="EPSG:4326",
    )


M2 = pd.DataFrame(
    {"region_gid": ["ZZZ.1_1", "ZZZ.2_1", "ZZZ.3_1", "ZZZ.4_1"], "region": ["A", "B", "C", "D"]}
)
GADM = pd.DataFrame(
    {
        "GID_1": ["ZZZ.1_1", "ZZZ.2_1", "ZZZ.3_1", "ZZZ.4_1"],
        "HASC_1": ["ZZ.AA", "ZZ.BB", "NA", "ZZ.XX"],
        "ISO_1": ["NA", "NA", "NA", "NA"],
    }
)


def test_a_region_is_drawn_only_when_its_code_matches_exactly() -> None:
    out = region_outlines("ZZZ", M2, GADM, _ne())
    by = {r.region_gid: r for r in out.regions}
    # ZZ.BB is on two outline units, so the code is ambiguous: nothing is drawn and nothing is guessed
    assert by["ZZZ.1_1"].status == "matched" and by["ZZZ.1_1"].rings
    assert by["ZZZ.2_1"].status == "ambiguous" and by["ZZZ.2_1"].rings == []
    assert by["ZZZ.3_1"].status == "unmatched" and by["ZZZ.3_1"].rings == []
    assert by["ZZZ.4_1"].status == "unmatched"
    assert [r.region_gid for r in out.regions] == list(M2["region_gid"]), (
        "every region of M2 keeps its row"
    )


def test_rings_exist_exactly_when_the_region_is_matched() -> None:
    ring = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0)]
    RegionOutline(region_gid="a", name="A", status="matched", rings=[ring])
    with pytest.raises(ValidationError, match="exactly when"):
        RegionOutline(region_gid="a", name="A", status="matched", rings=[])
    with pytest.raises(ValidationError, match="exactly when"):
        RegionOutline(region_gid="a", name="A", status="unmatched", rings=[ring])
    with pytest.raises(ValidationError, match="duplicate"):
        RegionOutlines(
            country="ZZZ",
            regions=[
                RegionOutline(region_gid="a", name="A", status="unmatched", rings=[]),
                RegionOutline(region_gid="a", name="B", status="unmatched", rings=[]),
            ],
        )


def _tables(gids: list[str]) -> CountryTables:
    return CountryTables.model_validate(
        {
            "country": "ZZZ",
            "tables": [
                {
                    "id": "supply_gap_regions",
                    "tab": "fleet_gap",
                    "state": "value",
                    "source_file": "f",
                    "source_sha256": "0" * 64,
                    "columns": [{"name": "region_gid", "unit": None}],
                    "rows": [[g] for g in gids],
                }
            ],
        }
    )


def test_every_region_of_the_tables_has_an_outline_entry_and_no_other() -> None:
    outlines = region_outlines("ZZZ", M2, GADM, _ne())
    assert _check_regions(outlines, _tables(list(M2["region_gid"]))) == []
    assert any("no entry" in p for p in _check_regions(outlines, _tables(["ZZZ.1_1", "ZZZ.9_1"])))
    assert any("not in the tables" in p for p in _check_regions(outlines, _tables(["ZZZ.1_1"])))
    assert _check_regions(outlines, None)


def _script(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / "platform" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_invented_tables_of_the_synthetic_bundle_are_the_ones_the_script_writes(
    tmp_path: Path,
) -> None:
    (tmp_path / "world_metric.json").write_text(
        (ROOT / "web" / "synthetic_bundle" / "world_metric.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _script("write_synthetic_tables").main(tmp_path)
    for name in (
        "country_tables_XAA.json",
        "country_tables_XBB.json",
        "regions_XAA.json",
        "regions_XBB.json",
    ):
        assert (tmp_path / name).read_bytes() == (
            ROOT / "web" / "synthetic_bundle" / name
        ).read_bytes(), name


def test_the_world_metric_and_the_tables_of_the_synthetic_bundle_tell_the_same_story() -> None:
    folder = ROOT / "web" / "synthetic_bundle"
    assert validate_bundle(folder) == []
    world = json.loads((folder / "world_metric.json").read_text(encoding="utf-8"))["countries"]
    for iso in ("XAA", "XBB"):
        tables = json.loads((folder / f"country_tables_{iso}.json").read_text(encoding="utf-8"))
        ens = next(t for t in tables["tables"] if t["id"] == "supply_gap_ensemble")
        names = [c["name"] for c in ens["columns"]]
        for row in ens["rows"]:
            r = dict(zip(names, row, strict=True))
            if (
                r["scenario"] == "F0"
                and r["technology"] in world[iso]
                and world[iso][r["technology"]]["status"] == "value"
            ):
                assert world[iso][r["technology"]]["value"] == r["delta_e_relative"]
                assert world[iso][r["technology"]]["share_negative"] == r["share_negative"]
    classes = {m["class"] for c in world.values() for m in c.values()}
    assert {"loss_all", "loss_most", "mixed", "gain_most", "gain_all", "not_evaluable"} <= classes
