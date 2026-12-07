"""Run F5 and F6 of one country on the F4 v2 (ISIMIP3b) tables, with real data (L-266).

    python scripts/audit/run_f5_f6_f4v2.py <ISO> [--run-id <name>] [--dry-run]

Reads (never writes) the F3 and F2b products of `GEOFREA_DATA_DIR/outputs/<ISO>/` and the F4 v2 tables of
`GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/climate_forcing/data`. Writes only under `GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/`:

    technical_potential/{data,tables}   (F5)         lcoe_modeling/data   (F6)         RUN_F5_F6_MANIFEST.json (git head, inputs, SHA-256 of outputs)

A destination that already holds files is never overwritten: the script stops, unless `--run-id` nests the whole run in
`<phase>/<run-id>/...`. The F6 checkpoint store, which the library keeps in `interim/<ISO>/lcoe_modeling` and drops when its key
changes, is redirected to `outputs_f4v2/<ISO>/lcoe_modeling/interim`, so the checkpoints of the CMIP6 chain are not touched.
The run is the one `main.py` makes without `--production` (the default of the historical outputs) at the default 0.05 degree scale.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from geofrea.core import paths as core_paths
from geofrea.core.config_loader import (
    load_audit_config,
    load_experiments,
    load_parameters,
    load_settings,
    load_technologies,
)

CONFIG = REPO / "config"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, capture_output=True, text=True, check=False
    ).stdout.strip()


def _destinations(root: Path, run_id: str | None) -> dict[str, Path]:
    base = {"potential": root / "technical_potential", "lcoe": root / "lcoe_modeling"}
    if run_id:
        base = {key: path / run_id for key, path in base.items()}
    return {
        "potential_data": base["potential"] / "data",
        "potential_tables": base["potential"] / "tables",
        "lcoe_data": base["lcoe"] / "data",
        "lcoe_interim": base["lcoe"] / "interim",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("iso")
    parser.add_argument(
        "--run-id",
        default=None,
        help="nest the outputs in <phase>/<run-id>/ (when the plain destination is not empty)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="check the inputs and the destinations, run nothing"
    )
    args = parser.parse_args()
    iso = args.iso.upper()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    data = core_paths.data_root()
    v2_root = data / "outputs_f4v2" / iso
    climate = v2_root / "climate_forcing" / "data"
    dest = _destinations(v2_root, args.run_id)
    problems: list[str] = []
    if (REPO / ".session-lock").exists():
        problems.append("`.session-lock` exists at the repository root (a concurrent session)")
    for name in ("forcing__0p05.parquet", "forcing_masked__0p05.parquet", "members__0p05.yaml"):
        if not (climate / name).is_file():
            problems.append(f"F4 v2 input missing: {climate / name}")
    for path in dest.values():
        if path.exists() and any(path.iterdir()):
            problems.append(f"destination is not empty (never overwritten): {path}")
    if problems:
        print("\n".join(f"STOP: {p}" for p in problems))
        return 2
    print(f"{iso}: inputs found, destinations free: {', '.join(str(p) for p in dest.values())}")
    if args.dry_run:
        return 0

    import main as entry
    from geofrea.lcoe_modeling.pipeline import build_lcoe
    from geofrea.technical_potential.pipeline import build_potential

    settings = load_settings(CONFIG / "settings.yaml")
    params = load_parameters(CONFIG / "parameters.json").countries[iso]
    technologies = load_technologies(CONFIG / "technologies.yaml")
    run_technologies = tuple(settings.run.technologies)
    sampler = load_experiments(CONFIG / "experiments.yaml").sampler
    for path in dest.values():
        path.mkdir(parents=True, exist_ok=False)

    started = datetime.now(UTC)
    build_potential(
        iso, technologies, params, list(run_technologies), CONFIG / "experiments.yaml", CONFIG / "turbines",
        audit_config=load_audit_config(CONFIG / "audit.yaml"), production=False, climate_dir=climate,
        out_dir=dest["potential_data"], tables_dir=dest["potential_tables"], wind_cf_integral=settings.wind_cf_integral,
    )  # fmt: skip
    f5_done = datetime.now(UTC)
    interim = dest["lcoe_interim"]
    with mock.patch.object(core_paths, "interim", lambda _iso, layer: interim / layer):
        build_lcoe(
            iso, technologies, params, run_technologies, sampler_seed=sampler.seed, sampler_size=sampler.adopted_size,
            max_batch_gb=settings.memory.max_batch_gb, production=False, potential_dir=dest["potential_data"], climate_dir=climate,
            out_dir=dest["lcoe_data"], elevation_sensitivity=entry.elevation_sensitivities(run_technologies),
        )  # fmt: skip
    finished = datetime.now(UTC)

    files = sorted(
        p
        for key in ("potential_data", "potential_tables", "lcoe_data")
        for p in dest[key].rglob("*")
        if p.is_file()
    )
    manifest = {
        "country": iso,
        "scale": "0p05deg",
        "f4_version": "v2",
        "git_head": _git("rev-parse", "--short", "HEAD")
        + (" (dirty working tree)" if _git("status", "--porcelain") else ""),
        "production_flag": False,
        "technologies": list(run_technologies),
        "started_utc": started.isoformat(timespec="seconds"),
        "f5_finished_utc": f5_done.isoformat(timespec="seconds"),
        "finished_utc": finished.isoformat(timespec="seconds"),
        "inputs": {str(p.relative_to(data)): _sha256(p) for p in sorted(climate.glob("*__0p05.*"))},
        "outputs_sha256": {str(p.relative_to(v2_root)): _sha256(p) for p in files},
        "interim_checkpoints_dir": str(interim.relative_to(data)),
    }
    out = v2_root / (
        "RUN_F5_F6_MANIFEST.json" if not args.run_id else f"RUN_F5_F6_MANIFEST_{args.run_id}.json"
    )
    if out.exists():
        print(f"STOP: {out} exists; outputs are written, manifest not overwritten", file=sys.stderr)
        return 3
    out.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"{iso}: F5 and F6 done, {len(files)} files, manifest {out}")
    return 0


if __name__ == "__main__":
    if not os.environ.get("GEOFREA_DATA_DIR"):
        print("GEOFREA_DATA_DIR is not set", file=sys.stderr)
        sys.exit(1)
    sys.exit(main())
