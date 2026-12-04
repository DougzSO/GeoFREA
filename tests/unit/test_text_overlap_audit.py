"""Synthetic tests of the text-overlap audit tool (deterministic, Agg backend)."""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "audit"))
from text_overlap_audit import TextBox, audit_boxes, audit_png, boxes_from_figure


def test_known_overlap_fails():
    r = audit_boxes([TextBox("a", None, 10, 10, 60, 30), TextBox("b", None, 40, 20, 90, 40)], 200, 100)
    assert r["verdict"] == "FAIL" and r["collisions"][0]["area_px2"] == 20 * 10


def test_no_overlap_passes():
    r = audit_boxes([TextBox("a", None, 10, 10, 60, 30), TextBox("b", None, 60, 30, 90, 40)], 200, 100)
    assert r["verdict"] == "PASS" and r["examined"] == 2


def test_text_cut_at_border_fails():
    r = audit_boxes([TextBox("a", None, -5, 10, 40, 30)], 200, 100)
    assert r["verdict"] == "FAIL" and r["clipped"] == ["a"]


def test_same_legend_group_is_intentional():
    r = audit_boxes([TextBox("t", "L", 10, 10, 60, 30), TextBox("u", "L", 20, 15, 70, 35)], 200, 100)
    assert r["verdict"] == "PASS"
    r2 = audit_boxes([TextBox("t", "L", 10, 10, 60, 30), TextBox("u", "M", 20, 15, 70, 35)], 200, 100)
    assert r2["verdict"] == "FAIL"


def test_justified_exception_is_listed_and_needs_justification():
    ex = [{"ids": ["a", "b"], "justification": "label inside its own callout"}]
    r = audit_boxes([TextBox("a", None, 0, 0, 50, 20), TextBox("b", None, 10, 5, 60, 25)], 200, 100, ex)
    assert r["verdict"] == "PASS" and r["justified_exceptions"][0]["ids"] == ["a", "b"]
    with pytest.raises(ValueError):
        audit_boxes([], 10, 10, [{"ids": ["a", "b"], "justification": ""}])


@pytest.mark.parametrize("box", [TextBox("e", None, 5, 5, 5, 9), TextBox("n", None, float("nan"), 0, 4, 4), TextBox("r", None, 9, 0, 3, 4)])
def test_empty_or_invalid_geometry_is_inconclusive(box):
    assert audit_boxes([box], 100, 100)["verdict"] == "INCONCLUSIVE"
    assert audit_boxes([], 100, 100)["verdict"] == "INCONCLUSIVE"


def test_real_matplotlib_geometry():
    fig = plt.figure(figsize=(4, 3), dpi=100)
    fig.text(0.1, 0.5, "alpha title", fontsize=14)
    fig.text(0.12, 0.5, "beta title", fontsize=14)
    assert audit_boxes(boxes_from_figure(fig), 400, 300)["verdict"] == "FAIL"
    plt.close(fig)
    fig = plt.figure(figsize=(4, 3), dpi=100)
    fig.text(0.1, 0.8, "alpha", fontsize=10)
    fig.text(0.1, 0.2, "beta", fontsize=10)
    ax = fig.add_axes([0.3, 0.3, 0.5, 0.4])
    ax.plot([0, 1], [0, 1], label="line")
    ax.legend()
    assert audit_boxes(boxes_from_figure(fig), 400, 300)["verdict"] in {"PASS", "FAIL"}
    plt.close(fig)


def test_png_without_geometry_is_inconclusive_and_never_pass(tmp_path):
    p = tmp_path / "x.png"
    Image.new("RGB", (40, 30), "white").save(p)
    assert audit_png(p)["verdict"] == "INCONCLUSIVE"
    side = tmp_path / "x.png.textboxes.json"
    side.write_text(json.dumps({"width_px": 99, "height_px": 30, "boxes": []}))
    assert audit_png(p)["verdict"] == "INCONCLUSIVE"
    side.write_text(json.dumps({"width_px": 40, "height_px": 30, "boxes": [{"id": "a", "bbox": [1, 1, 20, 10]}]}))
    assert audit_png(p)["verdict"] == "PASS"
