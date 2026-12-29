"""The guide to an outputs folder lists the phases in reading order and describes files from their content."""

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "maintenance" / "build_output_guide.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_output_guide", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.unit
def test_the_guide_lists_the_phases_in_reading_order_with_the_columns_of_the_tables(tmp_path):
    country = tmp_path / "ZZZ"
    for phase in ("technical_potential", "grid_alignment", "artifacts"):
        (country / phase / "data").mkdir(parents=True)
    pd.DataFrame({"cell_id": [1, 2], "energy_gwh": [3.0, 4.0]}).to_parquet(country / "technical_potential" / "data" / "t.parquet")
    (country / "manifest.json").write_text("{}", encoding="utf-8")

    written = _load().build(tmp_path)

    assert [p.relative_to(tmp_path).as_posix() for p in written] == ["README.md", "ZZZ/README.md"]
    text = (country / "README.md").read_text(encoding="utf-8")
    assert text.index("grid_alignment/") < text.index("technical_potential/")
    assert "2 rows: cell_id, energy_gwh" in text
    assert "Folders outside the current layout" in text and "- `artifacts/`" in text
