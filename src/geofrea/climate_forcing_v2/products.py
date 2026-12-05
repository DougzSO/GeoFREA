"""Writing of the factor table of one member: atomic, resumable, idempotent, with a manifest of its inputs."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import xarray as xr

from .contracts import FACTOR_COLUMNS, SCHEMA_VERSION, MemberKey


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def factor_table(key: MemberKey, factors: xr.Dataset) -> pd.DataFrame:
    df = factors.to_dataframe().reset_index()
    df.insert(0, "member", key.id)
    df.insert(1, "model", key.model)
    df.insert(2, "ensemble", key.ensemble)
    df.insert(3, "ssp", key.ssp)
    df.insert(4, "window", f"{key.window.start}-{key.window.end}")
    return df[list(FACTOR_COLUMNS)]


def _intact(table: Path, manifest: Path, inputs: dict[str, str]) -> bool:
    if not (table.is_file() and manifest.is_file()):
        return False
    try:
        m = json.loads(manifest.read_text(encoding="utf-8"))
    except ValueError:
        return False
    return m.get("inputs") == inputs and m.get("schema_version") == SCHEMA_VERSION and m.get("sha256") == _sha256(table)


def write_member(out_dir: Path, key: MemberKey, factors: xr.Dataset, input_files: list[Path]) -> str:
    """Write `<id>.parquet` and `<id>.manifest.json`; returns `cached` when both are intact for the same inputs, else `written`.

    The table is written under a temporary name and renamed, the manifest last: a crash leaves no manifest, so the next run
    rewrites. A table with NaN factors is refused (nothing is filled).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    table, manifest = out_dir / f"{key.id}.parquet", out_dir / f"{key.id}.manifest.json"
    inputs = {p.name: _sha256(p) for p in input_files}
    if _intact(table, manifest, inputs):
        return "cached"
    df = factor_table(key, factors)
    if df[["delta_rsds", "delta_wind", "dT"]].isna().any().any():
        raise ValueError(f"{key.id}: factors contain NaN; nothing is published")
    manifest.unlink(missing_ok=True)
    tmp = table.with_suffix(".parquet.part")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, table)
    meta = {"schema_version": SCHEMA_VERSION, "member": key.id, "rows": len(df), "sha256": _sha256(table), "inputs": inputs}
    mtmp = manifest.with_suffix(".json.part")
    mtmp.write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(mtmp, manifest)
    return "written"