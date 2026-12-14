"""Code fingerprint of a phase (manifest 2.6, A-02).

The configuration fingerprint (`config_fingerprint.py`) sees the config files only, so a change of code that gives other results did not
invalidate a phase (COMMAND 52 and 55). The code fingerprint is the SHA-256 of the source of the modules a phase runs: every file of its
package (or the named module) and, transitively, every `geofrea` module those files import, including the `__init__` of each package on the
way. Each file enters as its normalised syntax tree: comments, docstrings, blank lines and formatting do not change it, a changed
expression, constant, name or statement does.

A phase lists its roots in `PHASE_CODE_ROOTS` (a package, or a module for the phases that share a package with another, such as
`potential_maps` in `technical_potential`). The closure follows imports at any depth in the file (a function-level or `TYPE_CHECKING`
import counts: it may run). Not included: the modules of `INFRASTRUCTURE_MODULES` (the manifest, the fingerprints, the run log: they decide whether a phase runs and compute no result), `main.py` (it only wires the phases), the config files (the other fingerprint), third-party
packages and the interpreter.

Schema modules (`CONFIG_SCHEMA_MODULES`: the pydantic models of the config files) enter by their code only, not by their declarations: the
fields, their types and defaults, and the validators are left out of the normalised tree, because what they do to a phase reaches it as
the validated configuration, which `config_fingerprint.py` hashes with the defaults resolved. A field added to a schema, or a default changed,
therefore invalidates the phases that read that section and no other (COMMAND 61); methods, properties, helper functions and constants of those
modules still count as code.

The same closure serves the internal caches (`cached_closure_fingerprint`): a cache key holds the code that computed the cached result.
"""

from __future__ import annotations

import ast
import atexit
import hashlib
import json
import os
import sys
from functools import cache, lru_cache
from pathlib import Path

from geofrea.core.atomic_io import replace_durable

PACKAGE = "geofrea"
SRC_ROOT = Path(__file__).resolve().parents[1]  # .../src/geofrea

# the modules of `technical_potential`, split between the phase that writes the potential tables and the phase that draws them
TECHNICAL_POTENTIAL_NUMERIC_MODULES = (
    "aggregates",
    "capacity",
    "cf_models",
    "cf_table",
    "density_check",
    "iec_class",
    "input_ranges",
    "pipeline",
    "pixel_inputs",
    "power_curve",
    "rescale",
    "solar",
    "table_schemas",
    "weibull_cf",
    "weibull_report",
    "wind_profile",
)
TECHNICAL_POTENTIAL_FIGURE_MODULES = (
    "absolute_maps",
    "display_layers",
    "maps",
    "question_figures",
    "state_figures",
)

# The other packages that mix numeric and drawing code, split the same way: the phase that computes hashes the numeric modules, the phase
# that draws hashes the figure modules (and what they import)
LAND_ELIGIBILITY_NUMERIC_MODULES = (
    "admin1",
    "cells",
    "eligibility",
    "errors",
    "fractions",
    "min_area",
    "pipeline",
    "scenarios",
    "table_schemas",
    "windows",
)
LAND_ELIGIBILITY_FIGURE_MODULES = ("figures", "map_raster")
LCOE_NUMERIC_MODULES = ("connection", "inputs", "kernel", "monotonicity", "pipeline", "scenarios", "supply_curve", "table_schemas")
LCOE_FIGURE_MODULES = ("maps",)
CLIMATE_FORCING_NUMERIC_MODULES = (
    "change_factors",
    "external_inputs",
    "forcing",
    "hazards",
    "members",
    "pipeline",
    "table_schemas",
    "wind_mask",
)
CLIMATE_FORCING_FIGURE_MODULES = ("figures", "maps")
CLIMATE_FORCING_V2_NUMERIC_MODULES = ("contracts", "diagnostics", "factors", "inputs", "pipeline", "products", "series")
CLIMATE_FORCING_V2_FIGURE_MODULES = ("maps",)

# the phases that draw: their code fingerprint is the presentation one (A-02). Every other phase is computational and reaches no drawing module
PRESENTATION_PHASES = frozenset({"climate_maps", "overview", "potential_maps", "lcoe_maps"})
FIGURE_TABLE_MODULE = "viz.figure_table"  # a phase that draws hashes only its own rows of this table

# phase -> packages (all their files) or modules (one file) that start its closure, as dotted names under `geofrea`
PHASE_CODE_ROOTS: dict[str, tuple[str, ...]] = {
    "data_acquisition": ("data_acquisition",),
    "data_quality_audit": ("data_quality_audit",),
    "grid_alignment": ("grid_alignment",),
    "external_inputs": ("climate_forcing.external_inputs",),
    "siting_layers": ("siting_layers",),
    "land_eligibility": tuple(f"land_eligibility.{m}" for m in LAND_ELIGIBILITY_NUMERIC_MODULES),
    # both chains: the run picks one at run time (`main.f4_chain`), and no line that can change an F4 result may be outside the fingerprint
    "climate_forcing": tuple(f"climate_forcing.{m}" for m in CLIMATE_FORCING_NUMERIC_MODULES)
    + tuple(f"climate_forcing_v2.{m}" for m in CLIMATE_FORCING_V2_NUMERIC_MODULES),
    "hazard_context": ("climate_forcing.hazards", "climate_forcing.pipeline", "climate_forcing_v2.pipeline"),
    "hydrology_forcing": ("hydrology_forcing",),
    "fleet_risk": ("fleet_risk",),
    "supply_gap": ("supply_gap",),
    "adaptive_expansion": ("adaptive_expansion",),
    "climate_evaluation": ("climate_evaluation",),
    "climate_maps": ("climate_forcing.maps", "climate_forcing_v2.maps"),
    # the numeric modules only: the tables of the potential. The figure modules (`maps`, `absolute_maps`, `display_layers`, `state_figures`,
    # `question_figures`) belong to `potential_maps`, so an edit of a figure does not invalidate F5 (COMMAND 73, R71-06)
    "technical_potential": tuple(f"technical_potential.{m}" for m in TECHNICAL_POTENTIAL_NUMERIC_MODULES),
    "lcoe_modeling": tuple(f"lcoe_modeling.{m}" for m in LCOE_NUMERIC_MODULES),
    "external_validation": ("external_validation",),
    "lcoe_maps": ("lcoe_modeling.maps",),
    "potential_maps": tuple(f"technical_potential.{m}" for m in TECHNICAL_POTENTIAL_FIGURE_MODULES),
    "results_synthesis": ("results_synthesis",),
    "overview": ("overview",),
}

# Infrastructure of the manifest and of the run: it decides whether a phase runs, it never computes a result, so a phase that imports it
# (for `PhaseContext`, say) is not invalidated by an edit of it.
# Modules of the config-file models: their field declarations and validators do not count as code (see the module docstring).
CONFIG_SCHEMA_MODULES = frozenset(
    {
        "core.config_schemas",
        "core.schemas",
        "config_models.audit",
        "config_models.land_availability",
    }
)

INFRASTRUCTURE_MODULES = frozenset(
    {
        "core.orchestrator",
        "core.code_fingerprint",
        "core.config_fingerprint",
        "core.cache_code",
        "core.cache_key",
        "core.deferred_check",
        "core.reference_store",
        "core.content_hash",
        "core.run_logging",
        "core.peak_memory",
        "core.phase_registry",
        "core.memory_guard",
        "core.layer_process",
        "core.power",
        "core.preregistration",
        "core.input_integrity",
    }
)

# Modules that decide HOW bytes reach the disk (atomic replace, flush, COG conversion, checkpoints, integrity checks), never what they contain
# (COMMAND 98). Both fingerprints skip them: the closure fingerprint of a phase or a cache and the function fingerprint of an aligned layer. So
# a change to a write mechanic does not change a result's key and does not rebuild a cache. The list is explicit on purpose: a module is added
# only when the content hash (core/content_hash.py) of everything it writes is proved equal before and after the change (CONVENTIONS, "Write
# mechanics outside the fingerprints"). It is separate from `INFRASTRUCTURE_MODULES` because that list is not applied by the function
# fingerprint: filtering it there would change the fingerprint that the earlier tree's caches were keyed with (`scripts/maintenance/adopt_aligned_cache_keys.py`).
FINGERPRINT_EXEMPT_MODULES = frozenset(
    {
        "core.atomic_io",
        "core.cog_write",
        "core.resumable_download",
        "core.checkpoint",
        "core.cache_integrity",
    }
)


def _module_file(src_root: Path, dotted: str) -> Path | None:
    """The file of module `dotted` (a name under `geofrea`, `""` for the package itself), or None when it is not ours."""
    base = src_root.joinpath(*dotted.split(".")) if dotted else src_root
    if base.with_suffix(".py").is_file() and dotted:
        return base.with_suffix(".py")
    init = base / "__init__.py"
    return init if init.is_file() else None


def _is_package(src_root: Path, dotted: str) -> bool:
    base = src_root.joinpath(*dotted.split(".")) if dotted else src_root
    return (base / "__init__.py").is_file()


def _package_files(src_root: Path, dotted: str) -> list[str]:
    """Dotted names of every module of the package `dotted` (itself included)."""
    base = src_root.joinpath(*dotted.split("."))
    names = []
    for path in sorted(base.rglob("*.py")):
        rel = path.relative_to(src_root).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names.append(".".join(parts))
    return names


def _imported_modules(src_root: Path, dotted: str, tree: ast.AST) -> set[str]:
    """The `geofrea` modules a module imports (dotted names under `geofrea`), at any depth of the file."""
    found: set[str] = set()
    here = dotted.split(".") if dotted else []
    package = here if _is_package(src_root, dotted) else here[:-1]

    def add(name: str) -> None:
        if name and _module_file(src_root, name) is not None:
            found.add(name)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == PACKAGE:
                    add(".".join(parts[1:]))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
                base_parts = [*base, *(node.module.split(".") if node.module else [])]
            else:
                parts = (node.module or "").split(".")
                if parts[0] != PACKAGE:
                    continue
                base_parts = parts[1:]
            base_name = ".".join(base_parts)
            add(base_name)
            for alias in node.names:  # `from geofrea.x import y` where y is a module
                add(".".join([*base_parts, alias.name]))
    return found


def _strip_docstrings(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                node.body = body[1:] or [ast.Pass()]


def _base_name(base: ast.expr) -> str:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return ""


def _decorator_name(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    return _base_name(node)


def _strip_declarations(tree: ast.AST) -> None:
    """Remove the field declarations and the validators of the pydantic models of a module (the classes that derive from `BaseModel`)."""
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    models = {c.name for c in classes if any(_base_name(b) == "BaseModel" for b in c.bases)}
    grew = True
    while grew:  # a model derived from a model of the module is one too
        grew = False
        for c in classes:
            if c.name not in models and any(_base_name(b) in models for b in c.bases):
                models.add(c.name)
                grew = True
    for c in classes:
        if c.name not in models:
            continue
        c.body = [
            stmt
            for stmt in c.body
            if not isinstance(stmt, ast.AnnAssign)
            and not (
                isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef)
                and any(_decorator_name(d).endswith("validator") for d in stmt.decorator_list)
            )
        ] or [ast.Pass()]


def normalised_source(source: str, *, schema: bool = False) -> str:
    """The syntax tree of `source` without docstrings, as text: comments, blank lines and formatting are not in it.

    With `schema`, the field declarations and validators of its pydantic models are not in it either (`CONFIG_SCHEMA_MODULES`).
    A source that does not parse is returned as it is (its bytes then count).
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    _strip_docstrings(tree)
    if schema:
        _strip_declarations(tree)
    return ast.dump(tree, annotate_fields=True, include_attributes=False)


# ─── the digests kept between runs (COMMAND 77, item 7) ─────────────────────────────────────────────────────────────────────────────
#
# Normalising a file (parse, strip, dump the tree) costs about 3.5 s for the import closure of a phase, and every process did it again. The digest
# of a file (not its imports: a module added later could change what an unchanged file resolves to) is kept in `<data dir>/interim/_code_digest_cache.json`, keyed by path, modification time and size (the
# same key the per-process `lru_cache` below uses), under a store identity made of the Python version and the bytes of THIS file: the digest is
# a function of the source and of the normalisation, so a change of the normalisation (this file) or of the interpreter drops the whole store.
# A file whose mtime or size differ is read and normalised again, as without the store. No data directory, or an unreadable store, means no store.

_STORE_FILE = "_code_digest_cache.json"
_store: dict | None = None
_store_dirty = False


def _store_identity() -> str:
    return hashlib.sha256(
        f"{sys.version_info[:3]}|".encode() + Path(__file__).read_bytes()
    ).hexdigest()


def _store_path() -> Path | None:
    root = os.environ.get("GEOFREA_DATA_DIR")
    return Path(root) / "interim" / _STORE_FILE if root else None


def _load_store() -> dict:
    global _store
    if _store is None:
        _store = {"identity": _store_identity(), "digest": {}}
        path = _store_path()
        try:
            stored = json.loads(path.read_text(encoding="utf-8")) if path is not None and path.exists() else None
        except (OSError, ValueError):
            stored = None
        if isinstance(stored, dict) and stored.get("identity") == _store["identity"]:
            _store["digest"] = dict(stored.get("digest", {}))
    return _store


def _still_current(key: str) -> bool:
    """A stored key `path|mtime_ns|size|...` whose file still has that modification time and size."""
    path, mtime_ns, size = key.split("|")[:3]
    try:
        stat = Path(path).stat()
    except OSError:
        return False
    return stat.st_mtime_ns == int(mtime_ns) and stat.st_size == int(size)


def _save_store() -> None:
    path = _store_path()
    if not _store_dirty or _store is None or path is None:
        return
    keep = {
        "identity": _store["identity"],
        "digest": {k: v for k, v in _store["digest"].items() if _still_current(k)},
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(keep), encoding="utf-8")
        replace_durable(tmp, path)
    except OSError:
        pass  # the store is an optimisation only


atexit.register(_save_store)


@lru_cache(maxsize=4096)
def _file_digest_cached(path: str, mtime_ns: int, size: int, schema: bool) -> str:
    global _store_dirty
    key = f"{path}|{mtime_ns}|{size}|{int(schema)}"
    store = _load_store()["digest"]
    if key in store:
        return store[key]
    digest = hashlib.sha256(
        normalised_source(Path(path).read_text(encoding="utf-8"), schema=schema).encode("utf-8")
    ).hexdigest()
    store[key] = digest
    _store_dirty = True
    return digest


def _file_digest(path: Path, name: str) -> str:
    stat = path.stat()
    return _file_digest_cached(
        str(path), stat.st_mtime_ns, stat.st_size, name in CONFIG_SCHEMA_MODULES
    )


@lru_cache(maxsize=4096)
def _parsed_imports(root: str, name: str, path: str, mtime_ns: int, size: int) -> frozenset[str]:
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return frozenset(_imported_modules(Path(root), name, tree))


def phase_modules(phase: str, src_root: Path | None = None) -> list[str]:
    """Dotted names of the modules whose source counts for `phase`: its roots and everything they import, transitively.

    Raises:
        KeyError: `phase` has no entry in PHASE_CODE_ROOTS (a registered phase must declare its code).
    """
    return closure_modules(PHASE_CODE_ROOTS[phase], src_root)


def closure_modules(roots: tuple[str, ...], src_root: Path | None = None) -> list[str]:
    """Dotted names of the modules named by `roots` (packages with all their files, or modules) and, transitively, of what they import."""
    root = Path(src_root) if src_root is not None else SRC_ROOT
    queue: list[str] = []
    for item in roots:
        if _is_package(root, item):
            queue.extend(_package_files(root, item))
        else:
            queue.append(item)
    seen: set[str] = set()
    while queue:
        name = queue.pop()
        if name in seen or name in INFRASTRUCTURE_MODULES or name in FINGERPRINT_EXEMPT_MODULES:
            continue
        path = _module_file(root, name)
        if path is None:
            continue
        seen.add(name)
        parts = name.split(".") if name else []
        for i in range(len(parts)):  # the __init__ of every package on the way runs too
            queue.append(".".join(parts[:i]))
        stat = path.stat()
        queue.extend(_parsed_imports(str(root), name, str(path), stat.st_mtime_ns, stat.st_size))
    return sorted(seen)


def closure_fingerprint(roots: tuple[str, ...], src_root: Path | None = None) -> str:
    """SHA-256 of the normalised source of the modules of `closure_modules(roots)`, each with its dotted name."""
    root = Path(src_root) if src_root is not None else SRC_ROOT
    digest = hashlib.sha256()
    for name in closure_modules(roots, root):
        path = _module_file(root, name)
        assert path is not None
        digest.update(f"{name}:{_file_digest(path, name)}\n".encode())
    return digest.hexdigest()


def code_fingerprint(phase: str, src_root: Path | None = None) -> str:
    """SHA-256 of the normalised source of the modules of `phase` (`phase_modules`), each with its dotted name; of the figure table, a phase
    that draws hashes only its own rows."""
    return phase_closure_fingerprint(phase, PHASE_CODE_ROOTS[phase], src_root)


def _figure_table_digest(path: Path, phase: str) -> str:
    """The digest of the figure table without the `FigureType` rows of the other phases: a row that names its phase by a string literal
    belongs to that phase only (`figure_target` filters by it). Everything else of the module, and a row whose phase is not a literal, stays."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    _strip_docstrings(tree)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "FIGURE_TYPES" for t in node.targets)
            and isinstance(node.value, ast.Tuple)
        ):
            node.value.elts = [
                row
                for row in node.value.elts
                if not (
                    isinstance(row, ast.Call)
                    and len(row.args) > 1
                    and isinstance(row.args[1], ast.Constant)
                    and row.args[1].value != phase
                )
            ]
    return hashlib.sha256(ast.dump(tree, annotate_fields=True, include_attributes=False).encode("utf-8")).hexdigest()


def phase_module_digest(phase: str, path: Path, name: str) -> str:
    """The digest of module `name` as the fingerprint of `phase` takes it."""
    if name == FIGURE_TABLE_MODULE and phase in PRESENTATION_PHASES:
        return _figure_table_digest(path, phase)
    return _file_digest(path, name)


def phase_closure_fingerprint(phase: str, roots: tuple[str, ...], src_root: Path | None = None) -> str:
    """`closure_fingerprint(roots)` with each module taken as `phase` takes it (`phase_module_digest`)."""
    root = Path(src_root) if src_root is not None else SRC_ROOT
    digest = hashlib.sha256()
    for name in closure_modules(roots, root):
        path = _module_file(root, name)
        assert path is not None
        digest.update(f"{name}:{phase_module_digest(phase, path, name)}\n".encode())
    return digest.hexdigest()


@cache
def cached_closure_fingerprint(roots: tuple[str, ...]) -> str:
    """`closure_fingerprint(roots)` of the installed source, computed once per process: the code part of an internal cache key."""
    return closure_fingerprint(roots)


@cache
def cached_code_fingerprint(phase: str) -> str:
    """`code_fingerprint(phase)` of the installed source, computed once per process."""
    return code_fingerprint(phase)


# ─── the text that is hashed does not depend on the Python version (OQ-077, COMMAND 120) ────────────────────────────────────────────────────
#
# `ast.dump` is not stable across versions: Python 3.12 writes `type_params=[]` in every function and class definition and 3.13 leaves out the
# empty and the `None` fields, so the same file had another digest outside 3.11 and every fingerprint (and the cache keys that hold them) was
# valid on one Python only. `canonical_dump` writes the text of `ast.dump(annotate_fields=True, include_attributes=False)` of Python 3.11 on any
# version, and `stable_ast` is the `ast` module with that `dump`; the last statement of this file and of `function_fingerprint.py` puts it in
# the place of `ast` in their namespaces.
#
# It is done by a statement that defines no name, and not by editing `normalised_source` or `_normalised`, for the reason written in
# `cache_code.py` beside `aligned_layer.fabdem_slope`: the fingerprint of a layer follows the definitions its code reaches, `cache_code` reaches
# these two modules, and an edit of any definition in them would change the key of `roads`, `lakes` and `rivers` in every country although no
# result changed. So no definition that those fingerprints read is touched here: the definitions below are reached by nothing but this
# statement. On Python 3.11 the text is the one `ast.dump` always wrote, every fingerprint keeps its value and no cache is invalidated.
#
# `FINGERPRINT_ALGO_VERSION` is the version of this algorithm. Version 1 is the 3.11 text, and adds nothing to what is hashed, so that the
# fingerprints recorded before the version existed stay valid. A later version is written at the head of every normalised text (`algo:<n>`):
# every digest, every fingerprint and every key that holds one changes, which is the point of changing the algorithm. Change it when the
# algorithm changes, never for a change of code, and record it in METHODOLOGY (OQ-077).
FINGERPRINT_ALGO_VERSION = 1

_FIELDS_NOT_IN_PYTHON_311 = frozenset({"type_params"})
_REAL_AST = ast


def canonical_dump(node, annotate_fields=True, include_attributes=False):
    """The text of `ast.dump(node, annotate_fields=True, include_attributes=False)` as Python 3.11 writes it, on any Python version.

    A node is `Name(field=value, ...)` in the order of its `_fields`, a field whose value is `None` and whose class default is `None` is left
    out, a list is `[a, b]`, any other value is its `repr`; the fields of `_FIELDS_NOT_IN_PYTHON_311` are left out. Only that call of `ast.dump`
    is written (the arguments are there so that it can stand in for it), anything else is refused.
    """
    if not annotate_fields or include_attributes:
        raise ValueError("canonical_dump writes the form annotate_fields=True, include_attributes=False only")

    def fmt(value):
        if isinstance(value, _REAL_AST.AST):
            cls = type(value)
            parts = []
            for name in value._fields:
                if name in _FIELDS_NOT_IN_PYTHON_311:
                    continue
                try:
                    field = getattr(value, name)
                except AttributeError:
                    continue
                if field is None and getattr(cls, name, ...) is None:
                    continue
                parts.append(f"{name}={fmt(field)}")
            return f"{cls.__name__}({', '.join(parts)})"
        if isinstance(value, list):
            return "[" + ", ".join(fmt(item) for item in value) + "]"
        return repr(value)

    text = fmt(node)
    return text if FINGERPRINT_ALGO_VERSION == 1 else f"algo:{FINGERPRINT_ALGO_VERSION}\n{text}"


class _StableAst:
    """The `ast` module with `dump` replaced by `canonical_dump`; every other name is the one of `ast`."""

    dump = staticmethod(canonical_dump)

    def __getattr__(self, name):
        return getattr(_REAL_AST, name)


def stable_ast():
    return _StableAst()


globals()["ast"] = stable_ast()  # defines no name: see above
