"""The committed reference vectors of the browser LCOE kernel are the ones the Python kernel of F6 writes today (V3-13, action 5).

If `lcoe_block`, `build_scenarios` or the reduced form changes, the regenerated vectors differ from `web/tests/fixtures`, this test fails, and
the site must be checked against the new vectors before the change is accepted.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "web" / "tests" / "fixtures" / "lcoe_reference_vectors.json"


def _regenerate(target: Path) -> dict:
    spec = importlib.util.spec_from_file_location(
        "write_reference_vectors", ROOT / "scripts" / "platform" / "write_reference_vectors.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main(target)
    return json.loads(target.read_text(encoding="utf-8"))


def test_the_committed_vectors_are_what_the_python_kernel_writes(tmp_path) -> None:
    fresh = _regenerate(tmp_path / "vectors.json")
    old = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert fresh["labels"] == old["labels"] and fresh["ranges"] == old["ranges"]
    assert fresh["cells"] == old["cells"]  # the inputs are exact
    assert fresh["parameters"] == old["parameters"]
    assert fresh["bins"]["columns"] == old["bins"]["columns"]
    assert np.allclose(
        np.array(fresh["bins"]["rows"], dtype=object)[:, 2:].astype(float),
        np.array(old["bins"]["rows"], dtype=object)[:, 2:].astype(float),
        rtol=1e-12,
        atol=0,
    )
    assert np.allclose(fresh["lcoe"], old["lcoe"], rtol=1e-12, atol=0), (
        "the kernel of F6 changed: check the site"
    )
    for label, curve in old["curves"].items():
        for key in ("lcoe", "cum_gw", "cum_twh"):
            assert np.allclose(fresh["curves"][label][key], curve[key], rtol=1e-12, atol=0), (
                f"{label} {key}"
            )


def test_a_change_of_the_kernel_would_be_seen(tmp_path, monkeypatch) -> None:
    """The comparison is sensitive: a kernel that drops the degradation term gives vectors that differ from the committed ones."""
    from geofrea_platform import reduced

    real = reduced.energy_annuity
    monkeypatch.setattr(reduced, "energy_annuity", lambda r, d, n: real(r, 0.0 * np.asarray(d), n))
    fresh = _regenerate(tmp_path / "broken.json")
    old = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert not np.allclose(fresh["curves"]["S16"]["lcoe"], old["curves"]["S16"]["lcoe"], rtol=1e-12)


@pytest.mark.parametrize("label", ["S00", "S15", "S16"])
def test_the_presets_are_inside_the_ranges(label) -> None:
    doc = json.loads(COMMITTED.read_text(encoding="utf-8"))
    p = doc["parameters"][doc["labels"].index(label)]
    for key, (lo, hi) in doc["ranges"].items():
        assert lo <= p[key] <= hi
