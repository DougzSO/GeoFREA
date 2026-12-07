"""Validate the F5 and F6 products of one country computed on the F4 v2 tables (L-266). Read only; writes only the report.

    python scripts/audit/validate_f5_f6_f4v2.py <ISO> --out docs/evidence/f5f6_f4v2

Reads `GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/{technical_potential,lcoe_modeling,climate_forcing}` and, for the schema and reference-member
comparison only, `outputs/<ISO>/` (CMIP6 chain, never written). Each check is PASS or FAIL with the counts behind it:
  members     the members of every F5 and F6 table equal the members of `members__0p05.yaml` (m0 + five models x three SSPs, 2041-2070); none of 2071-2100
  values      finite, non-negative energy and capacity, capacity factor in (0, 1), finite positive nominal LCOE, ordered P10 <= P50 <= P90
  consistency the aggregates recomputed from the per-cell tables (E, P, cells, eligible area); supply curve monotone and ending at the member total
  schema      same columns and dtypes as the CMIP6 chain tables; the reference member m0 has the same cells, eligible area and capacity
  integrity   every output file of the run manifest exists with its SHA-256; the inputs match the F4 v2 files; nothing under `outputs/<ISO>` is newer than the run start
  units       energy in TWh and MWh, capacity in GW and MW, area in km2, LCOE as the column of the CMIP6 chain (ranges reported)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import paths as core_paths

SCEN = ("central", "permissive", "restrictive")
TECH = ("solar", "wind")
ID = re.compile(
    r"^v2_(gfdl-esm4|ipsl-cm6a-lr|mpi-esm1-2-hr|mri-esm2-0|ukesm1-0-ll)_r\d+i\d+p\d+f\d+_(ssp126|ssp370|ssp585)_2041_2070$"
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, group: str, name: str, ok: bool, detail: str) -> None:
        self.checks.append(
            {"group": group, "check": name, "result": "PASS" if ok else "FAIL", "detail": detail}
        )
        print("PASS" if ok else "FAIL", group, name, "-", detail, flush=True)

    @property
    def failed(self) -> int:
        return sum(c["result"] == "FAIL" for c in self.checks)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iso")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    iso = args.iso.upper()
    data = core_paths.data_root()
    v2 = data / "outputs_f4v2" / iso
    v1 = data / "outputs" / iso
    pot, lco, clim = (
        v2 / "technical_potential" / "data",
        v2 / "lcoe_modeling" / "data",
        v2 / "climate_forcing" / "data",
    )
    v1pot, v1lco = v1 / "technical_potential" / "data", v1 / "lcoe_modeling" / "data"
    rep = Report()

    entries = yaml.safe_load((clim / "members__0p05.yaml").read_text(encoding="utf-8"))["members"]
    expected = [e["member"] for e in entries]
    n_ok = (
        len(expected) == 16
        and expected[0] == "m0"
        and all(ID.match(m) for m in expected[1:])
        and len({m.split("_")[1] for m in expected[1:]}) == 5
    )
    rep.add(
        "members",
        "members__0p05.yaml",
        n_ok,
        f"{len(expected)} members: m0 + {len(expected) - 1}; models {sorted({m.split('_')[1] for m in expected[1:]})}; ssps {sorted({m.split('_')[3] for m in expected[1:]})}",
    )
    expected_set = set(expected)

    for tech in TECH:
        agg = pd.read_parquet(pot / f"potential_aggregates_{tech}__0p05.parquet")
        v1agg = pd.read_parquet(v1pot / f"potential_aggregates_{tech}__0p05.parquet")
        rep.add(
            "schema",
            f"aggregates_{tech}",
            list(agg.columns) == list(v1agg.columns)
            and agg.dtypes.astype(str).tolist() == v1agg.dtypes.astype(str).tolist(),
            f"{len(agg.columns)} columns equal to the CMIP6 chain: {list(agg.columns) == list(v1agg.columns)}",
        )
        for sc in SCEN:
            a = agg[agg.scenario == sc]
            rep.add(
                "members",
                f"aggregates_{tech}_{sc}",
                set(a.member) == expected_set and len(a) == 16,
                f"{len(a)} rows, members equal to members.yaml: {set(a.member) == expected_set}",
            )
            pt = pd.read_parquet(pot / f"potential_{tech}__{sc}__0p05.parquet")
            pt["member"] = pt["member"].astype(str)
            rep.add(
                "members",
                f"potential_{tech}_{sc}",
                set(pt.member) == expected_set,
                f"{pt.member.nunique()} members, {len(pt)} rows",
            )
            finite = np.isfinite(pt[["P_MW", "CF", "E_MWh"]].to_numpy()).all()
            rep.add(
                "values",
                f"potential_{tech}_{sc}",
                bool(
                    finite
                    and (pt.P_MW >= 0).all()
                    and (pt.E_MWh >= 0).all()
                    and ((pt.CF >= 0) & (pt.CF <= 1)).all()
                ),
                f"CF {pt.CF.min():.4f}..{pt.CF.max():.4f}, E_MWh max {pt.E_MWh.max():.1f}, P_MW max {pt.P_MW.max():.1f}",
            )
            by = pt.groupby("member").agg(
                E=("E_MWh", "sum"), P=("P_MW", "sum"), n=("cell_id", "nunique")
            )
            a = a.set_index("member").loc[by.index]
            dE = (a["E_TWh"] - by["E"] / 1e6).abs().max()
            dP = (a["P_GW"] - by["P"] / 1e3).abs().max()
            rep.add(
                "consistency",
                f"aggregates_vs_cells_{tech}_{sc}",
                bool(
                    dE < 1e-6
                    and dP < 1e-6
                    and (a["n_cells"] - a["n_cells_absent"] == by["n"]).all()
                ),
                f"max |dE| {dE:.2e} TWh, max |dP| {dP:.2e} GW",
            )
            rep.add(
                "consistency",
                f"eligible_area_constant_{tech}_{sc}",
                bool(
                    a["eligible_area_km2"].nunique() == 1 or np.ptp(a["eligible_area_km2"]) < 1e-6
                ),
                f"{a['eligible_area_km2'].iloc[0]:.3f} km2 in every member (n_cells_absent max {int(a['n_cells_absent'].max())})",
            )
            old = v1agg[(v1agg.scenario == sc) & (v1agg.member == "m0")].iloc[0]
            new = a.loc["m0"]
            same = (
                old["n_cells"] == new["n_cells"]
                and abs(old["eligible_area_km2"] - new["eligible_area_km2"])
                <= 1e-9 * old["eligible_area_km2"]
                and abs(old["P_GW"] - new["P_GW"]) <= 1e-9 * max(old["P_GW"], 1e-12)
            )
            rep.add(
                "schema",
                f"m0_same_cells_area_capacity_{tech}_{sc}",
                bool(same),
                f"n_cells {old['n_cells']} / {new['n_cells']}, eligible {old['eligible_area_km2']:.3f} / {new['eligible_area_km2']:.3f}, P_GW {old['P_GW']:.4f} / {new['P_GW']:.4f}, E_TWh m0 CMIP6 chain {old['E_TWh']:.4f} / v2 {new['E_TWh']:.4f}",
            )
            del pt

        sm = pd.read_parquet(lco / f"lcoe_summary_{tech}__0p05.parquet")
        v1sm_cols = list(pd.read_parquet(v1lco / f"lcoe_summary_{tech}__0p05.parquet").columns)
        rep.add(
            "schema",
            f"lcoe_summary_{tech}",
            list(sm.columns) == v1sm_cols,
            f"columns equal to the CMIP6 chain: {list(sm.columns) == v1sm_cols}",
        )
        rep.add(
            "members",
            f"lcoe_summary_{tech}",
            set(sm.member) == expected_set,
            f"{sm.member.nunique()} members, {len(sm)} rows",
        )
        ok = bool(
            np.isfinite(sm[["lcoe_nominal", "lcoe_p10", "lcoe_p50", "lcoe_p90"]].to_numpy()).all()
            and (sm.lcoe_nominal > 0).all()
            and (sm.lcoe_p10 <= sm.lcoe_p50 + 1e-9).all()
            and (sm.lcoe_p50 <= sm.lcoe_p90 + 1e-9).all()
        )
        rep.add(
            "values",
            f"lcoe_summary_{tech}",
            ok,
            f"lcoe_nominal {sm.lcoe_nominal.min():.2f}..{sm.lcoe_nominal.max():.2f} (median {sm.lcoe_nominal.median():.2f}); n_nonfinite sum {int(sm.n_nonfinite.sum())}",
        )
        sc_tab = pd.read_parquet(lco / f"supply_curve_{tech}__0p05.parquet")
        mono = bool(
            sc_tab.groupby("member")[["cum_P_GW", "cum_E_TWh"]]
            .apply(lambda g: (g.diff().dropna() >= -1e-9).all().all())
            .all()
        )
        ptc = pd.read_parquet(pot / f"potential_{tech}__central__0p05.parquet")
        ptc["member"] = ptc["member"].astype(str)
        # F6 drops the cell-members whose nominal LCOE is not finite (documented, `n_excluded`): the curve ends at the total of the kept ones
        kept = ptc.merge(sm[["cell_id", "member"]], on=["cell_id", "member"], how="inner")
        dropped = ptc.merge(
            sm[["cell_id", "member"]], on=["cell_id", "member"], how="left", indicator=True
        ).query("_merge == 'left_only'")
        dropped_cells = sorted(dropped["cell_id"].unique().tolist())
        old_ptc = pd.read_parquet(
            v1pot / f"potential_{tech}__central__0p05.parquet", columns=["cell_id", "member"]
        )
        old_sm = pd.read_parquet(
            v1lco / f"lcoe_summary_{tech}__0p05.parquet", columns=["cell_id", "member"]
        )
        old_dropped = sorted(
            old_ptc.assign(member=old_ptc["member"].astype(str))
            .merge(old_sm, on=["cell_id", "member"], how="left", indicator=True)
            .query("_merge == 'left_only'")["cell_id"]
            .unique()
            .tolist()
        )
        tot = kept.groupby("member").agg(P=("P_MW", "sum"), E=("E_MWh", "sum"))
        last = (
            sc_tab.sort_values("rank").groupby("member").tail(1).set_index("member").loc[tot.index]
        )
        end_ok = bool(
            ((last["cum_P_GW"] - tot["P"] / 1e3).abs().max() < 1e-6)
            and ((last["cum_E_TWh"] - tot["E"] / 1e6).abs().max() < 1e-6)
        )
        rep.add(
            "consistency",
            f"supply_curve_{tech}",
            mono and end_ok and set(sc_tab.member) == expected_set,
            f"monotone {mono}; ends at the total of the cell-members kept by F6 {end_ok}",
        )
        rep.add(
            "consistency",
            f"f6_excluded_cells_{tech}",
            dropped_cells == old_dropped,
            f"cells dropped by F6 (non-finite LCOE): v2 {dropped_cells}, CMIP6 chain {old_dropped}; {len(dropped)} cell-members",
        )
        for sc in ("permissive", "restrictive"):
            nom = pd.read_parquet(lco / f"lcoe_nominal_{tech}__{sc}__0p05.parquet")
            rep.add(
                "members",
                f"lcoe_nominal_{tech}_{sc}",
                set(nom.member) == expected_set and bool(np.isfinite(nom.lcoe_nominal).all()),
                f"{nom.member.nunique()} members, {len(nom)} rows",
            )

    manifest = json.loads((v2 / "RUN_F5_F6_MANIFEST.json").read_text(encoding="utf-8"))
    bad = [
        rel
        for rel, h in manifest["outputs_sha256"].items()
        if not (v2 / rel).is_file() or sha256(v2 / rel) != h
    ]
    rep.add(
        "integrity",
        "outputs_sha256",
        not bad and len(manifest["outputs_sha256"]) >= 28,
        f"{len(manifest['outputs_sha256'])} files, {len(bad)} missing or different",
    )
    badin = [rel for rel, h in manifest["inputs"].items() if sha256(data / rel) != h]
    rep.add(
        "integrity",
        "inputs_sha256",
        not badin,
        f"{len(manifest['inputs'])} F4 v2 files, {len(badin)} different from the hash taken at the run",
    )
    started = datetime.fromisoformat(manifest["started_utc"]).timestamp()
    newer = [str(p) for p in v1.rglob("*") if p.is_file() and p.stat().st_mtime >= started]
    rep.add(
        "integrity",
        "outputs_not_written",
        not newer,
        f"{len(newer)} files of outputs/{iso} newer than the run start {manifest['started_utc']}",
    )
    rep.add(
        "integrity",
        "provenance",
        manifest.get("f4_version") == "v2"
        and manifest.get("scale") == "0p05deg"
        and "git_head" in manifest,
        f"git {manifest.get('git_head')}, production flag {manifest.get('production_flag')}",
    )

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{iso}_0p05deg_f5_f6_validation.json").write_text(
        json.dumps({"country": iso, "failed": rep.failed, "checks": rep.checks}, indent=1),
        encoding="utf-8",
    )
    print(f"{iso}: {len(rep.checks) - rep.failed} PASS, {rep.failed} FAIL")
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
