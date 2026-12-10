"""Build the canonical GEM unit table of M1 from the pinned Global Integrated Power Tracker xlsx (M-M1-01, M-F1-06, OQ-120).

Input : the xlsx pinned by `scripts/data/acquire_gem_trackers.py` (default `raw/gem/_global/<pinned name>`), sheet "Power facilities".
Output: `GEOFREA_DATA_DIR/raw/gem_canonical_v2/` (the operational table of M1) with
    gem_canonical_units.parquet               one row per GEM unit/phase of hydro, solar and wind in the configured countries, ALL statuses
    gem_canonical_units_cc_by.parquet         records classified CC-BY-4.0
    gem_canonical_units_cc_by_nc.parquet      records classified CC-BY-NC-4.0 (TransitionZero)
    gem_canonical_units_unassigned.parquet    records whose licence the source does not let us decide
    manifest.json                             input and output sha256, row counts, licence status, builder identity
Existing artifacts are never overwritten; `--plan` (the default) writes nothing.

Rules (METHODOLOGY M-M1-01, M-M1-05, A-09):
- Nothing is dropped: status and technology are kept raw next to the normalised value; `in_m1_scope` marks the four statuses of M-M1-01.
- Unknown hydro technology stays `unknown`; an unseen label stops the build. `has_storage` is NOT produced: the xlsx field "Associated
  storage" is empty for every hydro unit, so storage typology comes only from the `Technology` label.
- Licence, per record, from the source's own rule (About sheet, August 2026 release): a record with a "TZ ID" in the column
  "Other IDs (unit/phase)" was partially or fully sourced from TransitionZero (CC BY-NC 4.0), the whole record is then CC-BY-NC-4.0;
  the file is otherwise distributed under CC BY 4.0. Therefore: TZ ID present -> CC-BY-NC-4.0; column present, cell without any TZ
  mention -> CC-BY-4.0; column ABSENT from the xlsx, or a cell that mentions TZ without matching the identifier pattern -> unassigned.
  The identifier format is not documented in the xlsx, so the pattern is never guessed: with the column present the build needs
  `--tz-id-pattern` (a regex) and stops without it. Names, capacities or locations are never used (a unit name such as "TZ-7-8" is a name).
- Country is the GEM label (and both countries of a binational hydro unit); the polygon test (GADM) belongs to the consumer.
No network access. Run (repository root, `.venv`): python scripts/data/build_gem_canonical.py [--xlsx PATH] [--tz-id-pattern REGEX] [--out DIR] [--plan | --run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

BUILDER_VERSION = "1"
SHEET = "Power facilities"
TYPE_TECH = {"hydropower": "hydro", "utility-scale solar": "solar", "wind": "wind"}
M1_STATUSES = {"operating", "construction", "pre-construction", "announced"}
HYDRO_TYPOLOGY = {
    "conventional storage": "reservoir",
    "run-of-river": "run_of_river",
    "pumped storage": "pumped_storage",
    "conventional and run-of-river": "mixed_reservoir_run_of_river",
    "conventional and pumped storage": "mixed_reservoir_pumped",
    "unknown": "unknown",
}
OTHER_IDS = "Other IDs (unit/phase)"
UNIT_ID = "GEM unit/phase ID"
LIC_BY, LIC_NC, LIC_NONE = "CC-BY-4.0", "CC-BY-NC-4.0", "unassigned"
PARTITIONS = {LIC_BY: "cc_by", LIC_NC: "cc_by_nc", LIC_NONE: "unassigned"}
COLUMNS = {
    "GEM unit/phase ID": "gem_unit_id",
    "GEM location ID": "gem_location_id",
    "Type": "type_raw",
    "Country/area": "gem_country",
    "Plant / Project name": "plant_name",
    "Unit / Phase name": "unit_name",
    "Capacity (MW)": "capacity_mw",
    "Status": "status_raw",
    "Start year": "start_year",
    "Retired year": "retired_year",
    "Technology": "technology_raw",
    "Latitude": "lat",
    "Longitude": "lon",
    "Location accuracy": "location_accuracy",
    "Subnational unit (state, province)": "subnational_unit",
    "Country/area 1 (hydropower only)": "hydro_country_1",
    "Country/area 2 (hydropower only)": "hydro_country_2",
    "Country/area 1 Capacity (MW) (hydropower only)": "hydro_capacity_1_mw",
    "Country/area 2 Capacity (MW) (hydropower only)": "hydro_capacity_2_mw",
    "River / Watercourse (hydropower only)": "river",
    "Associated storage": "associated_storage_raw",
    "GEM.Wiki URL": "gem_wiki_url",
}


class GemCanonicalError(ValueError):
    """Input missing, malformed or ambiguous (A-09: fail loud)."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hydro_typology(raw: pd.Series) -> pd.Series:
    clean = raw.astype("string").str.strip().str.lower().fillna("unknown")
    unseen = sorted(set(clean) - set(HYDRO_TYPOLOGY))
    if unseen:
        raise GemCanonicalError(
            f"unseen hydro technology label(s) {unseen}; extend HYDRO_TYPOLOGY explicitly"
        )
    return clean.map(HYDRO_TYPOLOGY)


def classify_license(raw: pd.DataFrame, tz_pattern: str | None) -> tuple[pd.Series, str]:
    """Licence per record and the reason of the rule applied (see the module docstring)."""
    if OTHER_IDS not in raw.columns:
        return pd.Series(
            LIC_NONE, index=raw.index
        ), f"column '{OTHER_IDS}' absent from the xlsx: the TZ rule cannot be applied"
    if not tz_pattern:
        raise GemCanonicalError(
            f"column '{OTHER_IDS}' is present: pass --tz-id-pattern (the TZ ID format is not documented in the xlsx)"
        )
    cell = raw[OTHER_IDS].astype("string").fillna("")
    tz = cell.str.contains(tz_pattern, regex=True)
    mention = cell.str.contains(r"(?i)\bTZ\b|TransitionZero", regex=True)
    lic = pd.Series(LIC_BY, index=raw.index)
    lic[mention & ~tz] = LIC_NONE
    lic[tz] = LIC_NC
    return lic, f"column '{OTHER_IDS}' present; TZ ID pattern {tz_pattern!r}"


def read_crosswalk(paths: list[Path]) -> pd.DataFrame:
    """`GEM unit/phase ID` -> `Other IDs (unit/phase)` from official GEM releases that carry both fields (`.csv` is the test seam).

    Every sheet holding both columns is used. A unit id that appears twice with different cells is ambiguous and stops the build."""
    parts = []
    for path in paths:
        if path.suffix.lower() == ".csv":
            sheets = {"csv": pd.read_csv(path)}
        else:
            try:
                sheets = pd.read_excel(path, sheet_name=None)
            except ImportError as exc:
                raise GemCanonicalError("reading the crosswalk needs openpyxl") from exc
        found = False
        for df in sheets.values():
            if {UNIT_ID, OTHER_IDS} <= set(df.columns):
                found = True
                parts.append(df[[UNIT_ID, OTHER_IDS]])
        if not found:
            raise GemCanonicalError(
                f"crosswalk {path.name} has no sheet with '{UNIT_ID}' and '{OTHER_IDS}'"
            )
    cw = pd.concat(parts, ignore_index=True)
    cw[OTHER_IDS] = cw[OTHER_IDS].astype("string").fillna("")
    cw = cw.drop_duplicates()
    if cw[UNIT_ID].duplicated().any():
        raise GemCanonicalError("crosswalk: a unit id appears with different 'Other IDs' cells")
    return cw


def read_source(path: Path) -> pd.DataFrame:
    """The pinned xlsx (needs openpyxl, which is not a declared dependency of the project); `.csv` with the same header is a test seam."""
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path)
    try:
        return pd.read_excel(path, sheet_name=SHEET)
    except ImportError as exc:
        raise GemCanonicalError(
            "reading the xlsx needs openpyxl in the active environment (pip install openpyxl)"
        ) from exc


def build_table(
    xlsx: Path,
    countries: dict[str, str],
    tz_pattern: str | None = None,
    crosswalks: list[Path] | None = None,
) -> tuple[pd.DataFrame, str]:
    """Canonical unit table and the licence rule applied. `countries` maps ISO3 to the GEM country label."""
    raw = read_source(xlsx)
    missing = sorted(set(COLUMNS) - set(raw.columns))
    if missing:
        raise GemCanonicalError(f"xlsx lacks column(s) {missing}")
    if raw["GEM unit/phase ID"].isna().any() or raw["GEM unit/phase ID"].duplicated().any():
        raise GemCanonicalError("GEM unit/phase ID must be unique and complete")
    unknown_types = sorted(
        set(raw["Type"].dropna())
        - set(TYPE_TECH)
        - {"oil/gas", "coal", "bioenergy", "nuclear", "geothermal"}
    )
    if unknown_types:
        raise GemCanonicalError(f"unseen GEM Type value(s) {unknown_types}")
    raw = raw[raw["Type"].isin(TYPE_TECH)]
    label_to_iso = {v: k for k, v in countries.items()}
    labels = set(label_to_iso)
    in_country = raw["Country/area"].isin(labels)
    binational = (raw["Type"] == "hydropower") & (
        raw["Country/area 1 (hydropower only)"].isin(labels)
        | raw["Country/area 2 (hydropower only)"].isin(labels)
    )
    sub = raw[in_country | binational]
    sub = sub.copy()
    if crosswalks and OTHER_IDS not in sub.columns:
        # enrich the licence metadata only, by the stable unit id; the analytic rows are never replaced
        cw = read_crosswalk(crosswalks).set_index(UNIT_ID)[OTHER_IDS]
        sub[OTHER_IDS] = sub[UNIT_ID].map(cw)
        lic, reason = classify_license(sub, tz_pattern)
        lic[sub[OTHER_IDS].isna()] = LIC_NONE  # unit not in any official crosswalk: no inference
        reason = "crosswalk by unit id; " + reason + "; units absent from the crosswalk: unassigned"
    else:
        lic, reason = classify_license(sub, tz_pattern)
    df = sub[list(COLUMNS)].rename(columns=COLUMNS).copy()
    df["other_ids_raw"] = sub[OTHER_IDS] if OTHER_IDS in sub.columns else pd.NA
    df["license_record"] = lic
    df["tech"] = df["type_raw"].map(TYPE_TECH)
    df["country_iso3"] = df["gem_country"].map(
        label_to_iso
    )  # null when only the second country of a binational unit is in scope
    df["is_binational"] = df["hydro_country_2"].notna() & df["hydro_country_1"].notna()
    df["status"] = df["status_raw"].astype("string").str.strip().str.lower()
    df["in_m1_scope"] = df["status"].isin(M1_STATUSES)
    hydro = df["tech"] == "hydro"
    df["hydro_typology"] = pd.Series(pd.NA, index=df.index, dtype="string")
    df.loc[hydro, "hydro_typology"] = _hydro_typology(df.loc[hydro, "technology_raw"])
    for col in df.columns[
        df.dtypes == object
    ]:  # mixed int/str cells (e.g. unit names) cannot be written to parquet
        df[col] = df[col].astype("string")
    return df.sort_values("gem_unit_id", kind="mergesort").reset_index(drop=True), reason


def counts(df: pd.DataFrame) -> dict:
    g = df.groupby(["country_iso3", "tech", "status"], dropna=False).agg(
        n=("gem_unit_id", "size"), mw=("capacity_mw", "sum")
    )
    return {
        f"{i}/{t}/{s}": {"n": int(r.n), "mw": round(float(r.mw), 3)}
        for (i, t, s), r in g.iterrows()
    }


def plan(
    xlsx: Path,
    countries: dict[str, str],
    tz_pattern: str | None = None,
    crosswalks: list[Path] | None = None,
) -> dict:
    """Everything `build` would write, computed in memory; writes nothing."""
    if not xlsx.is_file():
        raise GemCanonicalError(f"xlsx not found: {xlsx}")
    df, reason = build_table(xlsx, countries, tz_pattern, crosswalks)
    return {
        "rows": len(df),
        "license_rule": reason,
        "license_counts": df["license_record"].value_counts().to_dict(),
        "in_m1_scope": int(df["in_m1_scope"].sum()),
        "counts": counts(df),
        "_df": df,
    }


def build(
    xlsx: Path,
    out_dir: Path,
    countries: dict[str, str],
    tz_pattern: str | None = None,
    crosswalks: list[Path] | None = None,
    crosswalk_meta: list[dict] | None = None,
) -> dict:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise GemCanonicalError(f"{out_dir} already has artifacts; they are never overwritten")
    pl = plan(xlsx, countries, tz_pattern, crosswalks)
    df = pl.pop("_df")
    final_dir, out_dir = out_dir, out_dir.with_name(out_dir.name + ".building")
    if out_dir.exists():
        raise GemCanonicalError(
            f"{out_dir} is left over from a failed build; inspect and remove it"
        )
    out_dir.mkdir(parents=True)
    outputs = {"gem_canonical_units.parquet": df}
    for lic, tag in PARTITIONS.items():
        outputs[f"gem_canonical_units_{tag}.parquet"] = df[df["license_record"] == lic]
    manifest_outputs = {}
    for name, frame in outputs.items():
        p = out_dir / name
        frame.to_parquet(p, index=False)
        manifest_outputs[name] = {"rows": len(frame), "sha256": sha256_file(p)}
    n_unassigned = int((df["license_record"] == LIC_NONE).sum())
    manifest = {
        "builder": "scripts/data/build_gem_canonical.py",
        "builder_version": BUILDER_VERSION,
        "builder_sha256": sha256_file(Path(__file__)),
        "built_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "input": {
            "file": xlsx.name,
            "sha256": sha256_file(xlsx),
            "sheet": SHEET,
            "release": "Global Integrated Power Tracker",
        },
        "countries": countries,
        "license_crosswalks": [
            {"file": c.name, "sha256": sha256_file(c), **(m or {})}
            for c, m in zip(crosswalks or [], (crosswalk_meta or []) + [{}] * len(crosswalks or []))
        ],
        "license": {
            "file_level": "CC BY 4.0 (About sheet); records with a TZ ID in 'Other IDs (unit/phase)' are CC BY-NC 4.0 (TransitionZero)",
            "rule_applied": pl["license_rule"],
            "counts": pl["license_counts"],
            "record_level_separation": n_unassigned == 0,
            "records_unassigned": n_unassigned,
        },
        "hydro_typology_counts": df[df["tech"] == "hydro"]["hydro_typology"]
        .value_counts(dropna=False)
        .to_dict(),
        "has_storage": "not produced: Associated storage is empty for every hydro unit of the xlsx",
        "rows": len(df),
        "counts": pl["counts"],
        "outputs": manifest_outputs,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, default=str), encoding="utf-8"
    )
    if final_dir.exists():
        final_dir.rmdir()  # empty by the check above
    out_dir.rename(final_dir)
    return manifest


def main(argv: list[str] | None = None) -> int:
    repo = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo / "src"))
    from geofrea.core import paths as core_paths
    from geofrea.core.config_loader import load_countries

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--xlsx", type=Path, default=None)
    ap.add_argument("--tz-id-pattern", default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument(
        "--crosswalk",
        type=Path,
        action="append",
        default=[],
        help="official GEM release carrying 'Other IDs (unit/phase)'; repeatable; enriches licence metadata only",
    )
    ap.add_argument(
        "--crosswalk-meta",
        action="append",
        default=[],
        help="release|url|date for the matching --crosswalk, recorded in the manifest",
    )
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--plan", action="store_true", help="default: compute and print, write nothing"
    )
    mode.add_argument(
        "--run", action="store_true", help="write the artifacts (never over existing ones)"
    )
    a = ap.parse_args(argv)
    gem_dir = core_paths.fetched_raw("gem", "_global")
    xlsx = a.xlsx or next(
        iter(sorted(gem_dir.glob("gem_global_integrated_power_tracker_*.xlsx"))), None
    )
    if xlsx is None:
        raise GemCanonicalError(f"no pinned xlsx in {gem_dir}")
    out = a.out or core_paths.fetched_raw("gem_canonical_v2", "_global").parent
    countries = {
        iso: c["gem_country_name"]
        for iso, c in load_countries(repo / "config" / "countries.yaml").items()
        if c.get("gem_country_name")
    }
    if a.run:
        meta = [dict(zip(("release", "url", "date"), x.split("|"))) for x in a.crosswalk_meta]
        m = build(xlsx, out, countries, a.tz_id_pattern, a.crosswalk or None, meta)
        print(f"wrote {out}: {m['rows']} units; licence {m['license']['counts']}")
    else:
        pl = plan(xlsx, countries, a.tz_id_pattern, a.crosswalk or None)
        pl.pop("_df")
        print(json.dumps({k: v for k, v in pl.items() if k != "counts"}, indent=2, default=str))
        print(f"--plan: nothing written (target {out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
