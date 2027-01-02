"""Contract of the public bundle (V3-04): a valid example passes and one broken example per rule fails."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

from geofrea_platform import schema
from geofrea_platform.bundle import build_manifest, sha256_of, validate_bundle
from geofrea_platform.contract import (
    MAX_BUNDLE_BYTES,
    MAX_FILE_BYTES,
    Boundaries,
    CellLayer,
    CellLayers,
    CountryEntry,
    FileEntry,
    Manifest,
    MetricRow,
    Parameter,
    Registry,
    WorldMetric,
    agreement_class,
)
from geofrea_platform.regions import match_regions

ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC = ROOT / "web" / "synthetic_bundle"
SHA = "a" * 64


def _load(name: str) -> dict:
    return json.loads((SYNTHETIC / name).read_text(encoding="utf-8"))


def _row(neg: float, pos: float, n: int = 15, cls: str | None = None, **over) -> dict:
    row = {
        "status": "value",
        "value": -0.01,
        "n_members_found": n,
        "n_members_expected": n,
        "share_negative": neg,
        "share_positive": pos,
        "worst_case": -0.04,
        "coverage_share": 0.5,
        "class": cls or agreement_class(neg, pos),
    }
    row.update(over)
    return row


def test_the_package_is_outside_the_pre_registered_source_tree() -> None:
    """Inside `src/geofrea` its modules would be wiring of the digest of prereg-v2; it imports no phase and no phase imports it."""
    assert not (ROOT / "src" / "geofrea" / "platform_export").exists()
    for path in (ROOT / "src" / "geofrea_platform").glob("*.py"):
        assert "import geofrea\n" not in path.read_text(encoding="utf-8")
        text = path.read_text(encoding="utf-8").replace(
            "from geofrea.core.artifact_reader import", ""
        )
        assert (
            "from geofrea." not in text
        )  # the only import of the pipeline is the ArtifactReader of the core (V3-05)
    for path in (ROOT / "src" / "geofrea").rglob("*.py"):
        assert "geofrea_platform" not in path.read_text(encoding="utf-8"), path


# ---- the valid example ---------------------------------------------------------------------------------------------------------


def test_the_synthetic_bundle_is_valid() -> None:
    assert validate_bundle(SYNTHETIC) == []


def test_the_synthetic_manifest_is_in_step_with_the_files() -> None:
    expected = build_manifest(
        SYNTHETIC,
        "synthetic",
        "not applicable (invented data)",
        "GeoFREA platform preview, synthetic data",
    )
    assert json.loads(expected.model_dump_json()) == _load("manifest.json")


def test_the_json_schema_file_is_the_generated_one() -> None:
    assert (ROOT / "docs" / "platform" / "bundle.schema.json").read_text(
        encoding="utf-8"
    ) == schema.render()


# ---- the rule of two thirds and unanimity (D1, U-09) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("neg", "pos", "expected"),
    [
        (1.0, 0.0, "loss_all"),
        (14 / 15, 1 / 15, "loss_most"),
        (10 / 15, 5 / 15, "loss_most"),
        (9 / 15, 6 / 15, "mixed"),
        (6 / 15, 9 / 15, "mixed"),
        (5 / 15, 10 / 15, "gain_most"),
        (0.0, 1.0, "gain_all"),
        (0.5, 0.5, "mixed"),
    ],
)
def test_agreement_class(neg: float, pos: float, expected: str) -> None:
    assert agreement_class(neg, pos) == expected


def test_a_consistent_row_passes() -> None:
    assert MetricRow.model_validate(_row(10 / 15, 5 / 15)).class_ == "loss_most"


@pytest.mark.parametrize(
    "row",
    [
        _row(10 / 15, 5 / 15, cls="loss_all"),  # class disagrees with the rule
        _row(0.5, 0.5, cls="gain_most"),
        _row(7.5 / 15, 7.5 / 15),  # a share that is not a whole number of members
        _row(0.6, 0.6),  # shares above one
        _row(0.5, 0.5, n=16, n_members_expected=15),  # more members found than expected
        _row(0.5, 0.5, n=0),
        _row(0.5, 0.5, value=None),  # a row with a value lacks a number
        _row(0.5, 0.5, coverage_share=1.5),
        {
            "status": "not_evaluable",
            "value": 0.01,
            "n_members_found": None,
            "n_members_expected": None,
            "share_negative": None,
            "share_positive": None,
            "worst_case": None,
            "coverage_share": None,
            "class": "not_evaluable",
        },  # a number in a null row
        {
            "status": "not_evaluable",
            "value": None,
            "n_members_found": None,
            "n_members_expected": None,
            "share_negative": None,
            "share_positive": None,
            "worst_case": None,
            "coverage_share": None,
            "class": "mixed",
        },
    ],
)
def test_broken_metric_rows_fail(row: dict) -> None:
    with pytest.raises(ValidationError):
        MetricRow.model_validate(row)


def test_metric_file_rules() -> None:
    good = _load("world_metric.json")
    WorldMetric.model_validate(good)
    for mutate in (
        lambda d: d.update(metric="delta_e"),
        lambda d: d.update(scenario="F1"),
        lambda d: d.update(row_kind="member"),
        lambda d: d["countries"]["XAA"].update(
            all=d["countries"]["XAA"]["solar"]
        ),  # unknown selection
        lambda d: d["countries"].update(
            xaa=d["countries"]["XAA"]
        ),  # a key that is not an ISO3 code
        lambda d: d.update(extra_field=1),
    ):
        bad = copy.deepcopy(good)
        mutate(bad)
        with pytest.raises(ValidationError):
            WorldMetric.model_validate(bad)


# ---- registry, boundaries, parameters ------------------------------------------------------------------------------------------


def test_registry_rules() -> None:
    good = _load("registry.json")
    Registry.model_validate(good)
    for mutate in (
        lambda d: d["countries"][0]["names"].pop("pt-br"),  # a language is missing
        lambda d: d["countries"][0].update(iso3="xaa"),
        lambda d: d["countries"][0].update(slug="Has Space"),
        lambda d: d["countries"][2].update(
            technologies=["solar"]
        ),  # in preparation with technologies
        lambda d: d["countries"][1].update(iso3="XAA"),  # duplicate code
        lambda d: d["countries"][1].update(slug="xaa"),  # duplicate slug
        lambda d: d["countries"][0].update(state="retired"),
        lambda d: d["countries"][0].update(technologies=["hydro"]),
        lambda d: d["countries"][0].update(population=1),  # a field the contract does not name
    ):
        bad = copy.deepcopy(good)
        mutate(bad)
        with pytest.raises(ValidationError):
            Registry.model_validate(bad)


def test_boundary_rules() -> None:
    good = _load("boundaries.json")
    Boundaries.model_validate(good)
    for mutate in (
        lambda d: d["countries"][0]["rings"][0].pop(),  # ring no longer closed
        lambda d: d["countries"][0].update(rings=[]),
        lambda d: d["countries"][0]["rings"][0].__setitem__(1, [200, 0]),  # longitude out of range
        lambda d: d["countries"][0].update(
            rings=[[[0, 0], [1, 1], [0, 0]]]
        ),  # fewer than four points
    ):
        bad = copy.deepcopy(good)
        mutate(bad)
        with pytest.raises(ValidationError):
            Boundaries.model_validate(bad)


def test_a_parameter_outside_its_range_fails_d6() -> None:
    ok = {
        "technology": "solar",
        "name": "capex",
        "unit": "USD/kW",
        "nominal": 1000.0,
        "minimum": 800.0,
        "maximum": 1200.0,
        "source": "IRENA",
        "tier": 2,
    }
    Parameter.model_validate(ok)
    for mutate in ({"nominal": 1300.0}, {"nominal": 700.0}, {"tier": 4}):
        with pytest.raises(ValidationError):
            Parameter.model_validate({**ok, **mutate})


# ---- cell layers (D2 option B) -------------------------------------------------------------------------------------------------


def _layer(name: str = "cf_median") -> dict:
    return {"name": name, "file": "x.f32", "dtype": "float32", "unit": "1", "null_value": None}


def _layers(**over: object) -> dict:
    base = {
        "country": "BRA",
        "technology": "solar",
        "step_deg": 0.05,
        "origin_lon": -74.0,
        "origin_lat": 5.0,
        "rows": 10,
        "cols": 10,
        "n_cells": 4,
        "index_file": "i.i32",
        "layers": [_layer(), _layer("dist_sub_km")],
        "supply_bins_file": "b.json",
    }
    return {**base, **over}


def test_allowed_layers_pass() -> None:
    CellLayers.model_validate(_layers())


@pytest.mark.parametrize(
    "name",
    [
        "elevation_m",
        "excluded_area_km2_E1",
        "excluded_area_km2_E6",
        "dominant_exclusion",
        "eligible_area_km2",
        "pvcz_zone",
        "slope_deg",
    ],
)
def test_a_restricted_cell_field_is_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        CellLayer.model_validate(_layer(name))


@pytest.mark.parametrize(
    "mutate",
    [
        {"step_deg": 0.1},
        {"rows": 0},
        {"n_cells": 101},
        {"n_cells": 0},
        {"layers": [_layer(), _layer()]},
        {"technology": "hydro"},
    ],
)
def test_broken_cell_layers_fail(mutate: dict) -> None:
    with pytest.raises(ValidationError):
        CellLayers.model_validate(_layers(**mutate))


def test_a_layer_must_be_float32() -> None:
    with pytest.raises(ValidationError):
        CellLayer.model_validate({**_layer(), "dtype": "float64"})


# ---- manifest ------------------------------------------------------------------------------------------------------------------


def _manifest(**over) -> dict:
    base = {
        "contract_version": "1.6.0",
        "bundle_version": "1",
        "bundle_kind": "synthetic",
        "official_round": None,
        "methodology_version": None,
        "code_commit": None,
        "files": [
            {"path": "a.json", "bytes": 10, "sha256": SHA, "licence": "L", "attribution": "A"}
        ],
        "sources": [{"name": "s", "licence": "L", "attribution": "A"}],
    }
    base.update(over)
    return base


def test_manifest_rules() -> None:
    Manifest.model_validate(_manifest())
    Manifest.model_validate(
        _manifest(
            bundle_kind="real", official_round="r", methodology_version="12.3.0", code_commit="abc"
        )
    )
    too_big = [
        {
            "path": f"{i}.bin",
            "bytes": MAX_FILE_BYTES,
            "sha256": SHA,
            "licence": "L",
            "attribution": "A",
        }
        for i in range(MAX_BUNDLE_BYTES // MAX_FILE_BYTES + 1)
    ]
    for bad in (
        _manifest(bundle_kind="real"),  # a real bundle names its round, methodology and commit
        _manifest(official_round="r"),  # a synthetic bundle names no round
        _manifest(contract_version="2.0.0"),
        _manifest(
            files=[
                {
                    "path": "a",
                    "bytes": MAX_FILE_BYTES + 1,
                    "sha256": SHA,
                    "licence": "L",
                    "attribution": "A",
                }
            ]
        ),  # file too large
        _manifest(files=too_big),  # bundle too large
        _manifest(
            files=[{"path": "a", "bytes": 1, "sha256": "zz", "licence": "L", "attribution": "A"}]
        ),
        _manifest(
            files=[
                FileEntry(path="a", bytes=1, sha256=SHA, licence="L", attribution="A").model_dump()
            ]
            * 2
        ),  # duplicate file
    ):
        with pytest.raises(ValidationError):
            Manifest.model_validate(bad)


# ---- the bundle folder ---------------------------------------------------------------------------------------------------------


def _copy(tmp_path: Path) -> Path:
    for f in SYNTHETIC.iterdir():
        (tmp_path / f.name).write_bytes(f.read_bytes())
    return tmp_path


def _rewrite(folder: Path, name: str, mutate) -> None:
    data = json.loads((folder / name).read_text(encoding="utf-8"))
    mutate(data)
    (folder / name).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def _remanifest(folder: Path) -> None:
    manifest = build_manifest(folder, "synthetic", "n/a", "a")
    (folder / "manifest.json").write_text(
        manifest.model_dump_json(indent=1), encoding="utf-8", newline="\n"
    )


def test_a_file_changed_after_the_manifest_is_caught(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    _rewrite(folder, "registry.json", lambda d: d.update(note="changed"))
    assert any("registry.json" in p and "SHA-256" in p for p in validate_bundle(folder))


def test_a_file_missing_or_unlisted_is_caught(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    (folder / "extra.json").write_text("{}", encoding="utf-8")
    assert any("extra.json" in p and "not listed" in p for p in validate_bundle(folder))
    (folder / "extra.json").unlink()
    (folder / "boundaries.json").unlink()
    assert any("boundaries.json" in p for p in validate_bundle(folder))


def test_links_between_files_are_checked(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    _rewrite(
        folder, "world_metric.json", lambda d: d["countries"].update(XZZ=d["countries"]["XAA"])
    )
    _remanifest(folder)
    assert any("XZZ is not in the registry" in p for p in validate_bundle(folder))
    folder2 = _copy(tmp_path / "b") if (tmp_path / "b").mkdir() is None else tmp_path
    _rewrite(
        folder2, "world_metric.json", lambda d: d["countries"].update(XCC=d["countries"]["XAA"])
    )
    _remanifest(folder2)
    assert any("XCC is in preparation" in p for p in validate_bundle(folder2))
    folder3 = _copy(tmp_path / "c") if (tmp_path / "c").mkdir() is None else tmp_path
    _rewrite(folder3, "boundaries.json", lambda d: d["countries"].pop(0))
    _remanifest(folder3)
    assert any("no outline for XAA" in p for p in validate_bundle(folder3))


def test_sha256_is_the_file_digest() -> None:
    assert len(sha256_of(SYNTHETIC / "registry.json")) == 64


def test_country_entry_alone() -> None:
    CountryEntry.model_validate(
        {
            "iso3": "XAA",
            "slug": "xaa",
            "names": {"en": "A", "pt-br": "A"},
            "state": "available",
            "technologies": [],
        }
    )


# ---- region correspondence -----------------------------------------------------------------------------------------------------


def _frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    m2 = pd.DataFrame(
        {
            "region_gid": ["X.1_1", "X.2_1", "X.3_1", "X.4_1", "X.5_1", "X.6_1"],
            "region": ["Alpha", "Beta", "Gamma", "Delta", "Eps", "Zeta"],
        }
    )
    gadm = pd.DataFrame(
        {
            "GID_1": ["X.1_1", "X.2_1", "X.3_1", "X.4_1", "X.5_1", "X.6_1"],
            "HASC_1": ["XX.AA", "NA", "XX.GG", "XX.DD", "XX.EE", "XX.ZZ"],
            "ISO_1": ["XX-AA", "XX-BB", "NA", "XX-DD", "XX-EE", "NA"],
        }
    )
    ne = pd.DataFrame(
        {
            "adm1_code": ["N1", "N2", "N3", "N4", "N5", "N6"],
            "code_hasc": ["XX.AA", None, "XX.GG", "XX.DD", "XX.EE", None],
            "iso_3166_2": ["XX-AA", "XX-BB", "XX-GX", "XX-DD", "XX-EE", "XX-ZZ"],
        }
    )
    return m2, gadm, ne


def test_regions_match_by_hasc_then_iso_and_never_by_name() -> None:
    m2, gadm, ne = _frames()
    out = match_regions(m2, gadm, ne).set_index("region_gid")
    assert out.loc["X.1_1", ["ne_adm1_code", "method", "status"]].tolist() == [
        "N1",
        "hasc",
        "matched",
    ]
    assert out.loc["X.2_1", ["ne_adm1_code", "method", "status"]].tolist() == [
        "N2",
        "iso_3166_2",
        "matched",
    ]  # HASC is NA, ISO is exact
    assert (
        out.loc["X.6_1", "status"] == "unmatched"
    )  # NA codes on both sides: a name would never be used
    ne2 = ne.copy()
    ne2.loc[ne2["adm1_code"] == "N5", "name"] = "Alpha"
    assert "name" not in match_regions(m2, gadm, ne2).columns


def test_unmatched_ambiguous_and_shared_are_reported() -> None:
    m2, gadm, ne = _frames()
    ne = pd.concat(
        [ne, pd.DataFrame({"adm1_code": ["N7"], "code_hasc": ["XX.DD"], "iso_3166_2": ["XX-D7"]})],
        ignore_index=True,
    )  # two units with one HASC
    ne.loc[ne["adm1_code"] == "N5", ["code_hasc", "iso_3166_2"]] = [
        "XX.ZZZ",
        "XX-ZZZ",
    ]  # X.5_1 has no exact counterpart
    gadm.loc[gadm["GID_1"] == "X.3_1", "HASC_1"] = "XX.AA"  # two M2 regions point to N1
    out = match_regions(m2, gadm, ne).set_index("region_gid")
    assert out.loc["X.4_1", "status"] == "ambiguous"
    assert out.loc["X.5_1", "status"] == "unmatched"
    assert out.loc["X.1_1", "status"] == "shared" and out.loc["X.3_1", "status"] == "shared"
