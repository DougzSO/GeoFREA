"""The configuration-scope matrix is generated from the code and never typed by hand (COMMAND 309)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _generator():
    spec = importlib.util.spec_from_file_location("render_config_scope_matrix", REPO / "scripts" / "maintenance" / "render_config_scope_matrix.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.unit
def test_the_committed_matrix_is_the_one_the_code_generates():
    gen = _generator()
    assert gen.OUTPUT.read_text(encoding="utf-8") == gen.render()


@pytest.mark.unit
def test_every_registered_phase_that_reads_a_configuration_key_appears_in_the_matrix_and_the_removed_sampler_does_not():
    from geofrea.core.config_fingerprint import PHASE_CONFIG_SCOPE

    gen = _generator()
    rows = gen.rows()
    readers = {phase for _key, direct, _a, _d in rows for phase in direct}
    assert readers == {phase for phase, files in PHASE_CONFIG_SCOPE.items() if any(files.values())}
    assert not any("sampler" in key for key, *_ in rows)


@pytest.mark.unit
def test_a_section_read_by_f6_makes_its_consumers_stale_and_a_section_of_the_fleet_phase_does_not_reach_f6():
    gen = _generator()
    by_key = {key: (direct, downstream) for key, direct, _a, downstream in gen.rows()}
    direct, _downstream = by_key["experiments.uncertain_parameters"]
    assert "lcoe_modeling" in direct
    fleet = [v for k, v in by_key.items() if k.startswith("fleet_risk.")]
    assert fleet and all("lcoe_modeling" not in d for d, _ in fleet)
