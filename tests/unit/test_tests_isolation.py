"""The test suite never writes into the data directory of the caller's environment (the real GeoFREA_data of a developer machine).

A pytest process runs with the `tests/conftest.py` of the repository while GEOFREA_DATA_DIR points at a sentinel directory: the code
digest store that `core/code_fingerprint.py` saves at interpreter exit, after every per-test mock has been undone, must not land there.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"

PROBE = """\
from geofrea.core import code_fingerprint


def test_probe():
    code_fingerprint.code_fingerprint("data_acquisition")
    assert code_fingerprint._store_dirty  # there is something to save at exit: the check on the sentinel is not vacuous
"""


@pytest.mark.unit
def test_a_test_run_writes_nothing_into_the_data_dir_of_the_environment(tmp_path):
    sentinel = tmp_path / "sentinel"
    sentinel.mkdir()
    run = tmp_path / "run"
    run.mkdir()
    shutil.copy2(CONFTEST, run / "conftest.py")
    (run / "test_probe.py").write_text(PROBE, encoding="utf-8")
    (run / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", "pytest.ini", "--rootdir", "."],
        cwd=run,
        env={**os.environ, "GEOFREA_DATA_DIR": str(sentinel)},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(p.relative_to(sentinel).as_posix() for p in sentinel.rglob("*")) == []
