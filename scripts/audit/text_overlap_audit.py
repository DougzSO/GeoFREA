"""Text-overlap audit of final map PNGs (COMMAND 308, action 7).

A PNG carries no geometry of its text, so a PNG alone can never be validated: the audit needs the text boxes of the renderer (matplotlib
artists after `draw`), saved next to the PNG as `<name>.textboxes.json`. Without that sidecar the verdict is INCONCLUSIVE, never PASS. No OCR and
no pixel heuristic stands in for renderer geometry.

Verdicts: PASS, FAIL (unintended overlap or text outside the figure), INCONCLUSIVE (no reliable geometry).
Boxes are in pixels of the saved figure, origin at the lower left (matplotlib display units). Boxes that share a `group` (e.g. the texts of one
legend) overlap by design; boxes of different groups must not overlap. Every justified exception is listed individually by file and pair of ids.
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

CLIP_TOL_PX = 0.5   # sub-pixel rounding of antialiased glyph extents only
OVERLAP_MIN_PX2 = 1.0  # intersections smaller than one pixel are rounding, not collisions


@dataclass(frozen=True)
class TextBox:
    id: str
    group: str | None
    x0: float
    y0: float
    x1: float
    y1: float


def _valid(b: TextBox) -> bool:
    v = (b.x0, b.y0, b.x1, b.y1)
    return all(isinstance(c, (int, float)) and math.isfinite(c) for c in v) and b.x1 > b.x0 and b.y1 > b.y0


def _inter(a: TextBox, b: TextBox) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    return w * h if w > 0 and h > 0 else 0.0


def audit_boxes(boxes, width_px: float, height_px: float, exceptions=()) -> dict:
    """Audit text boxes. `exceptions`: iterable of dicts {"ids": [id_a, id_b], "justification": str} (justification mandatory)."""
    allowed = {}
    for e in exceptions:
        if not e.get("justification"):
            raise ValueError("an exception needs a justification")
        allowed[frozenset(e["ids"])] = e["justification"]
    boxes = list(boxes)
    invalid = [b.id for b in boxes if not _valid(b)]
    good = [b for b in boxes if _valid(b)]
    res = {"examined": len(good), "invalid": invalid, "collisions": [], "clipped": [], "justified_exceptions": []}
    if not good or invalid or width_px <= 0 or height_px <= 0:
        res["verdict"] = "INCONCLUSIVE"
        res["reason"] = "no boxes" if not boxes else "invalid or empty geometry"
        return res
    for b in good:
        if b.x0 < -CLIP_TOL_PX or b.y0 < -CLIP_TOL_PX or b.x1 > width_px + CLIP_TOL_PX or b.y1 > height_px + CLIP_TOL_PX:
            res["clipped"].append(b.id)
    for i, a in enumerate(good):
        for b in good[i + 1:]:
            if a.group is not None and a.group == b.group:
                continue
            area = _inter(a, b)
            if area < OVERLAP_MIN_PX2:
                continue
            key = frozenset((a.id, b.id))
            if key in allowed:
                res["justified_exceptions"].append({"ids": sorted(key), "area_px2": area, "justification": allowed[key]})
            else:
                res["collisions"].append({"ids": [a.id, b.id], "area_px2": area})
    res["verdict"] = "FAIL" if res["collisions"] or res["clipped"] else "PASS"
    return res


def boxes_from_figure(fig) -> list[TextBox]:
    """Renderer geometry: every visible, non-empty Text artist after `draw`. Texts inside a legend or a colorbar axes form one group each."""
    from matplotlib.legend import Legend
    from matplotlib.text import Text

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    out = []
    for n, t in enumerate(fig.findobj(Text)):
        if not t.get_visible() or not t.get_text().strip():
            continue
        group = None
        parent = t
        while parent is not None:
            if isinstance(parent, Legend):
                group = f"legend:{id(parent)}"
                break
            parent = getattr(parent, "axes", None) if parent is t else None
        bb = t.get_window_extent(renderer)
        out.append(TextBox(f"{n}:{t.get_text()[:40]!r}", group, bb.x0, bb.y0, bb.x1, bb.y1))
    return out


def audit_png(png: Path) -> dict:
    """Audit one final PNG against its `<png>.textboxes.json` sidecar. No sidecar or a sidecar that does not match the PNG -> INCONCLUSIVE."""
    from PIL import Image

    with Image.open(png) as im:
        w, h = im.size
    res = {"png": str(png), "width": w, "height": h}
    side = png.with_name(png.name + ".textboxes.json")
    if not side.exists():
        return res | {"verdict": "INCONCLUSIVE", "reason": "no renderer geometry saved with the PNG", "examined": 0, "collisions": [], "clipped": [], "justified_exceptions": []}
    g = json.loads(side.read_text(encoding="utf-8"))
    if (g.get("width_px"), g.get("height_px")) != (w, h):
        return res | {"verdict": "INCONCLUSIVE", "reason": "sidecar size differs from the PNG", "examined": 0, "collisions": [], "clipped": [], "justified_exceptions": []}
    boxes = [TextBox(b["id"], b.get("group"), *b["bbox"]) for b in g["boxes"]]
    return res | audit_boxes(boxes, w, h, g.get("exceptions", []))


def main(argv: list[str]) -> int:
    """argv: output.json then one or more PNG paths (explicit list)."""
    out, pngs = Path(argv[0]), [Path(p) for p in argv[1:]]
    results = [audit_png(p) for p in pngs]
    tally = {v: sum(r["verdict"] == v for r in results) for v in ("PASS", "FAIL", "INCONCLUSIVE")}
    out.write_text(json.dumps({"tally": tally, "results": results}, indent=1), encoding="utf-8")
    print(tally)
    return 1 if tally["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
