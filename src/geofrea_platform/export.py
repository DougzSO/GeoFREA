"""Exporter of the light part of the bundle: registry, world metric, tables, parameters and limitations (V3-05).

    python -m geofrea_platform.export --data-dir <GEOFREA_DATA_DIR> --round <id> --out <dir> [--countries BRA PRT IND]

It reads the official round only (`source.RoundSource`), recomputes no scientific quantity and writes to a folder outside the repository. The
cell layers come with V3-06; the folder validates as a bundle without them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from geofrea_platform.bundle import sha256_of, validate_bundle
from geofrea_platform.contract import (
    CONTRACT_VERSION,
    CountryEntry,
    FileEntry,
    Manifest,
    Parameters,
    Registry,
    SourceEntry,
    WorldMetric,
)
from geofrea_platform.layers import build_country_technology
from geofrea_platform.limitations import read_limitations
from geofrea_platform.outlines import world_outlines
from geofrea_platform.parameters import country_parameters
from geofrea_platform.source import RoundSource, SourceError
from geofrea_platform.tables import country_tables
from geofrea_platform.world import metric_rows

REPO = Path(__file__).resolve().parents[2]
LICENCE = "terms declared released by the owner for academic use (DEC-176); attribution required, see THIRD_PARTY_NOTICES.md"
OUTLINES_FILE = "ne_50m_admin_0_countries.shp"
PUBLIC_DOMAIN = "public domain (Natural Earth)"
ATTRIBUTION = "GeoFREA platform, derived from the official round of GeoFREA v2; distances derived from OpenStreetMap (c) OpenStreetMap contributors"


def dump(obj: object, path: Path) -> None:
    """Deterministic JSON: sorted keys, UTF-8, LF, shortest round-trip floats."""
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _check_out(out: Path, data_dir: Path) -> None:
    resolved = out.resolve()
    if resolved.is_relative_to(REPO):
        raise SourceError(
            "the output folder is inside the repository (D7): choose a folder in the data directory"
        )
    if resolved.is_relative_to((data_dir / "outputs").resolve()):
        raise SourceError("the output folder is inside outputs/, which is read only")


def _names(config_names: Path) -> dict[str, dict[str, str]]:
    raw = yaml.safe_load(config_names.read_text(encoding="utf-8"))
    return {"en": raw["en"], "pt-br": raw["pt"]}


def export(
    data_dir: Path,
    round_id: str,
    out: Path,
    countries: list[str] | None = None,
    repo: Path = REPO,
    outlines: Path | None = None,
    cell_layers: bool = True,
) -> Path:
    data_dir = Path(data_dir)
    out = Path(out)
    _check_out(out, data_dir)
    source = RoundSource(data_dir, round_id, countries)
    names = _names(repo / "config" / "country_names.yaml")
    outlines = Path(outlines or data_dir / "raw" / "natural_earth" / "_global" / OUTLINES_FILE)
    if not outlines.is_file():
        raise SourceError(f"{outlines} is absent: run scripts/data/acquire_platform_boundaries.py")
    out.mkdir(parents=True, exist_ok=True)

    entries: list[CountryEntry] = []
    metric: dict[str, dict] = {}
    parameters: dict[str, list] = {}
    written: list[Path] = []
    for iso in source.countries:
        members = source.table(iso, "supply_gap", f"supply_gap_members_{iso}.parquet", "supply_gap")
        coverage = source.table(iso, "supply_gap", f"supply_gap_coverage_{iso}.parquet")
        country = source.table(iso, "supply_gap", f"supply_gap_country_{iso}.parquet")
        rows = metric_rows(members, coverage, country)
        metric[iso] = rows  # type: ignore[assignment]
        evaluable = [
            t
            for t in ("solar", "wind")
            if not country[
                (country["scenario"] == "F0")
                & (country["technology"] == t)
                & (country["status"] == "evaluable")
            ].empty
        ]
        entries.append(
            CountryEntry(
                iso3=iso,
                slug=names["en"][iso].lower().replace(" ", "-"),
                names={"en": names["en"][iso], "pt-br": names["pt-br"][iso]},
                state="available",
                technologies=evaluable,  # type: ignore[arg-type]
            )
        )
        parameters[iso] = country_parameters(iso, source, repo / "config" / "parameters.json")  # type: ignore[assignment]
        if cell_layers:
            for tech in evaluable:
                written += build_country_technology(
                    source, iso, tech, out, repo / "config" / "parameters.json"
                )
        tables = country_tables(iso, source)
        dump(json.loads(tables.model_dump_json()), out / f"country_tables_{iso}.json")
        written.append(out / f"country_tables_{iso}.json")

    registry = Registry(bundle_kind="real", countries=entries)
    world = WorldMetric(
        metric="delta_e_relative",
        scenario="F0",
        row_kind="ensemble",
        countries=metric,  # type: ignore[arg-type]
    )
    params = Parameters(countries=parameters)  # type: ignore[arg-type]
    limitations = read_limitations(repo / "docs" / "LIMITATIONS.md")
    world_boundaries = world_outlines(outlines)
    for name, model in (
        ("registry.json", registry),
        ("boundaries.json", world_boundaries),
        ("world_metric.json", world),
        ("parameters.json", params),
        ("limitations.json", limitations),
    ):
        dump(json.loads(model.model_dump_json(by_alias=True)), out / name)
        written.append(out / name)

    sources = [
        SourceEntry(
            name="Natural Earth 50 m admin 0 countries (outlines)",
            licence=PUBLIC_DOMAIN,
            attribution="Made with Natural Earth",
            sha256=sha256_of(outlines),
        )
    ]
    sources += [
        SourceEntry(name=f"outputs/{rel}", licence=LICENCE, attribution=ATTRIBUTION, sha256=digest)
        for rel, digest in sorted(source.read_log.items())
    ]
    manifest = Manifest(
        contract_version=CONTRACT_VERSION,  # type: ignore[arg-type]
        bundle_version=f"{source.round_id}-bundle",
        bundle_kind="real",
        official_round=source.round_id,
        methodology_version=source.methodology_version,
        code_commit=source.code_commit,
        files=[
            FileEntry(
                path=p.name,
                bytes=p.stat().st_size,
                sha256=sha256_of(p),
                licence=PUBLIC_DOMAIN if p.name == "boundaries.json" else LICENCE,
                attribution="Made with Natural Earth"
                if p.name == "boundaries.json"
                else ATTRIBUTION,
            )
            for p in sorted(written)
        ],
        sources=sources,
    )
    dump(json.loads(manifest.model_dump_json()), out / "manifest.json")
    problems = validate_bundle(out)
    if problems:
        raise SourceError("the exported folder does not validate: " + "; ".join(problems))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--round", required=True, dest="round_id")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--countries", nargs="*")
    args = parser.parse_args(argv)
    try:
        folder = export(args.data_dir, args.round_id, args.out, args.countries)
    except SourceError as exc:
        print(f"export stopped: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {len(list(folder.iterdir()))} files to {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
