"""Pytest configuration and fixtures for GeoFREA tests."""

import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import pytest

# With pytest-xdist each worker is one process of the machine's cores: one thread per numerical library, set before numpy or GDAL is imported.
if os.environ.get("PYTEST_XDIST_WORKER"):
    for _name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "GDAL_NUM_THREADS"):
        os.environ.setdefault(_name, "1")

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


@pytest.fixture(autouse=True, scope="session")
def _memoised_module_partition():
    """`preregistration.module_partition` parses every source file (about 13 s) and runs in every digest; reuse it while nothing it reads changed.

    The key is the content of the sources and of `main.py` plus the module lists the function reads, so an altered tree or list is computed again.
    """
    from geofrea.core import code_fingerprint as codefp
    from geofrea.core import preregistration as prereg

    real = prereg.module_partition
    results: dict[str, dict[str, list[str]]] = {}

    def cached(tree: Path = prereg.REPO_ROOT) -> dict[str, list[str]]:
        files = sorted((tree / "src" / "geofrea").rglob("*.py")) + [tree / "main.py"]
        digest = hashlib.sha256(
            repr(
                (
                    prereg.SCIENTIFIC_PHASES,
                    prereg.GENERATOR_MODULES,
                    prereg.OUTSIDE_MODULES,
                    prereg.OUTSIDE_PRESENTATION_EXTRA,
                    prereg.ENTRY_PRESENTATION_FUNCTIONS,
                    prereg.DRAWING_PHASES,
                    codefp.PHASE_CODE_ROOTS,
                    codefp.FINGERPRINT_EXEMPT_MODULES,
                )
            ).encode()
        )
        for path in files:
            if path.is_file():
                digest.update(f"{path.relative_to(tree).as_posix()}\0".encode() + path.read_bytes() + b"\0")
        key = digest.hexdigest()
        if key not in results:
            results[key] = real(tree)
        return {group: list(names) for group, names in results[key].items()}

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(prereg, "module_partition", cached)
        yield


def _sync_source_tree(source: Path, target: Path) -> None:
    """Make `target` equal to `source` by content; a file that is rewritten gets the modification time of its source back."""
    if not target.exists():
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
        return
    wanted = {p.relative_to(source) for p in source.rglob("*") if "__pycache__" not in p.parts}
    for path in sorted(target.rglob("*"), reverse=True):
        if path.relative_to(target) not in wanted:
            path.rmdir() if path.is_dir() else path.unlink()
    for rel in sorted(wanted):
        here, there = source / rel, target / rel
        if here.is_dir():
            there.mkdir(exist_ok=True)
        elif not there.is_file() or there.read_bytes() != here.read_bytes():
            shutil.copy2(here, there)


@pytest.fixture(scope="session")
def _source_tree(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("source_tree") / "geofrea"


@pytest.fixture
def source_copy(_source_tree) -> Path:
    """A copy of the `geofrea` package that a test may edit, pristine at the start of each test. It is one directory per test process: the code
    fingerprint caches by path, modification time and size, so the files a test did not touch are not parsed again."""
    import geofrea

    _sync_source_tree(Path(geofrea.__file__).resolve().parent, _source_tree)
    return _source_tree
