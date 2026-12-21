"""The multi-panel sheet (`viz/panels.py`, COMMAND 68): the same fixed grid as a single map with several maps of one country, checked on the
six archetypes: no overlap, nothing cut, the degrees only on the outer maps, one meaning per colour, the stipple inside the country."""

from __future__ import annotations

import numpy as np
import pytest
import shapely
from matplotlib.colors import Normalize
from matplotlib.transforms import Bbox

from geofrea.core.scale import scaled_name
from geofrea.viz import mapstyle as ms
from geofrea.viz.examples import ARCHETYPES, archetype_country
from geofrea.viz.panels import (
    add_panel_classes,
    add_panel_colorbar,
    new_panels,
    panel_sizes,
    stipple_note,
)

pytestmark = pytest.mark.unit

SHAPES = [(1, 3, "each"), (2, 3, "shared"), (3, 2, "shared")]


def _mm(bb, sheet):
    k = 25.4 / sheet.fig.dpi
    return bb.x0 * k, bb.y0 * k, bb.x1 * k, bb.y1 * k


def _meet(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _sheet(iso, rows, cols, bar, countries={}):  # noqa: B006 (a cache of the archetypes across the tests of the module)
    if iso not in countries:
        countries[iso] = archetype_country(iso)
    c = countries[iso]
    caps = [f"SSP{i + 1}-{i}.5 · 2041–2070" for i in range(rows * cols)]
    sheet = new_panels(
        c.geometry,
        iso=iso,
        variable="Climate forcing",
        captions=caps,
        n_rows=rows,
        n_cols=cols,
        subtitle="Ensemble mean of 6 GCMs · 0.05° analysis grid",
        total_text=stipple_note(),
        neighbours=c.neighbours,
        contiguous=c.contiguous,
        bar=bar,
    )
    norm = Normalize(-5, 10)
    image = None
    for i, panel in enumerate(sheet.panels):
        image = panel.draw_raster(c.change + i, c.grid_extent, cmap="RdBu", norm=norm)
        panel.stipple(np.isfinite(c.change) & (c.cf > 0.2), c.grid_extent)
    if bar == "shared":
        add_panel_colorbar(sheet, image, "Change (%)", "both")
    else:
        for i, panel in enumerate(sheet.panels):
            add_panel_colorbar(sheet, panel.ax.images[0], "Change (%)", "both", i)
    return sheet, c


def _boxes(sheet):
    sheet.fig.canvas.draw()
    r = sheet.fig.canvas.get_renderer()
    out = {}
    title = [sheet.texts["title"]] + (
        [sheet.texts["subtitle"]] if "subtitle" in sheet.texts else []
    )
    out["title"] = _mm(Bbox.union([t.get_window_extent(r) for t in title]), sheet)
    for name, artists in sheet.artists.items():
        boxes = []
        for a in artists:
            bb = a.get_window_extent(r)
            if hasattr(a, "get_bbox_patch") and a.get_bbox_patch() is not None:
                bb = a.get_bbox_patch().get_window_extent(r)
            boxes.append(bb)
        out[name] = _mm(Bbox.union(boxes), sheet)
    for i, p in enumerate(sheet.panels):
        out[f"map {i}"] = _mm(p.ax.get_tightbbox(r), sheet)
        out[f"caption {i}"] = _mm(p.caption.get_window_extent(r), sheet)
    for i, b in enumerate(sheet.bars):
        if b.get_visible():
            out[f"bar {i}"] = _mm(b.get_tightbbox(r), sheet)
    return out


@pytest.mark.parametrize("iso", list(ARCHETYPES))
@pytest.mark.parametrize("rows,cols,bar", SHAPES)
def test_nothing_overlaps_and_nothing_is_cut_in_any_sheet(iso, rows, cols, bar):
    sheet, _ = _sheet(iso, rows, cols, bar)
    boxes = _boxes(sheet)
    names = list(boxes)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            assert not _meet(boxes[a], boxes[b]), f"{a} meets {b} ({iso} {rows}x{cols})"
    w, h = sheet.width_mm, sheet.height_mm
    for name, box in boxes.items():
        assert box[0] >= -0.2 and box[1] >= -0.2 and box[2] <= w + 0.2 and box[3] <= h + 0.2, (
            f"{name} leaves the sheet ({iso} {rows}x{cols}): {box} in {w:.0f} x {h:.0f}"
        )
    assert h <= 250.5, f"the sheet is {h:.0f} mm tall"
    # the white middle of a diverging scale is the colour of the sea by design (the outline separates them): nothing else may conflict
    assert all("'sea'" in problem for problem in sheet.colour_problems())
    # the furniture is at its standard place: compass at the upper right, scale bar at the lower left, source at the lower right
    assert boxes["compass"][2] > w - 4.0 and boxes["compass"][3] > h - 4.0
    assert boxes["scale_bar"][0] < 20.0 and boxes["source"][2] > w - 6.0
    sheet.fig.clf()


def test_the_degrees_are_only_on_the_left_column_and_the_bottom_row():
    sheet, _ = _sheet("PRT", 2, 3, "shared")
    for i, panel in enumerate(sheet.panels):
        r, c = divmod(i, 3)
        has_y = len(panel.ax.get_yticks()) > 0
        has_x = len(panel.ax.get_xticks()) > 0
        assert has_y == (c == 0), f"panel {i}: latitude labels {has_y}"
        assert has_x == (r == 1), f"panel {i}: longitude labels {has_x}"
    sheet.fig.clf()


def test_every_map_has_the_same_frame_and_size_and_the_stipple_is_inside_the_country():
    sheet, _ = _sheet("CHE", 2, 3, "shared")
    sizes = {
        (
            round(p.layout.map_box[2] - p.layout.map_box[0], 6),
            round(p.layout.map_box[3] - p.layout.map_box[1], 6),
        )
        for p in sheet.panels
    }
    assert len(sizes) == 1
    for p in sheet.panels:
        dots = [
            coll
            for coll in p.ax.collections
            if coll.get_offsets().shape[0] > 0 and coll.get_rasterized()
        ]
        assert dots
        xy = np.asarray(dots[-1].get_offsets())
        assert xy.shape[0] > 20
        assert shapely.contains_xy(p.frame.polygon, xy[:, 0], xy[:, 1]).all(), (
            "a dot outside the country"
        )
    sheet.fig.clf()


def test_a_sheet_refuses_wrong_captions_and_an_unknown_bar_mode():
    c = archetype_country("LUX")
    with pytest.raises(ValueError, match="captions"):
        new_panels(c.geometry, iso="LUX", variable="V", captions=["a"], n_rows=1, n_cols=2)
    with pytest.raises(ValueError, match="bar is"):
        new_panels(
            c.geometry, iso="LUX", variable="V", captions=list("ab"), n_rows=1, n_cols=2, bar="x"
        )
    with pytest.raises(ValueError, match="OQ"):
        new_panels(
            c.geometry, iso="LUX", variable="V (OQ-12)", captions=["a", "b"], n_rows=1, n_cols=2
        )


CLASS_LABELS = [
    "None",
    "E1 protected",
    "E2 water",
    "E3 riparian",
    "E4 slope",
    "E5 land cover",
    "E6 population",
]


@pytest.mark.parametrize("iso", list(ARCHETYPES))
@pytest.mark.parametrize("rows,cols", [(1, 2), (2, 1), (2, 2)])
def test_a_bar_and_a_class_legend_under_their_maps_in_several_rows_do_not_overlap(iso, rows, cols):
    c = archetype_country(iso)
    caps = [f"Map {i}" for i in range(rows * cols)]
    sheet = new_panels(
        c.geometry,
        iso=iso,
        variable="Land eligibility",
        captions=caps,
        n_rows=rows,
        n_cols=cols,
        subtitle="Central scenario · 0.05° analysis grid",
        neighbours=c.neighbours,
        contiguous=c.contiguous,
        bar="each",
        legend_labels=CLASS_LABELS,
    )
    colours = ms.class_colours(6)
    for i, panel in enumerate(sheet.panels):
        if i % 2 == 0:
            image = panel.draw_raster(c.cf, c.grid_extent, cmap="YlGn", norm=Normalize(0, 1))
            add_panel_colorbar(sheet, image, "Eligible share", "neither", i)
        else:
            add_panel_classes(
                sheet, i, CLASS_LABELS, [ms.CLASS_NONE_COLOUR, *colours], "Dominant exclusion"
            )
    sheet.fig.canvas.draw()
    renderer = sheet.fig.canvas.get_renderer()
    boxes = _boxes(sheet)
    legends = {
        f"legend {i}": _mm(Bbox.union([a.get_window_extent(renderer) for a in arts]), sheet)
        for i, arts in (
            (int(k.split()[1]), v) for k, v in sheet.artists.items() if k.startswith("legend")
        )
    }
    boxes.update(legends)
    names = list(boxes)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            assert not _meet(boxes[a], boxes[b]), f"{a} meets {b} ({iso} {rows}x{cols})"
    w, h = sheet.width_mm, sheet.height_mm
    for name, box in boxes.items():
        assert box[0] >= -0.2 and box[1] >= -0.2 and box[2] <= w + 0.2 and box[3] <= h + 0.2, (
            name,
            box,
        )
    for name, box in legends.items():
        slot = sheet.slot_boxes[int(name.split()[1])]
        assert box[0] >= slot[0] - 0.2 and box[2] <= slot[2] + 0.2, f"{name} is wider than its map"
        assert box[1] >= slot[1] - 0.2 and box[3] <= slot[3] + 0.2, (
            f"{name} is taller than its slot"
        )
    sheet.fig.clf()


def test_the_sheet_is_not_taller_than_the_page_and_the_maps_shrink_to_fit():
    pw, ph = panel_sizes(3, 2, 3.5, 190.0, 15.0, 14.0, 5.0, 11.5)
    assert 3 * ph + 15.0 + 14.0 <= 250.0
    pw2, ph2 = panel_sizes(1, 3, 1.0, 190.0, 15.0, 14.0, 5.0, 11.5)
    assert pw2 > pw and ph2 / pw2 == pytest.approx(1.0)


def test_the_sheet_png_carries_its_metadata(tmp_path):
    sheet, _ = _sheet("PRT", 1, 3, "each")
    sheet.meta["scale_mode"] = "shared"
    path = ms.save_png(sheet, tmp_path / scaled_name("climate_maps", "PRT_F4_forcing_solar_SSP3-7.0_2071-2100.png"))
    meta = ms.read_png_metadata(path)
    assert meta["geofrea_scale_mode"] == "shared" and meta["Title"].startswith("Portugal")


LANDSCAPE = [(1, 3), (2, 3)]  # three SSPs side by side, one row per window


@pytest.mark.parametrize("iso", list(ARCHETYPES))
@pytest.mark.parametrize("rows,cols", LANDSCAPE)
def test_a_landscape_sheet_has_the_ssps_side_by_side_and_a_long_shared_bar(iso, rows, cols):
    c = archetype_country(iso)
    ssps = ["SSP1-2.6", "SSP3-7.0", "SSP5-8.5"]
    windows = ["2041–2070", "2071–2100"][:rows]
    caps = [f"{s} · {w}" for w in windows for s in ssps]
    sheet = new_panels(
        c.geometry,
        iso=iso,
        variable="Change",
        captions=caps,
        n_rows=rows,
        n_cols=cols,
        subtitle="Median of the GCMs",
        total_text="Dots: at least 2/3 of the GCMs agree on the sign",
        neighbours=c.neighbours,
        contiguous=c.contiguous,
        bar="shared",
        width_mm=240.0,
    )
    norm = Normalize(-5, 10)
    image = None
    for panel in sheet.panels:
        image = panel.draw_raster(c.change, c.grid_extent, cmap="RdBu", norm=norm)
    add_panel_colorbar(sheet, image, "Change (%)", "neither")
    boxes = _boxes(sheet)
    names = list(boxes)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            assert not _meet(boxes[a], boxes[b]), f"{a} meets {b} ({iso} {rows}x{cols})"
    w, h = sheet.width_mm, sheet.height_mm
    assert all(
        b[0] >= -0.2 and b[1] >= -0.2 and b[2] <= w + 0.2 and b[3] <= h + 0.2
        for b in boxes.values()
    )
    # the SSPs of a row share its height and run left to right; every scenario and period label is kept
    assert [" ".join(p.caption.get_text().split()) for p in sheet.panels] == caps  # a narrow map may wrap its caption
    tops = {round(p.ax.get_position().y1, 4) for p in sheet.panels[:cols]}
    assert len(tops) == 1
    xs = [p.ax.get_position().x0 for p in sheet.panels[:cols]]
    assert xs == sorted(xs)
    # one colour scale for all the maps, in one bar that takes about 65 to 80 % of the width of the maps
    grid_w = sheet.grid_box[2] - sheet.grid_box[0]
    bar_w = sheet.bar_boxes[0][2] - sheet.bar_boxes[0][0]
    assert len(sheet.bar_boxes) == 1 and 0.6 <= bar_w / grid_w <= 0.8
    assert len({id(p.ax.images[0].norm) for p in sheet.panels}) == 1 or all(
        (p.ax.images[0].norm.vmin, p.ax.images[0].norm.vmax) == (-5, 10) for p in sheet.panels
    )
    sheet.fig.clf()
