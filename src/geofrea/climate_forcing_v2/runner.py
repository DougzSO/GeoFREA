"""Opt-in run of the F4 v2 phases (`python main.py <ISO> --f4-version v2 [--phases climate_forcing,hazard_context,climate_maps]`).

The generic orchestrator keeps the CMIP6 chain as the default and writes its manifest under `outputs/`. This runner executes the three v2 phases in their
order, each resumable from `outputs_f4v2/<ISO>/manifest_f4v2.json`, and never writes the historical manifest or any file of `outputs/`. A phase is resumed
(not run again) when its entry is `success`, every recorded file exists with the recorded SHA-256 and size, and `--rerun` does not name it; a phase whose
upstream entry was re-run in the same invocation runs again.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from geofrea.climate_acquisition.manifest import sha256_file
from geofrea.core.scale import DEFAULT_SCALE, use_scale

from . import pipeline as p

logger = logging.getLogger(__name__)
ORDER = p.V2_PHASES
UPSTREAM = {"climate_forcing": None, "hazard_context": None, "climate_maps": "climate_forcing"}


def validate_phases(phases: list[str]) -> list[str]:
    """The v2 phases in execution order; a phase outside the v2 set is refused (the v2 path runs F4 only)."""
    unknown = [x for x in phases if x not in ORDER]
    if unknown:
        raise ValueError(f"--f4-version v2 runs only {list(ORDER)}; not {unknown}")
    return [x for x in ORDER if x in phases]


def _entry_intact(iso: str, phase: str, root: Path) -> bool:
    path = p.v2_manifest_path(iso, root)
    if not path.is_file():
        return False
    entry = json.loads(path.read_text(encoding="utf-8")).get("phases", {}).get(phase)
    if not entry or entry.get("status") != "success" or entry.get("scale") != _scale_id() or not entry.get("files"):
        return False
    return all(
        (root / rel).is_file() and (root / rel).stat().st_size == v["size_bytes"] and sha256_file(root / rel) == v["sha256"]
        for rel, v in entry["files"].items()
    )


def _scale_id() -> str:
    from geofrea.core.scale import active_scale

    return active_scale().scale_id


def plan(iso: str, phases: list[str], rerun: list[str], root: Path) -> list[tuple[str, str]]:
    """`[(phase, resume|execute)]` without running anything or writing anything."""
    out, upstream_ran = [], set()
    for ph in phases:
        up = UPSTREAM[ph]
        redo = ph in rerun or up in upstream_ran or not _entry_intact(iso, ph, root)
        out.append((ph, "execute" if redo else "resume"))
        if redo:
            upstream_ran.add(ph)
    return out


def run_f4_v2(
    countries: list[str],
    phases: list[str],
    scale: str,
    rerun: list[str],
    figures: str,
    experiments_yaml: Path,
    *,
    only_plan: bool = False,
    root: Path | None = None,
) -> int:
    """Run (or plan) the v2 phases for each country. Returns 0 when every requested phase is `success` or resumed, 1 otherwise."""
    root = root or p.outputs_root()
    phases = validate_phases(phases)
    status = 0
    with use_scale(scale):
        for iso in countries:
            todo = plan(iso, phases, rerun, root)
            if only_plan:
                for ph, action in todo:
                    print(f"{iso} {scale} {ph}: {action}")
                continue
            for ph, action in todo:
                if action == "resume":
                    logger.info("%s %s: resumed (manifest_f4v2 intact)", iso, ph)
                    continue
                try:
                    files, extra = _execute(iso, ph, figures if scale == DEFAULT_SCALE.scale_id else "none", experiments_yaml, root)
                except Exception as exc:  # noqa: BLE001 - reported with the phase; later phases of the country depend on it and are not run
                    logger.error("%s %s: FAILED: %s: %s", iso, ph, type(exc).__name__, exc)
                    p.record_phase(iso, ph, "failed", [], {"scale": scale, "error": f"{type(exc).__name__}: {exc}"}, root)
                    status = 1
                    break
                p.record_phase(iso, ph, "success", files, {"scale": scale, **extra}, root)
                logger.info("%s %s: success (%d files)", iso, ph, len(files))
    return status


def _execute(iso: str, phase: str, figures: str, experiments_yaml: Path, root: Path) -> tuple[list[Path], dict]:
    if phase == "climate_forcing":
        s = p.build_forcing_v2(iso, experiments_yaml, root)
        files = [f for t in s["tables"].values() for k, f in t.items() if k in ("forcing", "members", "forcing_masked")]
        return files, {"n_cells": s["n_cells"], "tables": {k: {"n_rows": v["n_rows"], "n_members": v["n_members"], "window": v["window"]} for k, v in s["tables"].items()}}
    if phase == "hazard_context":
        s = p.build_hazard_context_v2(iso, experiments_yaml, root)
        return [s["hazard_context"]], {k: s[k] for k in ("n_cells", "n_hazard_members", "n_rows", "models_with_hazard", "models_without_hazard")}
    from geofrea.core.config_loader import load_experiments

    s = p.build_maps_v2(iso, figures, load_experiments(experiments_yaml).absolute_maps.display_smoothing, root)
    return [Path(f) for f in s["figures"]], {"n_figures": s["n_figures"], "figures_mode": figures}
