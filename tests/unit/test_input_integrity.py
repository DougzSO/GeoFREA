"""The integrity gate of the pinned raw inputs (METHODOLOGY M-F4-09): the verifier, the manifests of `config/raw_inputs/` and its wiring in `main.py`."""

from __future__ import annotations

import collections
import hashlib
import json
import os
from pathlib import Path

import pytest

import main
from geofrea.core import input_integrity as gate
from geofrea.core.code_fingerprint import PHASE_CODE_ROOTS, closure_modules
from geofrea.core.config_fingerprint import CONFIG_FILES
from geofrea.core.orchestrator import PhaseSpec

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _entry(rel: str, data: bytes, phases, **extra) -> dict:
    return {"path": rel, "root": "data", "class": "computational", "bytes": len(data), "sha256": _sha(data), "source": "s", "phases": list(phases),
            "purpose": "p", "coverage": "complete", "baseline": "historical", "validation_status": "t", **extra}


@pytest.fixture
def tree(tmp_path):
    """A data root with two inputs of XXX, one shared by two phases, and its manifests."""
    data, manifests = tmp_path / "data", tmp_path / "manifests"
    files = {"raw/a/XXX.tif": (b"a" * 100, ["grid_alignment", "siting_layers"]), "raw/b/XXX.shp": (b"b" * 50, ["land_eligibility"])}
    for rel, (content, _) in files.items():
        (data / rel).parent.mkdir(parents=True, exist_ok=True)
        (data / rel).write_bytes(content)
    manifests.mkdir()
    entries = [_entry(rel, content, phases) for rel, (content, phases) in files.items()]
    discovery = [{"phases": ["land_eligibility"], "glob": "raw/b/XXX.*"}]
    (manifests / "XXX.json").write_text(json.dumps({"entries": entries, "discovery": discovery}), encoding="utf-8")
    (manifests / "common.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    return data, manifests


def _verifier(tree, mode="full"):
    data, manifests = tree
    return gate.InputVerifier(data_root=data, mode=mode, manifest_dir=manifests)


@pytest.mark.unit
def test_the_pinned_files_pass_and_a_file_shared_by_phases_is_read_once(tree):
    verifier = _verifier(tree)
    first = verifier.verify("XXX", ["grid_alignment"])
    again = verifier.verify("XXX", ["siting_layers"])
    assert (first.files, first.read) == (1, 1) and (again.files, again.read) == (1, 0)


@pytest.mark.unit
@pytest.mark.parametrize("content", [b"c" * 100, b"a" * 101])
def test_a_different_content_is_refused_with_both_hashes_and_the_consumer(tree, content):
    (tree[0] / "raw/a/XXX.tif").write_bytes(content)
    with pytest.raises(gate.InputGateError) as error:
        _verifier(tree).verify("XXX", ["siting_layers"])
    message = str(error.value)
    assert "raw/a/XXX.tif" in message and _sha(b"a" * 100) in message and _sha(content) in message and "siting_layers" in message


@pytest.mark.unit
def test_the_metadata_cache_misses_a_change_that_keeps_size_and_date_and_the_full_mode_does_not(tree):
    path = tree[0] / "raw/a/XXX.tif"
    stat = path.stat()
    _verifier(tree, "cached").verify("XXX")
    path.write_bytes(b"c" * 100)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    report = _verifier(tree, "cached").verify("XXX")
    assert report.cached == 2 and "not a proof of content" in str(report)
    with pytest.raises(gate.InputGateError):
        _verifier(tree, "full").verify("XXX")


@pytest.mark.unit
def test_an_absent_file_and_a_file_the_manifest_does_not_list_are_refused(tree):
    (tree[0] / "raw/a/XXX.tif").unlink()
    (tree[0] / "raw/b/XXX.sbn").write_bytes(b"sidecar")
    with pytest.raises(gate.InputGateError) as error:
        _verifier(tree).verify("XXX")
    assert any("absent" in f for f in error.value.failures)
    assert any("XXX.sbn" in f and "not listed" in f for f in error.value.failures)


@pytest.mark.unit
def test_a_layer_of_the_registry_and_a_configured_file_must_be_listed(tree, tmp_path):
    other = tree[0] / "raw/other.tif"
    other.write_bytes(b"o")
    registry = tmp_path / "layer_registry.json"
    registry.write_text(json.dumps({"layers": [{"layer_name": "x", "path": "data:raw/other.tif"}]}), encoding="utf-8")
    for extra in ({"registry": registry}, {"configured": [("grid_alignment", other)]}):
        with pytest.raises(gate.InputGateError, match="not listed"):
            _verifier(tree).verify("XXX", ["grid_alignment"], **extra)


@pytest.mark.unit
def test_a_country_without_a_manifest_is_refused_and_the_plan_mode_reads_nothing(tree):
    with pytest.raises(gate.InputGateError, match="no input manifest"):
        _verifier(tree).verify("YYY")
    report = _verifier(tree, "plan").verify("YYY")
    assert report.files == report.read == 0


@pytest.mark.unit
def test_a_presence_entry_checks_existence_only(tree):
    data, manifests = tree
    doc = json.loads((manifests / "XXX.json").read_text(encoding="utf-8"))
    doc["entries"].append(_entry("raw/g.nc", b"global", ["external_inputs"], check="presence"))
    (manifests / "XXX.json").write_text(json.dumps(doc), encoding="utf-8")
    (data / "raw/g.nc").write_bytes(b"anything else")
    assert _verifier(tree).verify("XXX", ["external_inputs"]).presence_only == 1
    (data / "raw/g.nc").unlink()
    with pytest.raises(gate.InputGateError, match="absent"):
        _verifier(tree).verify("XXX", ["external_inputs"])


# -- the manifests of the repository --------------------------------------------------------------------------------------------------------------------


def _doc(name: str) -> dict:
    return gate.load_manifest(name)


@pytest.mark.unit
@pytest.mark.parametrize("iso", ["BRA", "IND", "PRT"])
def test_the_entries_of_a_thesis_country_are_complete_relative_and_classed(iso):
    entries = gate.entries_of(iso)
    assert entries and len({e["path"] for e in entries}) == len(entries)
    for e in entries:
        assert not Path(e["path"]).is_absolute() and ":" not in e["path"] and ".." not in e["path"]
        assert e["class"] in gate.GATED_CLASSES and e["baseline"] in ("historical", "prospective") and len(e["sha256"]) == 64
    assert {"data_acquisition", "data_quality_audit", "grid_alignment", "siting_layers", "land_eligibility", "external_inputs"} <= gate.gated_phases(iso)


@pytest.mark.unit
def test_cmip6_pins_the_registry_and_the_six_crops_and_only_checks_the_presence_of_the_72_global_files():
    for iso in ("BRA", "IND", "PRT"):
        cmip6 = [e for e in gate.entries_of(iso) if "cmip6" in e["path"]]
        globals_ = [e for e in cmip6 if e.get("check") == "presence"]
        hashed = [e["path"] for e in cmip6 if e.get("check") != "presence"]
        assert len(globals_) == 72 and all(e["phases"] == ["external_inputs"] for e in globals_)
        assert len(hashed) == 3 and sum(f"_historical_tas_{iso}.nc" in p for p in hashed) == 2
        assert sum(p.endswith("cmip6_registry.json") for p in hashed) == 1


@pytest.mark.unit
def test_w5e5_is_not_consumed_and_the_documents_are_not_gated():
    assert [n["id"] for n in _doc("common")["not_consumed"]] == ["w5e5_tasmax"]
    for name in ("common", "BRA", "IND", "PRT"):
        assert not any("w5e5/" in e["path"] for e in _doc(name)["entries"])
    documents = _doc("documents")["entries"]
    assert len(documents) == 176 and {e["class"] for e in documents} == {"document"}
    assert not any(e["class"] == "document" for iso in ("BRA", "IND", "PRT") for e in gate.entries_of(iso))


@pytest.mark.unit
def test_the_files_without_an_earlier_record_stay_prospective():
    """L-302: the files that no run or acquisition had hashed before 2026-12-14 are never presented as historical evidence."""
    found = collections.Counter()
    for iso in ("BRA", "IND", "PRT"):
        for e in gate.entries_of(iso):
            suffix = Path(e["path"]).suffix
            sidecar = suffix in (".dbf", ".prj", ".shx", ".cpg", ".sbn", ".sbx") and "GDW" not in e["path"] and "_shp/gadm41" not in e["path"]
            if sidecar or "/gem_solar_wind_" in e["path"] or "pvcz" in e["path"] or "conversion_indices" in e["path"]:
                assert e["baseline"] == "prospective", e["path"]
                found[iso] += 1
    assert set(found) == {"BRA", "IND", "PRT"} and all(n >= 24 for n in found.values())


@pytest.mark.unit
def test_the_gate_moves_no_phase_fingerprint():
    """The manifests are not configuration of a phase and no phase imports the verifier."""
    assert not any("raw_inputs" in name for name in CONFIG_FILES.values())
    for roots in PHASE_CODE_ROOTS.values():
        assert "core.input_integrity" not in {str(m) for m in closure_modules(roots)}


# -- the wiring in main.py ------------------------------------------------------------------------------------------------------------------------------


def _specs():
    nothing = lambda context: None
    return [
        PhaseSpec(name="grid_alignment", output_model=None, run=nothing, requires=frozenset(), produces=frozenset({"a"}), summarize=str),
        PhaseSpec(name="fleet_risk", output_model=None, run=nothing, requires=frozenset({"a"}), produces=frozenset({"b"}), preregistered=True, summarize=str),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("targets", "official", "mode"),
    [(["grid_alignment"], False, "cached"), (["grid_alignment"], True, "full"), (["fleet_risk"], False, "full")],
)
def test_the_preflight_is_full_when_official_and_on_the_phases_that_decide(monkeypatch, targets, official, mode):
    seen = []
    monkeypatch.setattr(main, "_verify_raw_inputs", lambda iso, phases: seen.append((main.INPUT_GATE_MODE, phases)) or gate.GateReport(mode=mode))
    monkeypatch.setattr(main, "INPUT_GATE_MODE", "cached")
    main._preflight_inputs("PRT", _specs(), targets, official)
    assert seen[0][0] == mode and "grid_alignment" in seen[0][1]


@pytest.mark.unit
def test_a_synthetic_country_is_exempt(monkeypatch):
    monkeypatch.setattr(main, "_verify_raw_inputs", lambda *a: pytest.fail("a synthetic country is not verified"))
    specs = _specs()
    main._preflight_inputs("ZZZ", specs, ["fleet_risk"], True)
    assert main._with_input_gates("ZZZ", specs) == specs


@pytest.mark.unit
def test_the_consuming_phases_of_a_real_country_carry_the_gate_so_the_plan_reports_the_check_as_pending():
    gated = {spec.name: spec.input_gate is not None for spec in main._with_input_gates("PRT", _specs())}
    assert gated == {"grid_alignment": True, "fleet_risk": True}


@pytest.mark.unit
def test_real_run_implies_official():
    args = main._parse_args(["PRT", "--real-run"])
    assert (args.official or args.real_run) is True
    assert main._parse_args(["PRT", "--official"]).official and not main._parse_args(["PRT"]).official
