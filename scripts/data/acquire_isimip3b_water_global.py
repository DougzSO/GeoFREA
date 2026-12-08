"""Acquire the ISIMIP3b water files of a plan through their GLOBAL sources (each global file once, cut locally per country).

Reads the plan that `python -m geofrea.climate_acquisition plan --config <cfg>` wrote (no second list of sources) and the manifest of the same
configuration. Default action is `--plan` (no network, no write). Only `--run` downloads: one process, one transfer at a time, resumable,
every global file checked against its catalogue checksum, every cut validated and registered exactly as the server cut-out path registers it.

Usage (Windows, repository root, `.venv`):
    python scripts/data/acquire_isimip3b_water_global.py --config config/climate_acquisition_2015soc.yaml --plan
    python scripts/data/acquire_isimip3b_water_global.py --config config/climate_acquisition_2015soc.yaml --run [--limit-sources N] [--countries PRT IND BRA]
    python scripts/data/acquire_isimip3b_water_global.py --config config/climate_acquisition_2015soc.yaml --verify
Method and evidence: docs/data/isimip3b_water_global_acquisition.md.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.climate_acquisition.config import Requirement, load_config
from geofrea.climate_acquisition.global_source import (
    InstanceLock,
    InstanceLockError,
    acquire,
    sources_of,
    summarize,
    write_report,
)
from geofrea.climate_acquisition.manifest import Manifest
from geofrea.climate_acquisition.progress import ProgressMonitor
from geofrea.climate_acquisition.validate import validate_requirement


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--data-dir")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--plan",
        "--dry-run",
        dest="plan",
        action="store_true",
        help="what a run would do (default; no network, no write)",
    )
    mode.add_argument("--run", action="store_true", help="download, cut, validate and register")
    mode.add_argument(
        "--verify", action="store_true", help="re-hash the registered outputs of the plan"
    )
    ap.add_argument("--countries", nargs="*")
    ap.add_argument("--limit-sources", type=int)
    ap.add_argument(
        "--keep-global",
        action="store_true",
        help="keep the global files in staging after their cuts are registered",
    )
    ap.add_argument(
        "--assumed-mbps",
        type=float,
        default=1.5,
        help="rate used only for the projection of --plan (measured 1.47 MB/s on 2026-12-07)",
    )
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    data = Path(args.data_dir or os.environ["GEOFREA_DATA_DIR"])
    root = data / "raw" / "isimip3b"
    plan_path = root / cfg["plan_file"]
    if not plan_path.is_file():
        print(
            f"plan not found: {plan_path}. Run: python -m geofrea.climate_acquisition plan --config {args.config}",
            file=sys.stderr,
        )
        return 2
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    manifest = Manifest(root / cfg["manifest_file"], root)
    free = shutil.disk_usage(data).free
    summary = summarize(
        plan,
        manifest,
        cfg["layout"],
        free,
        cfg["download"]["free_space_margin_gb"],
        args.assumed_mbps,
        args.countries,
    )

    if args.verify:
        rels = [i["rel_path"] for its in sources_of(plan, args.countries).values() for i in its]
        missing = [r for r in rels if r not in manifest.entries]
        bad = manifest.verify([r for r in rels if r in manifest.entries])
        out = {
            "planned_outputs": len(rels),
            "not_registered": len(missing),
            **{k: len(v) for k, v in bad.items()},
        }
        print(json.dumps(out, indent=1))
        return 1 if missing or any(bad.values()) else 0

    print(json.dumps(summary, indent=1))
    if not args.run:
        return 0
    if not summary["fits"]:
        print(
            "stop: the pending transfer does not fit in the free space minus the margin",
            file=sys.stderr,
        )
        return 2

    logs = data / "logs" / "climate_acquisition"
    run_dir = logs / f"global_{datetime.now():%Y%m%dT%H%M%S}"
    try:
        with InstanceLock(logs / "acquire_global.lock"):
            monitor = ProgressMonitor(
                run_dir, "global_crop", summary["outputs_pending"], summary["bytes_to_transfer"]
            )
            monitor.state = "RUNNING"
            monitor.event("INVENTORY_STARTED", config=str(args.config))

            def validator(req: Requirement, staged: Path) -> list[str]:
                return validate_requirement(req, staged, root, cfg["layout"], manifest)

            res = acquire(
                cfg,
                plan,
                root,
                manifest,
                root / "_staging",
                monitor,
                validator=validator,
                limit_sources=args.limit_sources,
                countries=args.countries,
                keep_global=args.keep_global,
            )
            monitor.state = "FAILED" if res["failed"] else "FINISHED"
            final = monitor.close()
            write_report(run_dir / "result.json", res, summary)
            print(
                json.dumps(
                    {
                        "done": len(res["done"]),
                        "failed": res["failed"],
                        "skipped": len(res["skipped"]),
                        "elapsed_s": final["elapsed_s"],
                        "mbps_avg": final["mbps_avg"],
                        "run_dir": str(run_dir),
                    },
                    indent=1,
                )
            )
            return 1 if res["failed"] else 0
    except InstanceLockError as exc:
        print(f"stop: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
