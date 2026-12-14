"""The integrity gate of the pinned raw inputs (METHODOLOGY M-F4-09): the verifier, the manifests of `config/raw_inputs/` and its wiring in `main.py`."""

from __future__ import annotations

import collections
import hashlib
import json
import os
from pathlib import Path

import pytest
from pydantic import BaseModel

import main
from geofrea.core import input_integrity as gate
from geofrea.core.code_fingerprint import PHASE_CODE_ROOTS, closure_modules
from geofrea.core.config_fingerprint import CONFIG_FILES
from geofrea.core.orchestrator import Orchestrator, PhaseSpec

REPO_ROOT = Path(__file__).resolve().parents[2]


class _Aligned(BaseModel):
    pass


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
def test_no_hash_is_reused_between_processes_and_a_rewrite_with_the_same_size_and_date_is_found(tree):
    path = tree[0] / "raw/a/XXX.tif"
    stat = path.stat()
    _verifier(tree).verify("XXX")
    path.write_bytes(b"c" * 100)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    with pytest.raises(gate.InputGateError):
        _verifier(tree).verify("XXX")  # a new process
    assert not (tree[0] / "interim").exists()


def _acquired(tree) -> Path:
    """Mark the first input of XXX as fetched by data_acquisition."""
    path = tree[1] / "XXX.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"][0].update(acquired_by="data_acquisition", phases=["data_acquisition", "grid_alignment"])
    path.write_text(json.dumps(doc), encoding="utf-8")
    return tree[0] / "raw/a/XXX.tif"


@pytest.mark.unit
def test_an_absent_file_is_accepted_only_while_the_phase_that_fetches_it_is_pending(tree):
    _acquired(tree).unlink()
    report = _verifier(tree).verify("XXX", ["grid_alignment"], pending_acquisition=["data_acquisition"])
    assert report.deferred == 1 and "not verified yet" in str(report)
    with pytest.raises(gate.InputGateError, match="absent"):
        _verifier(tree).verify("XXX", ["grid_alignment"])
    (tree[0] / "raw/b/XXX.shp").unlink()  # not fetched by any phase
    with pytest.raises(gate.InputGateError, match="raw/b/XXX.shp: absent"):
        _verifier(tree).verify("XXX", pending_acquisition=["data_acquisition"])


@pytest.mark.unit
def test_a_pending_acquisition_never_accepts_a_present_file_that_differs(tree):
    _acquired(tree).write_bytes(b"c" * 100)
    with pytest.raises(gate.InputGateError, match="found"):
        _verifier(tree).verify("XXX", pending_acquisition=["data_acquisition"])


@pytest.mark.unit
def test_a_fetched_file_is_read_again_after_its_phase_ran(tree):
    path = _acquired(tree)
    verifier = _verifier(tree)
    verifier.verify("XXX")
    stat = path.stat()
    path.write_bytes(b"c" * 100)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    verifier.forget("XXX", "data_acquisition")
    with pytest.raises(gate.InputGateError):
        verifier.verify("XXX", ["data_acquisition"])


@pytest.mark.unit
def test_the_acquisition_marks_are_on_the_files_the_phase_fetches():
    fetched = ("raw/gadm/", "raw/gwa/", "raw/wdpa/", "raw/hydrosheds/")
    for iso in ("BRA", "IND", "PRT"):
        for e in gate.entries_of(iso):
            expected = e["path"].startswith(fetched) and "data_acquisition" in e["phases"]
            assert (e.get("acquired_by") == "data_acquisition") is expected, e["path"]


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
@pytest.mark.parametrize(("executing", "pending"), [(frozenset(), frozenset()), (frozenset({"data_acquisition"}), frozenset({"data_acquisition"}))])
def test_the_preflight_defers_only_what_an_executing_acquisition_phase_fetches(monkeypatch, executing, pending):
    seen = []
    monkeypatch.setattr(main, "_verify_raw_inputs", lambda iso, phases, waiting: seen.append((phases, waiting)) or gate.GateReport(mode="full"))
    main._preflight_inputs("PRT", _specs(), ["fleet_risk"], False, executing | {"grid_alignment"})
    assert seen == [(["fleet_risk", "grid_alignment"], pending)]


@pytest.mark.unit
def test_every_gated_phase_is_checked_before_it_executes_and_the_acquisition_also_after(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "_verify_raw_inputs", lambda iso, phases, waiting=frozenset(): seen.append((phases, waiting)) or "ok")
    monkeypatch.setattr(main, "shared_verifier", lambda _root: type("V", (), {"forget": lambda *a: seen.append("forget")})())
    monkeypatch.setattr(main, "data_root", lambda: REPO_ROOT)
    nothing = lambda context: None
    acquisition = PhaseSpec(name="data_acquisition", output_model=None, run=nothing, requires=frozenset(), produces=frozenset({"r"}), summarize=str)
    specs = {s.name: s for s in main._with_input_gates("PRT", [acquisition, *_specs()])}
    assert specs["grid_alignment"].execute_gate is not None and specs["grid_alignment"].output_gate is None
    specs["data_acquisition"].execute_gate()
    specs["data_acquisition"].output_gate()
    specs["grid_alignment"].execute_gate()
    assert seen == [
        (["data_acquisition"], frozenset({"data_acquisition"})),
        "forget",
        (["data_acquisition"], frozenset()),
        (["grid_alignment"], frozenset()),
    ]


@pytest.mark.unit
@pytest.mark.parametrize("failing", ["execute_gate", "output_gate"])
def test_a_refused_gate_fails_the_phase_and_no_consumer_runs(tmp_path, failing):
    def refuse():
        raise gate.InputGateError("XXX", ["raw/a: differs"])

    ran = []
    first = PhaseSpec(name="data_acquisition", output_model=None, requires=frozenset(), produces=frozenset({"a"}), summarize=str,
                      run=lambda context: ran.append("data_acquisition"), **{failing: refuse})
    second = PhaseSpec(name="grid_alignment", output_model=None, requires=frozenset({"a"}), produces=frozenset({"b"}), summarize=str,
                       run=lambda context: ran.append("grid_alignment"))
    orchestrator = Orchestrator(outputs_dir=tmp_path, country_code="XXX", country_params=None, target_phases=["grid_alignment"], rerun_phases=[],
                                run_id="r", methodology_version="0", dirty=False)
    results = orchestrator.run([first, second])
    assert results["data_acquisition"].status == "failed" and results["grid_alignment"].status == "skipped_upstream_failed"
    assert "grid_alignment" not in ran and (ran == []) is (failing == "execute_gate")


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


@pytest.mark.unit
@pytest.mark.parametrize("barrier", ["preflight", "resume_gate"])
def test_an_official_run_refuses_a_resumed_phase_whose_input_changed_with_the_same_size_and_date(tree, tmp_path, monkeypatch, barrier):
    data, manifests = tree
    (manifests / "PRT.json").write_bytes((manifests / "XXX.json").read_bytes())
    monkeypatch.setattr(gate, "MANIFEST_DIR", manifests)
    monkeypatch.setattr(gate, "_VERIFIERS", {})
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(data))
    ran = []

    def align(context):
        ran.append(context.country_code)
        path = context.outputs_dir / "aligned.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("computed from raw/a", encoding="utf-8")
        context.register_artifact("aligned", path, "1.0")
        return _Aligned()

    spec = PhaseSpec(name="grid_alignment", output_model=_Aligned, run=align, requires=frozenset(), produces=frozenset({"aligned"}), summarize=str)
    monkeypatch.setattr(main, "_build_phase_specs", lambda *_args: [spec])

    def official_run():
        return main.run_geofrea(
            "PRT", ["grid_alignment"], [], main.load_settings(main.SETTINGS_YAML).geospatial.resolutions, 100.0,
            main.load_audit_config(main.AUDIT_YAML), "run-id", False, official=True,
        )

    assert official_run()[0] and official_run()[0] and ran == ["PRT"]  # executed once, then resumed
    path = data / "raw/a/XXX.tif"
    stat = path.stat()
    path.write_bytes(b"c" * 100)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    gate._VERIFIERS.clear()  # the next invocation is a new process
    if barrier == "resume_gate":
        monkeypatch.setattr(main, "_preflight_inputs", lambda *_args: None)
    with pytest.raises(gate.InputGateError, match="raw/a/XXX.tif"):
        official_run()
    assert ran == ["PRT"]
