"""M3 in the orchestrator, the fingerprints and the pre-registered subset; isolation of F3, F5 and F6 from the fleet; M1, M2 and F1 to F6 contracts untouched."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

import main
from geofrea.core import code_fingerprint, config_fingerprint, preregistration
from geofrea.core.schemas import ResolutionsConfig

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "geofrea"


def _audit():
    from tests.unit.test_main import _audit_config

    return _audit_config()


def test_phase_is_declared_and_preregistered():
    specs = {
        s.name: s
        for s in main._build_phase_specs(ResolutionsConfig(suitability=0.01), 100.0, _audit())
    }
    spec = specs["adaptive_expansion"]
    assert spec.preregistered is True  # a real run is refused before the tag `prereg-v2` exists
    assert {"supply_gap", "fleet_risk", "lcoe_modeling", "technical_potential"} <= set(
        spec.requires
    )
    assert spec.produces == frozenset({"adaptive_expansion"})
    assert list(specs).index("adaptive_expansion") > list(specs).index("supply_gap")


def test_configuration_and_code_are_fingerprinted_and_in_the_subset():
    assert config_fingerprint.CONFIG_FILES["adaptive_expansion"] == "adaptive_expansion.yaml"
    assert "adaptive_expansion" in config_fingerprint.PHASE_CONFIG_SCOPE
    assert code_fingerprint.PHASE_CODE_ROOTS["adaptive_expansion"] == ("adaptive_expansion",)
    assert ("adaptive_expansion", ("*",)) in preregistration.SUBSET
    assert (REPO / "config" / "adaptive_expansion.yaml").is_file()


def test_registered_configuration_has_no_forbidden_decision_rule():
    cfg = yaml.safe_load((REPO / "config" / "adaptive_expansion.yaml").read_text(encoding="utf-8"))
    assert cfg["rules"] == ["B0", "I"] and cfg["pooling_modes"] == ["P0", "P1"]
    assert cfg["demand_scenario"] == "supply_only_counterfactual"
    forbidden = {
        "epsilon",
        "lambda",
        "weights",
        "cvar",
        "gamma_budget",
        "mga",
        "voll",
        "solver",
        "delta",
        "threshold",
        "low_risk",
    }
    assert not forbidden & {k.lower() for k in cfg}


def test_no_solver_dependency_and_no_forbidden_imports():
    banned = {"scipy", "pulp", "cvxpy", "ortools", "pyomo", "gurobipy", "mip", "highspy"}
    for f in (SRC / "adaptive_expansion").glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            assert not banned & set(names), (f.name, names)
    # no GEM table is read directly: only the contractual outputs of M1
    for f in (SRC / "adaptive_expansion").glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "geofrea.data_acquisition" not in text and "gem_canonical" not in text.replace(
            "gem_unit_id", ""
        )


def test_f3_f5_f6_do_not_read_the_fleet():
    """Evidence of D5: the potential of F5 is gross, because nothing upstream of it reads a fleet table (METHODOLOGY V-06)."""
    pattern = re.compile(
        r"fleet_risk|supply_gap|adaptive_expansion|gem_canonical|gem_units|GEM_UNITS", re.IGNORECASE
    )
    for pkg in ("land_eligibility", "technical_potential", "lcoe_modeling", "siting_layers"):
        for f in (SRC / pkg).rglob("*.py"):
            hits = [
                ln
                for ln in f.read_text(encoding="utf-8").splitlines()
                if pattern.search(ln) and not ln.lstrip().startswith(("#", '"""', "'"))
            ]
            code = [ln for ln in hits if re.match(r"\s*(from|import)\s", ln)]
            assert not code, (str(f), code)


def test_m1_m2_do_not_import_m3():
    for pkg in (
        "fleet_risk",
        "supply_gap",
        "land_eligibility",
        "technical_potential",
        "lcoe_modeling",
        "climate_forcing_v2",
    ):
        for f in (SRC / pkg).rglob("*.py"):
            assert "adaptive_expansion" not in f.read_text(encoding="utf-8"), str(f)
