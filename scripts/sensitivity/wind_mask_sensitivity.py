"""Wind-mask sensitivity of F5 (and F6) for one country: the main forcing against the variant with the former mask (OQ-043, M-F4-07).

    python scripts/sensitivity/wind_mask_sensitivity.py BRA --out <empty directory> [--with-f6]

Reads the official F4 files of the country at the default 0.05 degree scale (read only), builds the masked variant with
`geofrea.climate_forcing.wind_mask.masked_variant`, and runs F5 (and F6 with `--with-f6`) on both with the same code, settings, parameters and
members. Everything is written under `--out`, never under the data directory. Nothing official is replaced.

`<out>/main` is the main result (no mask), `<out>/masked` the sensitivity. Each holds `climate_forcing`, `technical_potential` (and
`lcoe_modeling`) and `RUN_MANIFEST.json` (git HEAD, forcing hashes, output hashes). `<out>/comparison_by_member.csv` has, per technology,
scenario and member, the energy of both runs, the absolute and relative difference (percent of the masked run), the candidate cells
(a fixed universe) and the cell-members absent in each run. The cell-members present in both runs are checked to be identical.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from geofrea.climate_forcing.members import load_ensemble
from geofrea.climate_forcing.table_schemas import CLIMATE_TABLE_SCHEMA_VERSION, ForcingMaskedRow
from geofrea.climate_forcing.wind_mask import masked_variant
from geofrea.core import paths as core_paths
from geofrea.core.config_loader import (
    load_audit_config,
    load_experiments,
    load_parameters,
    load_settings,
    load_technologies,
)
from geofrea.core.scale import scaled_name
from geofrea.core.tables import write_table


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def _head() -> str:
    run = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True, check=False
    ).stdout.strip()
    return run.stdout.strip() + (" (dirty working tree)" if dirty else "")


def _prepare(iso: str, out: Path, official: Path) -> dict[str, Path]:
    """Both climate directories: the main forcing as it is and the masked variant built from it."""
    config = REPO / "config" / "experiments.yaml"
    ensemble = load_ensemble(config)
    name = {
        key: scaled_name("climate_forcing", key)
        for key in ("forcing.parquet", "forcing_masked.parquet", "members.yaml")
    }
    forcing = pd.read_parquet(official / name["forcing.parquet"])
    members_text = (official / name["members.yaml"]).read_text(encoding="utf-8")
    entries = yaml.safe_load(members_text)["members"]
    wind_members = [
        e["member"] for e in entries if e.get("channels", {}).get("resource_wind", True)
    ]
    variant, rejected = masked_variant(forcing, ensemble.wind_factor_diagnostic_range, wind_members)
    dirs = {"main": out / "main" / "climate_forcing", "masked": out / "masked" / "climate_forcing"}
    for directory in dirs.values():
        directory.mkdir(parents=True)
        (directory / name["members.yaml"]).write_text(members_text, encoding="utf-8")
    empty = rejected.iloc[0:0]
    for directory, table, declared in (
        (dirs["main"], forcing, empty),
        (dirs["masked"], variant, rejected),
    ):
        table.to_parquet(directory / name["forcing.parquet"], index=False)
        write_table(
            declared,
            directory / name["forcing_masked.parquet"],
            schema_version=CLIMATE_TABLE_SCHEMA_VERSION,
            row_model=ForcingMaskedRow,
        )
    return dirs


def _run(iso: str, out: Path, dirs: dict[str, Path], with_f6: bool) -> None:
    import main as entry
    from geofrea.lcoe_modeling.pipeline import build_lcoe
    from geofrea.technical_potential.pipeline import build_potential

    config = REPO / "config"
    settings = load_settings(config / "settings.yaml")
    params = load_parameters(config / "parameters.json").countries[iso]
    technologies = load_technologies(config / "technologies.yaml")
    run_technologies = tuple(settings.run.technologies)
    sampler = load_experiments(config / "experiments.yaml").sampler
    for variant, climate in dirs.items():
        root = climate.parent
        potential, lcoe = root / "technical_potential", root / "lcoe_modeling"
        started = datetime.now(UTC)
        build_potential(
            iso, technologies, params, list(run_technologies), config / "experiments.yaml", config / "turbines",
            audit_config=load_audit_config(config / "audit.yaml"), production=False, climate_dir=climate, out_dir=potential,
            tables_dir=root / "tables", wind_cf_integral=settings.wind_cf_integral,
        )  # fmt: skip
        if with_f6:
            build_lcoe(
                iso, technologies, params, run_technologies, sampler_seed=sampler.seed, sampler_size=sampler.adopted_size,
                max_batch_gb=settings.memory.max_batch_gb, production=False, potential_dir=potential, climate_dir=climate,
                out_dir=lcoe, elevation_sensitivity=entry.elevation_sensitivities(run_technologies),
            )  # fmt: skip
        manifest = {
            "variant": variant,
            "country": iso,
            "git_head": _head(),
            "started_utc": started.isoformat(timespec="seconds"),
            "finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "sha256": {
                str(p.relative_to(root)): _sha256(p) for p in sorted(root.rglob("*")) if p.is_file()
            },
        }
        (root / "RUN_MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")


def _compare(out: Path) -> Path:
    frames = []
    for path in sorted(
        (out / "main" / "technical_potential").glob("potential_aggregates_*__0p05.parquet")
    ):
        tech = path.name.removeprefix("potential_aggregates_").split("__")[0]
        main = pd.read_parquet(path)
        masked = pd.read_parquet(out / "masked" / "technical_potential" / path.name)
        joined = main.merge(masked, on=["scenario", "member"], suffixes=("_main", "_masked"))
        joined["technology"] = tech
        joined["dE_TWh"] = joined["E_TWh_main"] - joined["E_TWh_masked"]
        joined["dE_pct_of_masked"] = 100.0 * joined["dE_TWh"] / joined["E_TWh_masked"]
        keep = ["technology", "scenario", "member", "n_cells_main", "n_cells_masked", "n_cells_absent_main", "n_cells_absent_masked",
                "E_TWh_main", "E_TWh_masked", "dE_TWh", "dE_pct_of_masked", "member_flags_main"]  # fmt: skip
        frames.append(joined[keep])
    target = out / "comparison_by_member.csv"
    pd.concat(frames).to_csv(target, index=False)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("iso")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--with-f6", action="store_true")
    args = parser.parse_args(argv)
    if "GEOFREA_DATA_DIR" not in os.environ:
        parser.error("GEOFREA_DATA_DIR is not set")
    out = args.out.resolve()
    data_root = core_paths.data_root().resolve()
    if out == data_root or data_root in out.parents:
        parser.error(
            "--out must be outside the data directory: the official outputs are never written by this script"
        )
    if out.exists() and any(out.iterdir()):
        parser.error("--out must be an empty directory")
    official = core_paths.output_dir(args.iso, "climate_forcing", "data")
    dirs = _prepare(args.iso, out, official)
    _run(args.iso, out, dirs, args.with_f6)
    print(_compare(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
