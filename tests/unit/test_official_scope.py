"""The official scope (METHODOLOGY M-F7-13): it agrees with the configuration, and a partial execution is never a complete official round."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

import main
from geofrea.config_models.audit import AuditConfig
from geofrea.core import official_scope
from geofrea.core import paths as core_paths
from geofrea.core import preregistration as prereg
from geofrea.core.orchestrator import phase_graph
from geofrea.core.schemas import ResolutionsConfig
from geofrea.land_eligibility.scenarios import LAND_SCENARIOS

REPO_ROOT = Path(__file__).resolve().parents[2]
SCOPE = official_scope.load_scope()


def _yaml(name: str) -> dict:
    return yaml.safe_load((REPO_ROOT / "config" / name).read_text(encoding="utf-8"))


def _problems(statuses=None, **kw):
    done = {iso: dict.fromkeys(SCOPE["phases"], "success") for iso in SCOPE["countries"]}
    args = {"official": True, "scale": "0p05deg", "f4_chain": "auto", "technologies": ("solar", "wind"), "preregistration_error": lambda _iso: None}
    return official_scope.round_problems(SCOPE, done if statuses is None else statuses(done), **{**args, **kw})


@pytest.mark.unit
def test_the_scope_agrees_with_the_configuration_that_the_phases_read():
    matrix, evaluation, acquisition = SCOPE["matrix"], _yaml("climate_evaluation.yaml"), _yaml("climate_acquisition.yaml")
    assert set(SCOPE["phases"]) == set(prereg.SCIENTIFIC_PHASES)
    assert matrix["gcms"] == evaluation["gcms"] == acquisition["gcms"]
    assert matrix["ssps"] == evaluation["ssps"] == acquisition["scenarios"]
    assert matrix["ghms"] == evaluation["ghms"] and matrix["reference_member"] == evaluation["reference_member"]
    assert matrix["land_scenarios"] == list(LAND_SCENARIOS)
    assert matrix["fleet_scenarios"] == list(_yaml("supply_gap.yaml")["scenario_statuses"])
    assert SCOPE["technologies"] == _yaml("settings.yaml")["run"]["technologies"]
    parameters = json.loads((REPO_ROOT / "config" / "parameters.json").read_text(encoding="utf-8"))
    assert set(SCOPE["countries"]) == set(parameters["countries"]) - {"ZZZ"}


@pytest.mark.unit
def test_three_target_phases_cover_the_whole_scope_and_no_drawing_phase_feeds_it():
    audit = AuditConfig.model_validate(_yaml("audit.yaml"))
    specs = main._build_phase_specs(ResolutionsConfig(suitability=0.01), 100.0, audit, ("solar", "wind"))
    graph = phase_graph(specs)
    needed, stack = set(), ["climate_evaluation", "external_validation", "hazard_context"]
    while stack:
        name = stack.pop()
        if name not in needed:
            needed.add(name)
            stack += graph[name]
    assert needed == set(SCOPE["phases"])


@pytest.mark.unit
def test_a_whole_official_round_is_complete():
    assert _problems() == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "statuses, kw, expected",
    [
        (lambda d: {"PRT": d["PRT"]}, {}, "BRA: not run"),
        (lambda d: {**d, "IND": {**d["IND"], "climate_evaluation": "skipped_upstream_failed"}}, {}, "IND: phases without success: climate_evaluation"),
        (lambda d: {**d, "BRA": {k: v for k, v in d["BRA"].items() if k != "external_validation"}}, {}, "external_validation"),
        (None, {"official": False}, "not official"),
        (None, {"scale": "0p1deg"}, "scale"),
        (None, {"f4_chain": "v1"}, "forcing chain"),
        (None, {"technologies": ("solar",)}, "technologies"),
        (None, {"preregistration_error": lambda iso: "differs from the tag"}, "differs from the tag"),
    ],
)
def test_a_partial_or_different_execution_is_not_a_complete_round(statuses, kw, expected):
    problems = _problems(statuses, **kw)
    assert problems and expected in " ".join(problems)


@pytest.mark.unit
def test_the_declaration_records_completeness_and_the_memory_of_the_run(tmp_path):
    record = official_scope.memory_record(0.5, True, REPO_ROOT / "config" / "memory_budget.json")
    path = official_scope.write_round(tmp_path, ["BRA: not run in this invocation"], {"memory": record})
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["complete"] is False and written["memory"]["max_batch_gb"] == 0.5 and written["memory"]["phase_caps_mb"]
    assert json.loads(official_scope.write_round(tmp_path, [], {}).read_text(encoding="utf-8"))["complete"] is True


def _world(tmp_path):
    """Manifests and F7 products of the three countries, as a finished round leaves them."""
    matrix = SCOPE["matrix"]
    manifests, statuses = {}, {}
    for iso in SCOPE["countries"]:
        folder = core_paths.output_dir(iso, "climate_evaluation", "data", outputs=tmp_path)
        folder.mkdir(parents=True)
        columns = {"gcm": [*matrix["gcms"], "m0"], "ssp": matrix["ssps"], "ghm": matrix["ghms"], "land_scenario": matrix["land_scenarios"], "fleet_scenario": matrix["fleet_scenarios"]}
        size = max(len(v) for v in columns.values())
        pd.DataFrame({k: (v * size)[:size] for k, v in columns.items()}).to_parquet(folder / f"f7_members_{iso}.parquet")
        (folder / f"f7_provenance_{iso}.json").write_text(json.dumps({"official_eligible": False, "status": "provisional"}), encoding="utf-8")
        product = folder / f"f7_members_{iso}.parquet"
        artifact = SimpleNamespace(phase="climate_evaluation", run_id="r1", sha256=hashlib.sha256(product.read_bytes()).hexdigest(), path=SimpleNamespace(resolve=lambda p=product: p))
        entry = SimpleNamespace(status="success", config_fingerprint="c", code_fingerprint="k", started_at="a", finished_at="b", peak_rss_mb=1.0, memory_cap_mb=2.0, peak_over_cap=None, environment={"max_batch_gb": "0.5", "invocation_id": "earlier"})
        manifests[iso] = SimpleNamespace(phases=dict.fromkeys(SCOPE["phases"], entry), artifacts={"climate_evaluation": artifact})
        statuses[iso] = dict.fromkeys(SCOPE["phases"], "success")
    return manifests, statuses


def _finalize(tmp_path, manifests, statuses, invocation_id="now", **kw):
    args = {"official": True, "scale": "0p05deg", "f4_chain": "auto", "technologies": ("solar", "wind"), "preregistration_error": lambda _iso: None}
    problems, path = official_scope.finalize_round(SCOPE, tmp_path, statuses, manifests, {"invocation_id": invocation_id}, **{**args, **kw})
    return problems, json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.unit
def test_only_a_round_that_passes_every_check_publishes_official_products(tmp_path):
    manifests, statuses = _world(tmp_path)
    problems, declared = _finalize(tmp_path, manifests, statuses)
    assert problems == [] and declared["complete"] is True
    official = tmp_path / "official" / "now"
    copies = {p: p.read_bytes() for p in official.rglob("*") if p.is_file()}
    assert json.loads((official / "PRT" / "climate_evaluation" / "f7_provenance_PRT.json").read_text(encoding="utf-8"))["official_eligible"] is True
    # a resumed phase keeps the record of its own execution
    assert declared["execution"]["BRA"]["climate_forcing"]["invocation_id"] == "earlier"
    working = core_paths.output_dir("PRT", "climate_evaluation", "data", outputs=tmp_path) / "f7_provenance_PRT.json"
    stamped = json.loads(working.read_text(encoding="utf-8"))
    assert stamped["official_eligible"] is False and stamped["round"]["invocation_id"] == "now"
    # a later partial run declares itself incomplete and leaves the official products as they are
    problems, declared = _finalize(tmp_path, manifests, {"PRT": statuses["PRT"]}, invocation_id="later")
    assert problems and declared["complete"] is False and not (tmp_path / "official" / "later").exists()
    assert {p: p.read_bytes() for p in official.rglob("*") if p.is_file()} == copies


@pytest.mark.unit
@pytest.mark.parametrize("damage", ["changed_artifact", "no_fingerprint", "missing_member", "run_failed"])
def test_a_round_is_not_complete_when_a_product_or_the_matrix_is_not_verified(tmp_path, damage):
    manifests, statuses = _world(tmp_path)
    members = core_paths.output_dir("IND", "climate_evaluation", "data", outputs=tmp_path) / "f7_members_IND.parquet"
    kw = {}
    if damage == "changed_artifact":
        members.write_bytes(members.read_bytes() + b" ")
    elif damage == "no_fingerprint":
        entry = SimpleNamespace(**{**vars(manifests["IND"].phases["fleet_risk"]), "code_fingerprint": None})
        manifests["IND"].phases = {**manifests["IND"].phases, "fleet_risk": entry}
    elif damage == "missing_member":
        table = pd.read_parquet(members)
        table[table.gcm != SCOPE["matrix"]["gcms"][0]].to_parquet(members)
        manifests["IND"].artifacts["climate_evaluation"].sha256 = hashlib.sha256(members.read_bytes()).hexdigest()
    else:
        kw = {"run_failed": True}
    problems, declared = _finalize(tmp_path, manifests, statuses, **kw)
    assert problems and declared["complete"] is False and not (tmp_path / "official").exists()
