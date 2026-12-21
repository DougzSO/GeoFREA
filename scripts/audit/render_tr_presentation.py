"""Presentation-derived versions of T-R1, T-R3 and T-R11 in the common cartographic standard (Session 9B, D-F8-025).

The official thesis products in `outputs/thesis` are not touched: this script reads the same registered artifacts through the manifest reader,
draws them with `geofrea.viz.panels` and writes PNGs with a JSON provenance (source artifacts and SHA-256, commit, status) into `--out`, which
must be outside `GEOFREA_DATA_DIR`. Nothing here is a product of the official round (METHODOLOGY 12.2.0, `prereg-v2-a3`) and no value is recomputed.

    python scripts/audit/render_tr_presentation.py --out <dir> [--iso BRA PRT IND] [--tech solar wind] [--only TR1 TR3 TR11]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from geofrea.core import paths as core_paths
from geofrea.core.artifact_reader import ArtifactReader
from geofrea.results_synthesis.climate_change import agreement_mask, changes_by_ssp, median_change
from geofrea.results_synthesis.maps import read_grid, table_grid
from geofrea.results_synthesis.members import members_table
from geofrea.technical_potential.display_layers import load_display_layer
from geofrea.technical_potential.table_schemas import POTENTIAL_TABLE_SCHEMA_VERSION
from geofrea.viz import mapstyle as ms
from geofrea.viz.panels import territory_map, territory_panels

REPO = Path(__file__).resolve().parents[2]
STATUS = "presentation-derived; not a product of the official round; values read unchanged from the registered artifacts"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], check=False, cwd=REPO, capture_output=True, text=True).stdout.strip()


def _save(canvas, out: Path, stem: str, sources: dict[str, Path], extra: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    png = out / f"{stem}.png"
    canvas.fig.savefig(png, dpi=300, facecolor="white", metadata={"Software": None})
    ms.close_figure(canvas.fig)
    record = {
        "file": png.name,
        "sha256": _sha(png),
        "status": STATUS,
        "git_commit": _commit(),
        "sources": {k: {"path": str(v), "sha256": _sha(v)} for k, v in sources.items()},
        **extra,
    }
    png.with_suffix(".json").write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    print("wrote", png)


def tr_raster(iso, tech, key, name, kind, variable, label, out, layer_name=None):
    reader = ArtifactReader(iso)
    try:
        path = reader.path(key)
    except Exception as exc:  # noqa: BLE001 - reported, never hidden
        print(f"skip {iso} {tech} {name}: {exc}")
        return
    grid, extent = read_grid(path)
    layer = load_display_layer(path.parent, layer_name, tech) if layer_name else None
    canvas = territory_map(
        iso, grid, extent, technology=tech.replace("_", " ").title(), variable=variable, label=label, kind=kind, tech=tech, display_layer=layer
    )
    extra = {
        "display_layer": layer_name if layer else None,
        "analytic_resolution_deg": 0.05,
        "display_method": canvas.meta.get("display_smoothing"),
        "display_px_per_cell": canvas.meta.get("display_px_per_cell"),
        "display_interpolation": "bilinear, mask-aware (viz.display.smooth_masked: normalised convolution, scipy.ndimage.zoom order=1, clipped to the data range); visual only",
        "scale": {k: v for k, v in canvas.meta.items() if k.startswith("scale_")},
    }
    _save(canvas, out, f"{iso}_{name}_{tech}_presentation", {"raster": path}, extra)


def readable_limit(value: float) -> float:
    """`value` rounded outwards to two significant figures (a readable symmetric limit that never cuts a value)."""
    if not value > 0.0:
        return 0.0
    exponent = int(np.floor(np.log10(value))) - 1
    step = 10.0**exponent
    return round(float(np.ceil(value / step - 1e-9)) * step, 12)


def tr3_panels(iso, tech, core_window, min_share):
    """The three SSP panels of T-R3 of one country and technology: (ssp, (change grid, extent), (agreement grid, extent)); nothing is recomputed."""
    reader = ArtifactReader(iso)
    members = members_table(reader)
    potential = reader.table(f"potential_{tech}__central", {POTENTIAL_TABLE_SCHEMA_VERSION})
    cell_ids, by_ssp = changes_by_ssp(potential, members, core_window)
    panels = []
    for ssp, (_, changes) in by_ssp.items():
        median = median_change(changes)
        marked = agreement_mask(changes, min_share)
        panels.append((ssp, table_grid(cell_ids, median), table_grid(cell_ids, marked)))
    return reader, panels


def tr3_common(isos, tech, out, core_window, min_share):
    """T-R3 of every country of one technology on ONE symmetric scale: the maximum absolute finite value over all countries and SSPs, rounded outwards."""
    gathered = {}
    for iso in isos:
        try:
            gathered[iso] = tr3_panels(iso, tech, core_window, min_share)
        except Exception as exc:  # noqa: BLE001 - reported, never hidden
            print(f"skip {iso} {tech} TR3: {exc}")
    finite = [g[np.isfinite(g)] for _, (reader_panels) in gathered.items() for _, (g, _), _ in reader_panels[1]]
    if not finite or not any(f.size for f in finite):
        print(f"skip {tech} TR3: no change")
        return
    data_max = float(max(f.max() for f in finite if f.size))
    data_min = float(min(f.min() for f in finite if f.size))
    limit = readable_limit(max(abs(data_max), abs(data_min)))
    covered = {iso: [ssp for ssp, _, _ in panels] for iso, (_, panels) in gathered.items()}
    for iso, (reader, panels) in gathered.items():
        sheet = territory_panels(
            iso,
            panels,
            limit,
            technology=tech.replace("_", " ").title(),
            variable=f"Change of the capacity factor, {core_window}",
            label=f"change of the capacity factor (median over the GCMs) · common scale of {tech}",
            subtitle=f"Median of the GCMs of each SSP against the reference climate, central land scenario · common {tech} scale ±{limit:g}, same in BRA, IND and PRT",
            note=f"Dots: at least {min_share} of the GCMs agree on the sign",
        )
        stats = {}
        for ssp, (grid, _), (mark, _) in panels:
            v = np.isfinite(grid)
            stats[ssp] = {
                "cells": int(v.sum()),
                "min": float(grid[v].min()),
                "max": float(grid[v].max()),
                "values_outside_the_limits": int((np.abs(grid[v]) > limit).sum()),
                "share_in_agreement": float((mark[v] > 0.5).mean()),
            }
        extra = {
            "core_window": core_window,
            "scale_limit_symmetric": limit,
            "scale_limits": [-limit, limit],
            "scale_scope": f"common to {sorted(covered)} and to every SSP of the {tech} technology; one scale for solar and another for wind",
            "scale_rule": "maximum absolute finite value over all countries and SSPs, rounded outwards to two significant figures; no percentile, no per-map normalisation",
            "scale_data_max": data_max,
            "scale_data_min": data_min,
            "scale_finite_cells": int(sum(f.size for f in finite)),
            "scale_values_outside_the_limits": int(sum(int((np.abs(f) > limit).sum()) for f in finite)),
            "scale_countries": sorted(covered),
            "scale_ssps": sorted({s for v in covered.values() for s in v}),
            "agreement_min_share": str(min_share),
            "per_ssp": stats,
        }
        _save(sheet, out, f"{iso}_TR3_cf-change_{tech}_presentation", {"table": reader.path(f"potential_{tech}__central")}, extra)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--iso", nargs="+", default=["BRA", "IND", "PRT"])
    ap.add_argument("--tech", nargs="+", default=["solar", "wind"])
    ap.add_argument("--only", nargs="+", default=["TR1", "TR3", "TR11"])
    args = ap.parse_args(argv)
    if str(args.out.resolve()).lower().startswith(str(core_paths.data_root().resolve()).lower()):
        print("--out must be outside GEOFREA_DATA_DIR", file=sys.stderr)
        return 2
    from geofrea.core.config_loader import load_experiments

    exp = load_experiments(REPO / "config" / "experiments.yaml")
    win = exp.windows["core"]
    core_window = f"{win['start_year']}-{win['end_year']}"
    rule = exp.thesis_figures.gcm_agreement
    for tech in args.tech:
        for iso in args.iso:
            if "TR1" in args.only:
                tr_raster(iso, tech, f"potential_density_{tech}", "TR1_potential-density", "density",
                          "Technical potential density", "MW per km2 of cell", args.out, "capacity-density")
            if "TR11" in args.only:
                tr_raster(iso, tech, f"lcoe_nominal_{tech}", "TR11_lcoe-nominal", "lcoe",
                          "Nominal LCOE", "nominal LCOE (2024 USD/MWh)", args.out)
        if "TR3" in args.only:
            tr3_common(args.iso, tech, args.out, core_window, rule.share)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
