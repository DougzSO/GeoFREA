"""Synthetic tests of scripts/data/build_gem_canonical.py (M-M1-01, OQ-120). No real GEM data is read."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "data" / "build_gem_canonical.py"
spec = importlib.util.spec_from_file_location("build_gem_canonical", SCRIPT)
bgc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bgc)

COUNTRIES = {"AAA": "Alpha", "BBB": "Beta"}
HEADER = [
    "Type",
    "Country/area",
    "Plant / Project name",
    "Unit / Phase name",
    "Capacity (MW)",
    "Status",
    "Start year",
    "Retired year",
    "Technology",
    "Associated storage",
    "Country/area 1 (hydropower only)",
    "Country/area 2 (hydropower only)",
    "Country/area 1 Capacity (MW) (hydropower only)",
    "Country/area 2 Capacity (MW) (hydropower only)",
    "River / Watercourse (hydropower only)",
    "Latitude",
    "Longitude",
    "Location accuracy",
    "Subnational unit (state, province)",
    "GEM location ID",
    "GEM unit/phase ID",
    "GEM.Wiki URL",
]


def row(
    unit,
    typ="hydropower",
    country="Alpha",
    tech="run-of-river",
    status="operating",
    mw=10.0,
    c1=None,
    c2=None,
    storage=None,
):
    d = dict.fromkeys(HEADER)
    d.update(
        {
            "Type": typ,
            "Country/area": country,
            "Plant / Project name": f"P{unit}",
            "Unit / Phase name": 1,
            "Capacity (MW)": mw,
            "Status": status,
            "Start year": 2000,
            "Technology": tech,
            "Associated storage": storage,
            "Country/area 1 (hydropower only)": c1,
            "Country/area 2 (hydropower only)": c2,
            "Latitude": 1.0,
            "Longitude": 2.0,
            "Location accuracy": "exact",
            "GEM location ID": f"L{unit}",
            "GEM unit/phase ID": f"G{unit}",
        }
    )
    return d


def write_xlsx(path: Path, rows: list[dict]) -> Path:
    """Synthetic source as `.csv` (the reader's test seam), so the tests do not depend on openpyxl."""
    out = path.with_suffix(".csv")
    pd.DataFrame(rows, columns=HEADER).to_csv(out, index=False)
    return out


def test_real_xlsx_reader_roundtrip(tmp_path):
    pytest.importorskip(
        "openpyxl"
    )  # installed by the [data] extra, which the CI unit job installs; see test_data_extra_is_installed
    p = tmp_path / "g.xlsx"
    with pd.ExcelWriter(p) as w:
        pd.DataFrame([row(1)], columns=HEADER).to_excel(
            w, sheet_name="Power facilities", index=False
        )
    assert list(bgc.build_table(p, COUNTRIES)[0]["gem_unit_id"]) == ["G1"]


@pytest.fixture
def rows():
    return [
        row(1, tech="conventional storage"),
        {
            **row(2, tech="unknown", status="announced"),
            "Unit / Phase name": "Phase A",
        },  # mixed int/str unit names, as in the real xlsx
        row(3, tech=None, status="cancelled"),
        row(4, tech="pumped storage", country="Beta"),
        row(5, tech="conventional and run-of-river"),
        row(6, typ="utility-scale solar", tech="PV", status="pre-construction"),
        row(7, typ="wind", tech="Onshore", country="Beta", status="shelved"),
        row(8, typ="coal", tech="x"),
        row(9, country="Gamma"),
        row(10, country="Gamma", c1="Gamma", c2="Alpha", tech="conventional storage"),
    ]


def test_scope_all_statuses_kept_and_other_types_excluded(tmp_path, rows):
    df = bgc.build_table(write_xlsx(tmp_path / "g.xlsx", rows), COUNTRIES)[0]
    assert set(df["gem_unit_id"]) == {
        "G1",
        "G2",
        "G3",
        "G4",
        "G5",
        "G6",
        "G7",
        "G10",
    }  # no coal, no foreign unit
    assert set(df["status"]) >= {"cancelled", "shelved"}  # nothing dropped by status
    assert (
        df.set_index("gem_unit_id").loc["G6", "in_m1_scope"]
        and not df.set_index("gem_unit_id").loc["G7", "in_m1_scope"]
    )


def test_hydro_typology_preserves_unknown_and_raw(tmp_path, rows):
    df = bgc.build_table(write_xlsx(tmp_path / "g.xlsx", rows), COUNTRIES)[0].set_index(
        "gem_unit_id"
    )
    assert df.loc["G1", "hydro_typology"] == "reservoir"
    assert df.loc["G2", "hydro_typology"] == "unknown"
    assert df.loc["G3", "hydro_typology"] == "unknown" and pd.isna(df.loc["G3", "technology_raw"])
    assert df.loc["G5", "hydro_typology"] == "mixed_reservoir_run_of_river"
    assert pd.isna(df.loc["G6", "hydro_typology"])  # solar has none


def test_unseen_hydro_label_stops_the_build(tmp_path, rows):
    rows.append(row(11, tech="tidal barrage"))
    with pytest.raises(bgc.GemCanonicalError, match="unseen hydro"):
        bgc.build_table(write_xlsx(tmp_path / "g.xlsx", rows), COUNTRIES)[0]


def test_binational_unit_kept_with_null_iso_when_only_second_country_in_scope(tmp_path, rows):
    df = bgc.build_table(write_xlsx(tmp_path / "g.xlsx", rows), COUNTRIES)[0].set_index(
        "gem_unit_id"
    )
    assert df.loc["G10", "is_binational"] and pd.isna(df.loc["G10", "country_iso3"])


def test_has_storage_is_not_produced_and_raw_field_kept(tmp_path, rows):
    df = bgc.build_table(write_xlsx(tmp_path / "g.xlsx", rows), COUNTRIES)[0]
    assert "has_storage" not in df.columns and "associated_storage_raw" in df.columns


def test_duplicate_unit_id_stops_the_build(tmp_path, rows):
    rows.append(row(1))
    with pytest.raises(bgc.GemCanonicalError, match="unique"):
        bgc.build_table(write_xlsx(tmp_path / "g.xlsx", rows), COUNTRIES)[0]


OTHER = "Other IDs (unit/phase)"
TZ = "TZ-[0-9]+"  # synthetic pattern of the tests: the real TZ ID format is not documented in the xlsx


def with_other_ids(tmp_path, rows, ids):
    df = pd.DataFrame(rows, columns=[*HEADER, OTHER])
    df[OTHER] = ids
    p = tmp_path / "g.csv"
    df.to_csv(p, index=False)
    return p


def test_license_unassigned_when_the_other_ids_column_is_absent(tmp_path, rows):
    out = tmp_path / "out"
    m = bgc.build(write_xlsx(tmp_path / "g.xlsx", rows), out, COUNTRIES)
    df = pd.read_parquet(out / "gem_canonical_units.parquet")
    assert (df["license_record"] == "unassigned").all()
    assert "absent" in m["license"]["rule_applied"]
    assert m["license"]["record_level_separation"] is False and m["license"][
        "records_unassigned"
    ] == len(df)
    assert len(pd.read_parquet(out / "gem_canonical_units_unassigned.parquet")) == len(df)
    assert len(pd.read_parquet(out / "gem_canonical_units_cc_by_nc.parquet")) == 0


def test_present_column_without_pattern_stops_the_build(tmp_path, rows):
    p = with_other_ids(tmp_path, rows, [None] * len(rows))
    with pytest.raises(bgc.GemCanonicalError, match="tz-id-pattern"):
        bgc.build_table(p, COUNTRIES)


def test_license_by_tz_id_whole_record_and_names_are_never_used(tmp_path, rows):
    rows[5]["Plant / Project name"] = "TZ-7-8 solar"  # a name that looks like an identifier
    ids = [None] * len(rows)
    ids[0], ids[5], ids[1], ids[4] = "G-1; TZ-123", "OTHER-9", "see TZ list", "ABC-1"
    p = with_other_ids(tmp_path, rows, ids)
    df, reason = bgc.build_table(p, COUNTRIES, TZ)
    lic = df.set_index("gem_unit_id")["license_record"]
    assert lic["G1"] == "CC-BY-NC-4.0"  # TZ ID: the whole record
    assert lic["G6"] == "CC-BY-4.0"  # no TZ ID, even with TZ in the plant name
    assert (
        lic["G2"] == "unassigned"
    )  # mentions TZ without matching the identifier pattern: ambiguous
    assert lic["G5"] == "CC-BY-4.0" and lic["G3"] == "CC-BY-4.0"  # other IDs / empty cell
    assert "present" in reason


def test_partitions_are_disjoint_and_complete(tmp_path, rows):
    ids = [None] * len(rows)
    ids[0], ids[1] = "TZ-1", "TZ list"
    out = tmp_path / "out"
    m = bgc.build(with_other_ids(tmp_path, rows, ids), out, COUNTRIES, TZ)
    parts = [
        pd.read_parquet(out / f"gem_canonical_units_{t}.parquet")
        for t in ("cc_by", "cc_by_nc", "unassigned")
    ]
    allids = [i for d in parts for i in d["gem_unit_id"]]
    assert sorted(allids) == sorted(
        pd.read_parquet(out / "gem_canonical_units.parquet")["gem_unit_id"]
    )
    assert len(allids) == len(set(allids)) and list(parts[1]["gem_unit_id"]) == ["G1"]
    assert (
        m["license"]["record_level_separation"] is False and m["license"]["records_unassigned"] == 1
    )


def test_existing_artifacts_are_never_overwritten_and_plan_writes_nothing(tmp_path, rows):
    x = write_xlsx(tmp_path / "g.xlsx", rows)
    out = tmp_path / "out"
    pl = bgc.plan(x, COUNTRIES)
    assert not out.exists() and pl["rows"] == 8
    bgc.build(x, out, COUNTRIES)
    with pytest.raises(bgc.GemCanonicalError, match="never overwritten"):
        bgc.build(x, out, COUNTRIES)


def test_manifest_hashes_match_files_and_tables_are_reproducible(tmp_path, rows):
    x = write_xlsx(tmp_path / "g.xlsx", rows)
    m1 = bgc.build(x, tmp_path / "a", COUNTRIES)
    m2 = bgc.build(x, tmp_path / "b", COUNTRIES)
    name = "gem_canonical_units.parquet"
    assert (
        m1["outputs"][name]["sha256"]
        == bgc.sha256_file(tmp_path / "a" / name)
        == m2["outputs"][name]["sha256"]
    )
    assert m1["input"]["sha256"] == bgc.sha256_file(x)
    assert json.loads((tmp_path / "a" / "manifest.json").read_text())["rows"] == m1["rows"]


def test_data_extra_is_installed_in_ci():
    """The real-xlsx reader test above must run, not skip, where the [data] extra is installed (the CI unit job)."""
    import os

    if os.environ.get("CI"):
        import openpyxl  # noqa: F401  (fails in CI if the extra is not installed)


def test_failed_build_leaves_no_partial_artifacts(tmp_path, rows, monkeypatch):
    x = write_xlsx(tmp_path / "g.xlsx", rows)
    out = tmp_path / "out"

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", boom)
    with pytest.raises(RuntimeError):
        bgc.build(x, out, COUNTRIES)
    assert not out.exists()  # the final directory only appears on success


def crosswalk(tmp_path, pairs, name="cw.csv"):
    p = tmp_path / name
    pd.DataFrame(pairs, columns=["GEM unit/phase ID", OTHER]).to_csv(p, index=False)
    return p


def test_crosswalk_enriches_only_licence_by_unit_id(tmp_path, rows):
    x = write_xlsx(tmp_path / "g.xlsx", rows)
    cw = crosswalk(tmp_path, [("G1", "TZ-5"), ("G2", "OTHER-1"), ("G6", None)])
    df, reason = bgc.build_table(x, COUNTRIES, TZ, [cw])
    lic = df.set_index("gem_unit_id")["license_record"]
    assert lic["G1"] == "CC-BY-NC-4.0" and lic["G2"] == "CC-BY-4.0" and lic["G6"] == "CC-BY-4.0"
    assert lic["G3"] == "unassigned" and lic["G4"] == "unassigned"  # absent from the crosswalk
    assert "crosswalk" in reason
    base = bgc.build_table(x, COUNTRIES)[0]
    cols = [c for c in base.columns if c not in ("license_record", "other_ids_raw")]
    pd.testing.assert_frame_equal(base[cols], df[cols])  # analytic rows unchanged


def test_crosswalk_conflict_and_missing_columns_stop_the_build(tmp_path, rows):
    x = write_xlsx(tmp_path / "g.xlsx", rows)
    bad = crosswalk(tmp_path, [("G1", "TZ-5"), ("G1", "OTHER")])
    with pytest.raises(bgc.GemCanonicalError, match="different"):
        bgc.build_table(x, COUNTRIES, TZ, [bad])
    nocol = tmp_path / "n.csv"
    pd.DataFrame({"a": [1]}).to_csv(nocol, index=False)
    with pytest.raises(bgc.GemCanonicalError, match="no sheet"):
        bgc.build_table(x, COUNTRIES, TZ, [nocol])


def test_crosswalk_recorded_in_manifest(tmp_path, rows):
    x = write_xlsx(tmp_path / "g.xlsx", rows)
    cw = crosswalk(tmp_path, [("G1", "TZ-5")])
    m = bgc.build(
        x, tmp_path / "o", COUNTRIES, TZ, [cw], [{"release": "r", "url": "u", "date": "d"}]
    )
    assert m["license_crosswalks"][0]["sha256"] == bgc.sha256_file(cw)
    assert m["license_crosswalks"][0]["release"] == "r"
    assert m["license"]["record_level_separation"] is False
