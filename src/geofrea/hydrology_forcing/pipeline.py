"""Build the `hydrology_forcing` table of one country: `delta_dis` per cell for every (GHM, GCM, SSP) member (M-F4-03).

Reads the monthly `dis` files of the 2015soc set already acquired (historical from the 2015soc manifest, futures from the base manifest, the
`soc` field of each entry decides), one member at a time, at the native 0.5 degrees. It does not read or write anything of the solar and wind
chain, and it never fills, interpolates or clips a value.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from geofrea.climate_acquisition.integrity import check_pinned_manifest, verify_files
from geofrea.climate_acquisition.manifest import Manifest
from geofrea.core import paths as core_paths
from geofrea.core.tables import write_table

from .contracts import (
    FLAG_INCOMPLETE,
    FLAG_NO_DATA,
    FLAG_OK,
    FLAG_REF_ZERO,
    FUT_MANIFEST,
    FUTURE,
    GCMS,
    GHMS,
    HIST_MANIFEST,
    HISTORICAL,
    PHASE,
    REFERENCE,
    SCHEMA_VERSION,
    SOC,
    SSPS,
    TABLE_STEM,
    VARIABLE,
    HydrologyForcingRow,
)
from .series import open_dis, window_mean


class HydrologyForcingError(ValueError):
    """The inputs on disk cannot give the table (nothing is filled or estimated)."""


class HydrologySummary(BaseModel):
    """Output model of the phase."""

    model_config = ConfigDict(extra="forbid")

    country_code: str
    n_members: int
    n_cells: int
    n_rows: int
    n_valid: int
    flag_counts: dict[str, int]
    hydrology_forcing: Path


def select_file(
    manifests: Sequence[Manifest], root: Path, *, country: str, ghm: str, gcm: str, scenario: str
) -> Path:
    """The one intact `dis` file of the 2015soc set of (country, GHM, GCM, scenario); a histsoc file never qualifies."""
    found = [
        rel
        for m in manifests
        for rel, e in m.entries.items()
        if (e.get("country"), e.get("ghm"), e.get("gcm"), e.get("scenario"), e.get("variable"))
        == (country, ghm, gcm, scenario, VARIABLE)
        and e.get("soc") == SOC
    ]
    if len(found) != 1:
        raise HydrologyForcingError(
            f"{len(found)} {SOC} files for {country}/{ghm}/{gcm}/{scenario}/{VARIABLE}, expected exactly 1"
        )
    rel = found[0]
    if not any(m.is_intact(rel) for m in manifests if rel in m.entries):
        raise HydrologyForcingError(f"{rel} is registered but not intact")
    return root / rel


def member_frame(country: str, ghm: str, gcm: str, ssp: str, hist: Path, fut: Path) -> pd.DataFrame:
    """The rows of one member: one per cell of the country cut."""
    with open_dis(hist) as dh, open_dis(fut) as df_:
        if not (
            np.array_equal(dh["lat"].values, df_["lat"].values)
            and np.array_equal(dh["lon"].values, df_["lon"].values)
        ):
            raise HydrologyForcingError(
                f"{ghm}/{gcm}/{ssp}: historical and future files are on different grids"
            )
        ref, n_ref = window_mean(dh, REFERENCE)
        fut_m, n_fut = window_mean(df_, FUTURE)
        lat, lon = dh["lat"].values, dh["lon"].values
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    ok_ref, ok_fut = np.isfinite(ref), np.isfinite(fut_m)
    flag = np.full(ref.shape, FLAG_OK, dtype=object)
    partial = ((n_ref > 0) & (n_ref < REFERENCE.n_months)) | (
        (n_fut > 0) & (n_fut < FUTURE.n_months)
    )
    flag[partial] = FLAG_INCOMPLETE
    flag[(n_ref == 0) | (n_fut == 0)] = FLAG_NO_DATA
    flag[(flag == FLAG_OK) & (ref <= 0)] = FLAG_REF_ZERO
    valid = flag == FLAG_OK
    with np.errstate(divide="ignore", invalid="ignore"):
        delta = np.where(valid, fut_m / ref, np.nan)
    return pd.DataFrame(
        {
            "country": country,
            "ghm": ghm,
            "gcm": gcm,
            "ssp": ssp,
            "lat": lat2.ravel(),
            "lon": lon2.ravel(),
            "dis_ref_m3s": np.where(ok_ref, ref, np.nan).ravel(),
            "dis_fut_m3s": np.where(ok_fut, fut_m, np.nan).ravel(),
            "delta_dis": delta.ravel(),
            "n_steps_ref": n_ref.ravel(),
            "n_steps_fut": n_fut.ravel(),
            "flag": flag.ravel().astype(str),
            "valid": valid.ravel(),
        }
    )


def table_path(iso: str, root: Path | None = None) -> Path:
    return (
        core_paths.output_dir(iso, PHASE, "data", outputs=root or core_paths.outputs_dir())
        / f"{TABLE_STEM}_{iso}.parquet"
    )


def verify_hydrology_inputs(
    iso: str,
    raw_root: Path | None = None,
    ghms: Sequence[str] = GHMS,
    gcms: Sequence[str] = GCMS,
    ssps: Sequence[str] = SSPS,
) -> dict[tuple[str, str, str], Path]:
    """Check the two pinned manifests and the SHA-256 of every `dis` file the build reads (M-F4-08); returns the files by (GHM, GCM, scenario).

    It is also the input gate of the phase when it is about to be resumed.
    """
    raw = raw_root or core_paths.fetched_raw("isimip3b", "")
    manifests = [Manifest(raw / HIST_MANIFEST, raw), Manifest(raw / FUT_MANIFEST, raw)]
    check_pinned_manifest(iso, raw / FUT_MANIFEST)
    check_pinned_manifest(iso, raw / HIST_MANIFEST, "manifest_2015soc_pin")
    chosen = {
        (ghm, gcm, scenario): select_file(manifests, raw, country=iso, ghm=ghm, gcm=gcm, scenario=scenario)
        for ghm in ghms
        for gcm in gcms
        for scenario in (HISTORICAL, *ssps)
    }
    records = {raw / rel: e.get("sha256") for m in manifests for rel, e in m.entries.items()}
    verify_files({path: records[path] for path in chosen.values()})
    return chosen


def build_hydrology_forcing(
    iso: str,
    *,
    root: Path | None = None,
    raw_root: Path | None = None,
    ghms: Sequence[str] = GHMS,
    gcms: Sequence[str] = GCMS,
    ssps: Sequence[str] = SSPS,
) -> HydrologySummary:
    """Write `<outputs>/<ISO>/hydrology_forcing/data/hydrology_forcing_<ISO>.parquet`, members in (GHM, GCM, SSP) order. One member in memory at a time."""
    chosen = verify_hydrology_inputs(iso, raw_root, ghms, gcms, ssps)
    frames = []
    for ghm in ghms:
        for gcm in gcms:
            for ssp in ssps:
                frames.append(member_frame(iso, ghm, gcm, ssp, chosen[ghm, gcm, HISTORICAL], chosen[ghm, gcm, ssp]))
    table = pd.concat(frames, ignore_index=True)
    out = table_path(iso, root)
    write_table(table, out, schema_version=SCHEMA_VERSION, row_model=HydrologyForcingRow)
    return HydrologySummary(
        country_code=iso,
        n_members=len(frames),
        n_cells=len(frames[0]),
        n_rows=len(table),
        n_valid=int(table["valid"].sum()),
        flag_counts={k: int(v) for k, v in table["flag"].value_counts().items()},
        hydrology_forcing=out,
    )
