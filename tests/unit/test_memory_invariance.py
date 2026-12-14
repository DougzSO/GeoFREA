"""The memory budget changes no result: `memory.max_batch_gb` and `config/memory_budget.json` are operational and stay outside the pre-registered digest.

The only numeric knob is the block size of F6 (`max_batch_gb`); `memory_budget.json` only makes a layer wait and caps a phase.
"""

import ast
import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rasterio
import yaml

from geofrea.core.equivalence import ABS_TOL, REL_TOL
from geofrea.lcoe_modeling.inputs import cells_per_block
from geofrea.lcoe_modeling.maps import build_lcoe_maps

REPO_ROOT = Path(__file__).resolve().parents[2]


def _lcoe_cases():
    spec = importlib.util.spec_from_file_location("lcoe_cases", REPO_ROOT / "tests" / "unit" / "test_lcoe_pipeline.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rasters(cases, folder: Path, out: Path, tech: str) -> dict[str, np.ndarray]:
    """The GeoTIFFs that `lcoe_maps` writes from the F6 tables of one run."""
    cells = folder / "cells"
    cells.mkdir()
    shutil.copy(folder / "candidates" / f"candidates_{tech}__central__0p05.parquet", cells / f"cells_{tech}__central__0p05.parquet")
    members = folder / "members_of_maps.yaml"
    entries = [{"member": m, "window": "ref"} if m == "m0" else {"member": m, "ssp": "SSP3-7.0", "window": "2041-2070"} for m in cases.MEMBERS]
    members.write_text(yaml.safe_dump({"members": entries}), encoding="utf-8")
    result = build_lcoe_maps("ZZZ", [tech], "none", "2041-2070", lcoe_dir=out, cells_dir=cells, members_file=members, figures_dir=folder / "figures", data_dir=folder / "maps")
    arrays = {}
    for key, path in result.rasters.items():
        with rasterio.open(path) as source:
            arrays[key] = source.read(1)
    return arrays


def _tables(out: Path) -> dict[str, pd.DataFrame]:
    return {str(p.relative_to(out)): pd.read_parquet(p) for p in sorted(out.rglob("*.parquet"))}


@pytest.mark.unit
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_the_block_budget_of_f6_changes_no_value_of_any_table(tmp_path, tech):
    cases = _lcoe_cases()
    assert cells_per_block(1e-9, 20) == 1 < cells_per_block(2.5e-6, 20) < cells_per_block(1.0, 20)  # three block sizes
    results, rasters = {}, {}
    for name, gb in (("large", 1.0), ("middle", 2.5e-6), ("tiny", 1e-9)):
        folder = tmp_path / name
        folder.mkdir()
        _, out = cases._run(folder, tech, gb=gb)
        results[name] = _tables(out)
        rasters[name] = _rasters(cases, folder, out, tech)
    large = results["large"]
    assert large and set(large) == set(results["middle"]) == set(results["tiny"])
    assert rasters["large"] and set(rasters["large"]) == set(rasters["middle"]) == set(rasters["tiny"])
    for name in ("middle", "tiny"):
        for key, a in rasters["large"].items():
            np.testing.assert_allclose(rasters[name][key], a, rtol=REL_TOL, atol=ABS_TOL, equal_nan=True, err_msg=f"{name}:{key}")
    for name, a, b in [(f"{size}:{n}", a, results[size][n]) for size in ("middle", "tiny") for n, a in large.items()]:
        assert list(a.columns) == list(b.columns) and len(a) == len(b), name
        for column in a.columns:  # identity columns (cells, zones) are exact; values within the regression tolerance (V-01)
            if a[column].dtype.kind == "f":
                np.testing.assert_allclose(b[column], a[column], rtol=REL_TOL, atol=ABS_TOL, err_msg=f"{name}:{column}", equal_nan=True)
            else:
                pd.testing.assert_series_equal(a[column], b[column], obj=f"{name}:{column}")


@pytest.mark.unit
def test_the_memory_budget_file_only_reaches_the_wait_of_a_layer_and_the_cap_of_a_phase():
    """Every use of `memory_budget.peak_mb` is the `peak_mb=` of the guard, so no computation reads a value of the file."""
    uses = []
    for path in (REPO_ROOT / "src" / "geofrea").rglob("*.py"):
        if path.stem in {"memory_budget", "memory_cap"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        guarded = {id(k.value) for n in ast.walk(tree) if isinstance(n, ast.Call) for k in n.keywords if k.arg == "peak_mb"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func).startswith("memory_budget."):
                uses.append(path.stem)
                assert id(node) in guarded, f"{path}: {ast.unparse(node)} is not the peak_mb of the guard"
    assert uses
