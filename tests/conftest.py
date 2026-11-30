"""Pytest configuration and fixtures for GeoFREA tests."""

import os
import tempfile
from pathlib import Path
from unittest import mock

import pytest

# Assigned, not defaulted, and at import time: a value of the caller's environment (the real data directory) must never be seen by a test
# process, not even by the atexit save of core/code_fingerprint.py, which runs after every per-test mock has been undone. A test that reads
# the real data directory takes it from `.env` itself (requires_data, regression).
os.environ["GEOFREA_DATA_DIR"] = str(Path(tempfile.gettempdir()) / "geofrea_test_data" / "data")


@pytest.fixture(scope="session", autouse=True)
def setup_test_environment():
    """Set up environment variables for testing (session scope).

    Ensures test data directories exist and are properly configured.
    """
    test_tmp_base = Path(tempfile.gettempdir()) / "geofrea_test_data"
    test_tmp_base.mkdir(exist_ok=True)

    # Create required directories if they don't exist
    for subdir in ["data", "geoworld", "craei"]:
        (test_tmp_base / subdir).mkdir(exist_ok=True)

    # Set defaults if not already set
    os.environ.setdefault("GEOWORLD_BASELINE_DIR", str(test_tmp_base / "geoworld"))
    os.environ.setdefault("CRAEI_BASELINE_DIR", str(test_tmp_base / "craei"))
    # The layers of F2a run in a child process in a real run (COMMAND 88); the unit tests patch module attributes, which only the calling process sees
    os.environ.setdefault("GEOFREA_LAYERS_IN_PROCESS", "1")
    # the memory caps of core/memory_cap.py bind the runs of main.py; a test process holds whatever the tests before it left, so they are off here (COMMAND 131)
    os.environ.setdefault("GEOFREA_MEMORY_CAPS", "0")

    yield


@pytest.fixture(autouse=True)
def mock_geofrea_data_dir(tmp_path):
    """Mock GEOFREA_DATA_DIR to tmp_path for each test.

    This ensures test artifacts are created under a known root for the
    StoredPath resolution to work correctly.
    """
    with mock.patch.dict(os.environ, {"GEOFREA_DATA_DIR": str(tmp_path)}):
        yield tmp_path


@pytest.fixture(autouse=True, scope="session")
def synthetic_country_names():
    """The invented countries of the map tests (ISO codes that are not countries) get a name, as a title needs one."""
    from geofrea.viz import mapstyle

    added = {"XXX": "Examplia", "ZZZ": "Examplia"}
    for names in mapstyle.COUNTRY_NAMES.values():
        names.update(added)
    yield
    for names in mapstyle.COUNTRY_NAMES.values():
        for code in added:
            names.pop(code, None)
