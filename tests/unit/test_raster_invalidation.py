"""A phase that produces rasters is reexecuted when its drawing code changes; its consumers go stale only when the raster content changes (A-02)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from pydantic import BaseModel, ConfigDict
from rasterio.transform import from_origin

from geofrea.core.config_loader import load_parameters
from geofrea.core.orchestrator import Orchestrator, PhaseSpec

PARAMETERS = Path(__file__).resolve().parents[2] / "config" / "parameters.json"

BASE = {"values": 1.0, "nodata": -9999.0, "origin": 10.0, "compress": "deflate", "title": "first"}


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: int = 0


def _write_raster(path: Path, recipe: dict) -> None:
    """A 4 x 4 raster; `compress` and `title` change the file and not the data."""
    data = np.full((4, 4), 1.0, dtype="float32")
    data[2, 3] = recipe["values"]
    profile = {"driver": "GTiff", "width": 4, "height": 4, "count": 1, "dtype": "float32", "crs": "EPSG:4326"}
    profile |= {"transform": from_origin(recipe["origin"], 40.0, 0.05, 0.05), "nodata": recipe["nodata"], "compress": recipe["compress"]}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)
        dst.update_tags(TITLE=recipe["title"])


def _specs(calls: list[str], recipe: dict, drawing_code: str) -> list[PhaseSpec]:
    def producer(context):
        calls.append("maps")
        path = context.outputs_dir / "raster.tif"
        _write_raster(path, recipe)
        context.register_artifact("raster", path, "1.0")
        return _Out()

    def consumer(name: str, needs: str, makes: str):
        def run(context):
            calls.append(name)
            path = context.outputs_dir / f"{makes}.txt"
            path.write_text(f"{name}:{needs}", encoding="utf-8")
            context.register_artifact(makes, path, "1.0")
            return _Out()

        return PhaseSpec(name=name, output_model=_Out, run=run, requires=frozenset({needs}), produces=frozenset({makes}), code_fingerprint="c" * 64)

    return [
        PhaseSpec(name="maps", output_model=_Out, run=producer, produces=frozenset({"raster"}), code_fingerprint=drawing_code * 64),
        consumer("synthesis", "raster", "table"),
        consumer("report", "table", "text"),
    ]


def _run(tmp_path: Path, calls: list[str], recipe: dict, drawing_code: str, targets: list[str], run_id: str) -> Orchestrator:
    orchestrator = Orchestrator(
        outputs_dir=tmp_path,
        country_code="PRT",
        country_params=load_parameters(PARAMETERS).countries["PRT"],
        target_phases=targets,
        rerun_phases=[],
        run_id=run_id,
        methodology_version="test-1.0.0",
        dirty=False,
    )
    orchestrator.run(_specs(calls, recipe, drawing_code))
    return orchestrator


@pytest.mark.unit
def test_a_visual_change_regenerates_the_raster_product_and_leaves_its_consumers_valid(tmp_path):
    calls: list[str] = []
    first = _run(tmp_path, calls, BASE, "a", ["report"], "run-1")
    before = first.manifest.artifacts["raster"]
    calls.clear()

    second = _run(tmp_path, calls, BASE | {"compress": "lzw", "title": "second"}, "b", ["report"], "run-2")

    after = second.manifest.artifacts["raster"]
    assert calls == ["maps"]  # the drawing phase ran again; its consumers resumed
    assert after.sha256 != before.sha256 and after.content_sha256 == before.content_sha256
    assert after.run_id == "run-1"  # the lineage the consumers recorded stays true
    assert {name: entry.status for name, entry in second.manifest.phases.items()} == {"maps": "success", "synthesis": "success", "report": "success"}


@pytest.mark.unit
@pytest.mark.parametrize("change", [{"values": 2.0}, {"nodata": -1.0}, {"origin": 11.0}], ids=["pixel", "nodata", "transform"])
def test_a_change_of_the_raster_content_stales_every_consumer_downstream(tmp_path, change):
    calls: list[str] = []
    _run(tmp_path, calls, BASE, "a", ["report"], "run-1")

    second = _run(tmp_path, calls, BASE | change, "b", ["maps"], "run-2")  # the consumers are not targets: they must be left stale

    assert second.manifest.artifacts["raster"].run_id == "run-2"
    assert second.manifest.phases["synthesis"].status == "stale_upstream"
    assert second.manifest.phases["report"].status == "stale_upstream"

    calls.clear()
    third = _run(tmp_path, calls, BASE | change, "b", ["report"], "run-3")
    assert calls == ["synthesis", "report"]
    assert third.manifest.phases["report"].status == "success"


@pytest.mark.unit
def test_the_rasters_the_synthesis_reads_are_declared_requirements_produced_by_the_map_phases():
    """An undeclared read would keep the synthesis valid after its input changed."""
    import main

    technologies = ("solar", "wind")
    built = main._build_phase_specs(main.ResolutionsConfig(suitability=0.01), 100.0, main.load_audit_config(main.AUDIT_YAML), technologies)
    specs = {spec.name: spec for spec in built}
    for technology in technologies:
        for key, producer in ((f"potential_density_{technology}", "potential_maps"), (f"lcoe_nominal_{technology}", "lcoe_maps")):
            assert key in specs["results_synthesis"].requires, key
            assert key in specs[producer].produces, key
