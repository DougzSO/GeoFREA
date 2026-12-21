"""The common T-R3 scale per technology of the presentation script (Session 9B decision: one scale for solar, another for wind)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("render_tr_presentation", REPO / "scripts" / "audit" / "render_tr_presentation.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.mark.parametrize("value,expected", [(0.0158, 0.016), (0.2185, 0.22), (0.016, 0.016), (3.2, 3.2), (3.21, 3.3), (0.0, 0.0)])
def test_the_limit_is_rounded_outwards_to_two_figures_and_never_cuts(value, expected):
    assert tool.readable_limit(value) == pytest.approx(expected)
    assert tool.readable_limit(value) >= value


def _panels(peak: float):
    grid = np.array([[peak, -peak / 2], [np.nan, 0.0]])
    mark = np.ones_like(grid)
    return type("R", (), {"path": lambda self, key: Path(key)})(), [(s, (grid * k, None), (mark, None)) for s, k in (("SSP1-2.6", 0.3), ("SSP3-7.0", 1.0), ("SSP5-8.5", 0.6))]


def test_every_country_of_a_technology_is_drawn_on_the_same_symmetric_limits(tmp_path, monkeypatch):
    peaks = {"AAA": 0.0158, "BBB": 0.004, "CCC": 0.009}
    monkeypatch.setattr(tool, "tr3_panels", lambda iso, tech, window, share: _panels(peaks[iso]))
    drawn, saved = {}, {}
    monkeypatch.setattr(tool, "territory_panels", lambda iso, panels, limit, **kw: drawn.setdefault(iso, limit) or object())
    monkeypatch.setattr(tool, "_save", lambda canvas, out, stem, sources, extra: saved.setdefault(stem, extra))
    monkeypatch.setattr(tool, "ArtifactReader", lambda iso: type("R", (), {"path": lambda self, key: Path(key)})())
    tool.tr3_common(list(peaks), "solar", tmp_path, "2041-2070", "2/3")
    assert set(drawn.values()) == {0.016} and set(drawn) == set(peaks)
    for extra in saved.values():
        assert extra["scale_limits"] == [-0.016, 0.016] and extra["scale_values_outside_the_limits"] == 0
        assert extra["scale_countries"] == ["AAA", "BBB", "CCC"] and extra["scale_ssps"] == ["SSP1-2.6", "SSP3-7.0", "SSP5-8.5"]
        assert extra["scale_data_max"] == pytest.approx(0.0158) and extra["scale_data_min"] == pytest.approx(-0.0079)
        assert all(s["values_outside_the_limits"] == 0 for s in extra["per_ssp"].values())


def test_each_technology_has_its_own_scale(tmp_path, monkeypatch):
    peaks = {"solar": 0.0158, "wind": 0.2185}
    monkeypatch.setattr(tool, "tr3_panels", lambda iso, tech, window, share: _panels(peaks[tech]))
    limits = {}
    monkeypatch.setattr(tool, "territory_panels", lambda iso, panels, limit, **kw: limits.setdefault(kw["technology"], limit) or object())
    monkeypatch.setattr(tool, "_save", lambda *a, **k: None)
    monkeypatch.setattr(tool, "ArtifactReader", lambda iso: type("R", (), {"path": lambda self, key: Path(key)})())
    for tech in peaks:
        tool.tr3_common(["AAA"], tech, tmp_path, "2041-2070", "2/3")
    assert limits == {"Solar": 0.016, "Wind": 0.22}
