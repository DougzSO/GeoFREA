"""Write a README.md into an outputs folder that says what every phase folder and file holds.

  python scripts/maintenance/build_output_guide.py <outputs_dir> [--countries BRA IND PRT]

One `README.md` at the top and one per country. Descriptions of files are read from the files themselves (columns, bands, size),
so they cannot drift from the content. Nothing but the README files is written; no result is read into a computation.
"""

from __future__ import annotations

import argparse
import datetime
import subprocess
from pathlib import Path

import pyarrow.parquet as pq
import rasterio

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_COLUMNS = 14

GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("1. Input data and quality", (
        ("data_acquisition", "Which input layers the country has and where each one comes from."),
        ("data_quality_audit", "Checks of the input layers: coverage, CRS, resolution, nodata."),
        ("external_inputs", "Status of the inputs that are prepared outside the pipeline."),
    )),
    ("2. Territory", (
        ("grid_alignment", "All input layers on one common grid: terrain, land cover, population, resources, distances."),
        ("siting_layers", "Layers used to place plants: resource, air density and distances."),
        ("land_eligibility", "Which land can host solar and wind under the restrictive, central and permissive scenarios."),
    )),
    ("3. Climate and hazards", (
        ("climate_forcing", "Climate change factors per member, scenario and time window."),
        ("climate_maps", "Maps of the climate change factors."),
        ("hazard_context", "Climate hazards as context: heat, rainfall, gusts."),
        ("hydrology_forcing", "Change of river discharge for the hydro fleet."),
    )),
    ("4. Potential and cost", (
        ("technical_potential", "Capacity and energy that the eligible land can host."),
        ("potential_maps", "Maps and figures of the technical potential."),
        ("lcoe_modeling", "Levelised cost of electricity (LCOE) and supply curves."),
        ("lcoe_maps", "Maps and figures of the LCOE."),
    )),
    ("5. Fleet, supply gap and expansion", (
        ("fleet_risk", "Climate risk of the existing power plants."),
        ("supply_gap", "Gap between demand and what the fleet supplies."),
        ("adaptive_expansion", "Portfolios of new capacity that cover the gap."),
        ("climate_evaluation", "Evaluation of the pre-registered hypotheses across the climate members."),
    )),
    ("6. Synthesis and checks", (
        ("results_synthesis", "Tables and figures of the official round."),
        ("external_validation", "Comparison of the results with published figures and known plants."),
        ("overview", "A few maps and one table to see the country at a glance. Start here."),
    )),
)  # fmt: skip

NAMING = """## How to read the file names
- `__0p05`, `__0p1`: cell size of the analysis, in degrees.
- `central`, `restrictive`, `permissive`: land eligibility scenario.
- `ssp126`, `ssp370`, `ssp585`: emission scenario.
- `solar`, `wind`: technology.
- `m3_`: tables of the adaptive expansion phase.
- Each phase folder has `data/` (rasters and tables for programs), `tables/` (tables to read), `figures/` (charts) and `maps/`.
"""


def describe(path: Path) -> str:
    """One line about the content of `path`, taken from the file itself."""
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        meta = pq.ParquetFile(path)
        names = [n for n in meta.schema_arrow.names if not n.startswith("__")]
        shown = ", ".join(names[:MAX_COLUMNS]) + (f", and {len(names) - MAX_COLUMNS} more" if len(names) > MAX_COLUMNS else "")
        return f"table, {meta.metadata.num_rows} rows: {shown}"
    if suffix == ".tif":
        with rasterio.open(path) as src:
            unit = src.units[0] or src.tags().get("units", "")
            bands = f", {src.count} bands" if src.count > 1 else ""
            return f"raster {src.width} x {src.height}{bands}, {src.dtypes[0]}{f', unit {unit}' if unit else ''}"
    if suffix == ".csv":
        with path.open(encoding="utf-8-sig") as handle:
            return f"table: {handle.readline().strip().replace(',', ', ')}"
    return {".png": "figure", ".pdf": "figure", ".json": "record (settings, counts, provenance)",
            ".yaml": "record (settings, members)", ".md": "text table", ".tex": "LaTeX table", ".txt": "text report"}.get(suffix, "file")  # fmt: skip


def phase_section(folder: Path, name: str, what: str) -> list[str]:
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix != ".cachekey" and p.name != "README.md")
    lines = [f"### `{name}/`", what, ""]
    if not files:
        return [*lines, "No files.", ""]
    lines += ["| File | Content |", "|---|---|"]
    lines += [f"| `{p.relative_to(folder).as_posix()}` | {describe(p).replace('|', '/')} |" for p in files]
    return [*lines, ""]


def country_guide(folder: Path) -> str:
    lines = [f"# {folder.name}: guide to the outputs", "", "Phases in reading order. Start with `overview/`.", "", NAMING]
    known = set()
    for title, phases in GROUPS:
        present = [(n, w) for n, w in phases if (folder / n).is_dir()]
        known |= {n for n, _ in phases}
        if present:
            lines += [f"## {title}", ""]
            for name, what in present:
                lines += phase_section(folder / name, name, what)
    other = sorted(p.name for p in folder.iterdir() if p.is_dir() and p.name not in known)
    if other:
        lines += ["## Folders outside the current layout", "", *[f"- `{n}/`" for n in other], ""]
    return "\n".join(lines)


def top_guide(countries: list[str]) -> str:
    commit = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"], check=False, capture_output=True, text=True).stdout.strip()
    lines = [
        "# GeoFREA outputs", "",
        f"Guide written on {datetime.date.today().isoformat()} with the code at commit `{commit or 'unknown'}`.",
        "The run id and code of each result are in the `manifest.json` of its country.", "",
        "## Countries", "", *[f"- [`{c}/`]({c}/README.md)" for c in countries], "",
        "## Reading order inside a country", "",
    ]  # fmt: skip
    lines += [f"{title}: " + ", ".join(f"`{n}`" for n, _ in phases) + "\n" for title, phases in GROUPS]
    return "\n".join(lines)


def build(outputs: Path, countries: list[str] | None = None) -> list[Path]:
    countries = countries or sorted(p.parent.name for p in outputs.glob("*/manifest*.json") if len(p.parent.name) == 3)
    countries = sorted(set(countries))
    written = []
    for iso in countries:
        target = outputs / iso / "README.md"
        target.write_text(country_guide(outputs / iso), encoding="utf-8")
        written.append(target)
    top = outputs / "README.md"
    top.write_text(top_guide(countries), encoding="utf-8")
    return [top, *written]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("outputs", type=Path)
    parser.add_argument("--countries", nargs="*")
    args = parser.parse_args()
    for path in build(args.outputs, args.countries):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
