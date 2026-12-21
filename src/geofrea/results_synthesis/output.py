"""What every thesis script shares: the build context, the writers and the provenance file (M-F8-01, M-F8-02).

A table is written as CSV and LaTeX (booktabs), a figure as PNG and PDF, and each output gets `<stem>.provenance.json` with the manifest
keys and SHA-256 of the artifacts it read, the hashes of the configuration files, the METHODOLOGY version, the scale and the caption. The
provenance holds no time and no machine path, so the same inputs give the same files (A-02). A build with test values stamps
"TEST VALUES" on the caption and in the provenance (D9).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from geofrea.core.config_schemas import ExperimentsFile, TechnologiesFile
from geofrea.core.schemas import CountryParams
from geofrea.results_synthesis import names
from geofrea.results_synthesis.inputs import ArtifactReader, sha256_of
from geofrea.results_synthesis.style import save_figure

TEST_VALUES_STAMP = "TEST VALUES (synthetic fixture, not a result). "
_LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


class NotBuilt(Exception):
    """An output cannot be built for this country, with the reason (D7: reported, never hidden)."""


@dataclass
class BuildContext:
    """Everything a script needs.

    Attributes:
        iso: Country code.
        technologies: The technologies of the run.
        reader: Artifacts of the active scale.
        other_scale: Reader of the other scale (the 0.1 degree check of V-07), or None when no such manifest exists.
        out_dir: `outputs/thesis`.
        config_files: Name -> path of the configuration files read (hashed into the provenance).
        methodology_version: Version of `docs/METHODOLOGY.md`.
        registry: `technologies.yaml`.
        experiments: `experiments.yaml`.
        country_params: The country's block of `parameters.json`, or None when it has none.
        test_values: The country is a synthetic fixture: its values are test values (D9).
        written: Files written so far, by T-ID.
        not_built: `(T-ID, item, reason)` of what could not be built.
        phase_graph: Phase -> the phases it depends on, from the orchestrator (T-M1); None when the build was not started by it.
        publication: The official round the build was published from (`official_gate.OfficialRound.provenance`), or `{"official": False}`.
        scale_countries: The countries of the official round, over which a scale shared between countries (T-R3) is set; empty outside an official build.
    """

    iso: str
    technologies: tuple[str, ...]
    reader: ArtifactReader
    other_scale: ArtifactReader | None
    out_dir: Path
    config_files: dict[str, Path]
    methodology_version: str
    registry: TechnologiesFile
    experiments: ExperimentsFile
    country_params: CountryParams | None
    test_values: bool
    written: dict[str, list[Path]] = field(default_factory=dict)
    not_built: list[tuple[str, str, str]] = field(default_factory=list)
    phase_graph: Mapping[str, tuple[str, ...]] | None = None
    publication: dict = field(default_factory=lambda: {"official": False})
    scale_countries: tuple[str, ...] = ()

    def begin(self) -> None:
        """Start a group of outputs: from here on, the provenance lists only the artifacts read after this call."""
        self.reader.used.clear()
        if self.other_scale is not None:
            self.other_scale.used.clear()

    def skip(self, t_id: str, item: str, reason: str) -> None:
        """Record that `item` of `t_id` was not built and why."""
        self.not_built.append((t_id, item, reason))

    def caption(self, text: str) -> str:
        return (TEST_VALUES_STAMP if self.test_values else "") + text


def latex_escape(text: str) -> str:
    return "".join(_LATEX_SPECIAL.get(c, c) for c in str(text))


class _Tex(str):
    """A cell already formatted for LaTeX (not escaped again)."""


_RATIO_WORDS = ("share", "ratio", "fraction", "agreement", "rho", "enrichment")


def _group(digits: str) -> str:
    return r"\,".join([digits[max(i - 3, 0) : i] for i in range(len(digits), 0, -3)][::-1])


def _number_text(value: float, hint: str) -> str:
    """A number for the page: no scientific notation unless tiny, thousands set apart, and the full precision stays in the CSV and the provenance.

    The decimals follow the unit or the column (percent 2, ratios and shares 4), otherwise the magnitude (at least four significant digits).
    """
    h = hint.lower()
    sign = "-" if value < 0 else ""
    ax = abs(float(value))
    if "%" in h or "pct" in h:
        body = f"{ax:.2f}"
    elif any(w in h for w in _RATIO_WORDS):
        body = f"{ax:.4f}"
    elif ax == 0:
        body = "0"
    elif ax.is_integer() and ax < 1e15:
        body = f"{int(ax)}"
        if ax < 1e4:
            return sign + body
    elif ax >= 1e5:
        body = f"{ax:.0f}"
    elif ax >= 1e3:
        body = f"{ax:.1f}"
    elif ax >= 10:
        body = f"{ax:.2f}"
    elif ax >= 1:
        body = f"{ax:.3f}"
    elif ax >= 1e-2:
        body = f"{ax:.5f}"
    elif ax >= 1e-4:
        body = f"{ax:.7f}"
    else:
        return sign + f"{ax:.3e}"
    if "." in body and not ("%" in h or "pct" in h or any(w in h for w in _RATIO_WORDS)):
        body = body.rstrip("0").rstrip(".")
    whole, _, frac = body.partition(".")
    return sign + (_group(whole) if len(whole) >= 4 else whole) + ("." + frac if frac else "")


def _display(frame: pd.DataFrame) -> pd.DataFrame:
    """The frame with its numbers as page text; a missing value stays missing (`--`), never zero."""
    out = frame.astype(object).copy()
    units = frame["unit"].astype(object) if "unit" in frame.columns else None
    for c in frame.columns:
        if not (pd.api.types.is_numeric_dtype(frame[c]) and frame[c].dtype != bool):
            continue
        out[c] = pd.Series(
            [
            _Tex("--")
            if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA
            else _Tex(_number_text(v, f"{'' if units is None else units.iloc[k]} {c}"))
            for k, v in enumerate(frame[c].astype(object))
        ],
            index=out.index,
            dtype=object,
        )
    return out


def _latex_cell(value: object) -> str:
    if isinstance(value, _Tex):
        return str(value)
    if value is None or value is pd.NA or (isinstance(value, float) and math.isnan(value)):
        return "--"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return _number_text(value, "")
    return latex_escape(value)


def _is_numeric(series: pd.Series) -> bool:
    if series.dtype == object:
        kept = series.dropna()
        return len(kept) > 0 and all(isinstance(v, _Tex) for v in kept)
    return pd.api.types.is_numeric_dtype(series) and series.dtype != bool


# a table whose cells would run past the text width is set in a `longtable` with wrapped text columns (needs `array`, `booktabs`, `longtable`)
_FONTS = (("footnotesize", 5.5), ("scriptsize", 4.3), ("tiny", 3.3))
_NARROW_CHARS = 95
_WRAP_CAP = 60
_NUMERIC_WIDTH_CM = 1.9


def _widths(frame: pd.DataFrame) -> list[int]:
    return [
        max([len(str(c))] + [len(_latex_cell(v)) for v in frame[c].astype(object)]) if len(frame) else len(str(c))
        for c in frame.columns
    ]


def _note_lines(notes: tuple[str, ...]) -> list[str]:
    return [r"\par\smallskip{\footnotesize\textit{Note.} " + " ".join(latex_escape(n) for n in notes) + "}"] if notes else []


# standard notes by product (T-ID, what): only the products whose values depend on the limitation carry it
NOTE_TEXT = {
    "gross": "Technical potential is gross: land scenarios and the resource model only, with no network, demand, permitting or deployment limit.",
    "fleet": (
        "Fleet figures use the operating fleet of the GEM snapshot of September 2026; hydro is not evaluated in the solar and wind results (L-289). "
        "M2 and M3 assess only units with exact coordinates; the assessed share by country and technology is in L-314 "
        "(in some cases a minority of the capacity), so a result for the assessed units is not a result for the whole fleet."
    ),
    "road": (
        "Cost parameters appear in the unit of their source (F6 converts them to 2024 USD). The access road is not billed in the central scenario (L-054); "
        "where the high-road sensitivity is not a national value it is a converted value of a Brazilian source (L-218). S15 and S16 are not aggregated nationally (L-316)."
    ),
}
NOTES = {
    ("T-R2", "potential"): ("gross",),
    ("T-R2", "land_interval"): ("gross",),
    ("T-M3", "uncertain_parameters"): ("road",),
    ("T-R9", "enrichment"): ("fleet",),
    ("T-R9", "exclusion_shares"): ("fleet",),
    ("T-R9", "units"): ("fleet",),
}


def _frame_tokens(frame: pd.DataFrame) -> list[int]:
    return [
        max(
            [len(t) for t in re.split(r"[ _/]", str(c)) if t]
            + [len(t) for v in frame[c].astype(object) for t in re.split(r"[ _/]", _latex_cell(v).replace("\\_", "_")) if t]
            or [1]
        )
        for c in frame.columns
    ]


def latex_table(frame: pd.DataFrame, caption: str, label: str, notes: tuple[str, ...] = ()) -> str:
    """A table that is too wide for the page at \\footnotesize is split by columns into parts, each repeating the first column."""
    frame = _display(frame)
    n = len(frame.columns)
    tokens = _frame_tokens(frame)
    room = 470 - 2 * n * 2
    if n <= 3 or sum(tokens) * _FONTS[0][1] <= room:
        return _latex_table_part(frame, caption, label, notes)
    parts: list[list[int]] = []
    current: list[int] = []
    for i in range(1, n):
        trial = [0, *current, i]
        if current and sum(tokens[j] for j in trial) * _FONTS[0][1] > 470 - 2 * len(trial) * 2:
            parts.append(current)
            current = []
        current.append(i)
    parts.append(current)
    out = []
    for k, cols in enumerate(parts, 1):
        out.append(
            _latex_table_part(
                frame.iloc[:, [0, *cols]], f"{caption} (part {k} of {len(parts)})", f"{label}-p{k}", notes if k == len(parts) else ()
            )
        )
    return "\n".join(out)


def _latex_table_part(frame: pd.DataFrame, caption: str, label: str, notes: tuple[str, ...] = ()) -> str:
    """A booktabs table: columns left-aligned for text and right-aligned for numbers, missing values as `--`.

    A table that fits the text width is a `table` with a `tabular`. A wider one is a `longtable` whose text columns wrap (`p` columns sharing the
    width left by the numeric ones, in proportion to the length of their content, capped), so no cell runs past the page.
    """
    widths = _widths(frame)
    head = " & ".join(latex_escape(c) for c in frame.columns) + r" \\"
    rows = [
        " & ".join(_latex_cell(v) for v in row) + r" \\"
        for row in frame.astype(object).itertuples(index=False, name=None)
    ]
    if sum(min(w, _WRAP_CAP * 4) + 2 for w in widths) <= _NARROW_CHARS:
        align = "".join("r" if _is_numeric(frame[c]) else "l" for c in frame.columns)
        lines = [
            r"\begin{table}[htbp]",
            r"\centering",
            r"\small",
            rf"\caption{{{latex_escape(caption)}}}",
            rf"\label{{{label}}}",
            rf"\begin{{tabular}}{{{align or 'l'}}}",
            r"\toprule",
            head,
            r"\midrule",
            *rows,
            r"\bottomrule",
            r"\end{tabular}",
            *_note_lines(notes),
            r"\end{table}",
            "",
        ]
        return "\n".join(lines)
    n = len(frame.columns)
    numeric = [_is_numeric(frame[c]) for c in frame.columns]
    # every column wraps: a text column in proportion to its content (capped), a number to its content or a third of its header
    weights = [
        (max(len(_latex_cell(v)) for v in frame[c].astype(object)) if len(frame) else 1, len(str(c)))
        for c in frame.columns
    ]
    weights = [
        max(content, -(-header // 2)) + 7 if num else min(max(content, header), _WRAP_CAP) + 4
        for num, (content, header) in zip(numeric, weights, strict=True)
    ]
    # a column is never narrower than its longest unbreakable word (a space or an underscore breaks a line): about 4.8 pt a character at \footnotesize
    # on the narrowest text width met (470 pt), with a margin, so a header or a number never runs into its neighbour
    tokens = [
        max(
            [len(t) for t in re.split(r"[ _/]", str(c)) if t]
            + [len(t) for v in frame[c].astype(object) for t in re.split(r"[ _/]", _latex_cell(v).replace("\\_", "_")) if t]
            or [1]
        )
        for c in frame.columns
    ]
    # a wide table uses a narrow column gap and the largest font whose longest words still fit the 470 pt text width
    gap = 2
    room = 470 - 2 * n * gap
    font, per_char = next(
        ((f, c) for f, c in _FONTS if sum(tokens) * c <= room), _FONTS[-1]
    )
    share = per_char / room
    for _ in range(12):
        total = sum(weights)
        weights = [max(w, int(share * tok * total) + 1) for w, tok in zip(weights, tokens, strict=True)]
    total = sum(weights)
    free = rf"(\textwidth-{2 * n}\tabcolsep)"
    align = "".join(
        rf">{{\{'raggedleft' if num else 'raggedright'}\arraybackslash}}p{{\dimexpr{free}*{w}/{total}\relax}}"
        for num, w in zip(numeric, weights, strict=True)
    )
    head, rows = (x.replace(r"\_", r"\_\allowbreak{}").replace("/", r"/\allowbreak{}") for x in (head, "\n".join(rows)))
    rows = rows.split("\n") if rows else []
    lines = [
        rf"{{\{font}\setlength{{\tabcolsep}}{{{gap}pt}}",
        rf"\begin{{longtable}}{{{align}}}",
        rf"\caption{{{latex_escape(caption)}}}\label{{{label}}} \\",
        r"\toprule",
        head,
        r"\midrule",
        r"\endfirsthead",
        r"\toprule",
        head,
        r"\midrule",
        r"\endhead",
        r"\bottomrule",
        r"\endfoot",
        *rows,
        r"\end{longtable}",
        *_note_lines(notes),
        "}",
        "",
    ]
    return "\n".join(lines)


def _provenance(
    ctx: BuildContext, t_id: str, files: list[Path], caption: str, extra: dict | None
) -> dict:
    payload = {
        "output": t_id,
        "files": sorted(p.name for p in files),
        "caption": caption,
        "country": ctx.iso,
        "scale": ctx.reader.scale_id,
        "methodology_version": ctx.methodology_version,
        "test_values": ctx.test_values,
        "publication": ctx.publication,
        "artifacts_read": dict(sorted(ctx.reader.used.items())),
        "config_files_read": {n: sha256_of(p) for n, p in sorted(ctx.config_files.items())},
    }
    if ctx.other_scale is not None and ctx.other_scale.used:
        payload["artifacts_read_other_scale"] = {
            "scale": ctx.other_scale.scale_id,
            **dict(sorted(ctx.other_scale.used.items())),
        }
    if extra:
        payload.update(extra)
    return payload


def _write_provenance(ctx: BuildContext, stem: str, payload: dict) -> Path:
    path = ctx.out_dir / f"{stem}.provenance.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_table(
    ctx: BuildContext,
    t_id: str,
    what: str,
    frame: pd.DataFrame,
    caption: str,
    *,
    technology: str | None = None,
    per_country: bool = True,
    latex: bool = True,
    extra: dict | None = None,
) -> list[Path]:
    """Write `frame` as `<stem>.csv` and `<stem>.tex` with a provenance file; an empty frame is written with its header (D7)."""
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    stem = names.stem(t_id, what, ctx.iso if per_country else None, technology)
    text = ctx.caption(caption)
    notes = tuple(NOTE_TEXT[k] for k in NOTES.get((t_id, what), ()))
    extra = {**(extra or {}), "notes": list(notes)} if notes else extra
    csv = ctx.out_dir / f"{stem}.csv"
    frame.to_csv(csv, index=False, lineterminator="\n", float_format="%.10g")
    files = [csv]
    if latex:
        tex = ctx.out_dir / f"{stem}.tex"
        tex.write_text(latex_table(frame, text, f"tab:{stem}", notes), encoding="utf-8", newline="\n")
        files.append(tex)
    files.append(_write_provenance(ctx, stem, _provenance(ctx, t_id, files, text, extra)))
    ctx.written.setdefault(t_id, []).extend(files)
    return files


def write_figure(
    ctx: BuildContext,
    t_id: str,
    what: str,
    draw: Callable[[], object],
    caption: str,
    *,
    technology: str | None = None,
    per_country: bool = True,
    extra: dict | None = None,
) -> list[Path]:
    """Save the figure that `draw()` returns as `<stem>.png` and `<stem>.pdf` with a provenance file."""
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    stem = names.stem(t_id, what, ctx.iso if per_country else None, technology)
    text = ctx.caption(caption)
    files = save_figure(draw(), ctx.out_dir / stem)
    files.append(_write_provenance(ctx, stem, _provenance(ctx, t_id, files, text, extra)))
    ctx.written.setdefault(t_id, []).extend(files)
    return files


_VERSION = re.compile(r"^\| Version \| (\d+\.\d+\.\d+) \|", re.MULTILINE)


def methodology_version(methodology_md: Path) -> str:
    """The version in the header table of METHODOLOGY."""
    match = _VERSION.search(Path(methodology_md).read_text(encoding="utf-8"))
    if match is None:
        raise ValueError(f"{methodology_md} has no version row")
    return match.group(1)


def write_text_output(
    ctx: BuildContext,
    t_id: str,
    what: str,
    texts: Mapping[str, str],
    caption: str,
    *,
    technology: str | None = None,
    per_country: bool = True,
    extra: dict | None = None,
) -> list[Path]:
    """Write text files `<stem>.<ext>` (a JSON artifact, Markdown, LaTeX) with a provenance file; the same inputs give the same bytes (A-02)."""
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    stem = names.stem(t_id, what, ctx.iso if per_country else None, technology)
    files = []
    for extension, text in texts.items():
        path = ctx.out_dir / f"{stem}.{extension}"
        path.write_text(text, encoding="utf-8", newline="\n")
        files.append(path)
    files.append(
        _write_provenance(ctx, stem, _provenance(ctx, t_id, files, ctx.caption(caption), extra))
    )
    ctx.written.setdefault(t_id, []).extend(files)
    return files
