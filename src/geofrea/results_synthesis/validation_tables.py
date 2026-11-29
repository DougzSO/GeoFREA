"""T-R9 from the F7b tables: a read of persisted artifacts (M-F8-01).

A table F7b wrote empty because a decision parameter is null is written empty here too, with the reason in the caption: "not available" is
never shown as zero (D7, D-F8-007).
"""

from __future__ import annotations

from geofrea.external_validation.table_schemas import VALIDATION_TABLE_SCHEMA_VERSION
from geofrea.results_synthesis.inputs import ArtifactReader, MissingArtifactError
from geofrea.results_synthesis.output import BuildContext, write_table

T_R9 = "T-R9"


def _reason(reader: ArtifactReader, key: str) -> str:
    note = reader.skip_note(key)
    if not note:
        return "the table has no row"
    return f"{note.get('reason', 'skipped')} ({note.get('open_question', 'no open question named')})"


def t_r9(ctx: BuildContext) -> None:
    """T-R9: external validation (F7b): excluded share under existing plants, enrichment in the lowest-LCOE deciles, comparison with published
    potentials and the units behind them.

    Implements: T-R9.
    """
    caption_tail = " Existing plants reflect past auctions, policy and grid access: the table is plausibility evidence, not accuracy (M-F7b-04)."
    tables = {
        "exclusion_shares": (
            "exclusion_shares",
            (
                "Excluded share of the pixels under existing plants, by constraint (E1 to E6 and combined). Row set operating is the primary (every operating unit); "
                "exact_location_only is the variant with the units whose GEM location is exact (D-F7b-010)."
            ),
        ),
        "enrichment": (
            "enrichment",
            (
                "Capacity of existing plants against the deciles of eligible area ordered by the nominal LCOE at the reference member. Row set operating is the primary; "
                "exact_location_only is the variant with the units of exact GEM location (D-F7b-010)."
            ),
        ),
        "published_comparison": (
            "published_comparison",
            "National technical potential at the reference member beside published estimates, with the land-scenario interval.",
        ),
        "validation_units": ("units", "Existing units with their pixel and decile; exact_location_only marks the units of the variant (D-F7b-010)."),
    }
    for key, (what, text) in tables.items():
        ctx.begin()
        try:
            table = ctx.reader.table(key, {VALIDATION_TABLE_SCHEMA_VERSION})
        except MissingArtifactError as exc:
            ctx.skip(T_R9, key, str(exc))
            continue
        note = ""
        if table.empty:
            note = f" The table is empty: {_reason(ctx.reader, key)}."
        write_table(
            ctx,
            T_R9,
            what,
            table,
            text + caption_tail + note,
            latex=key != "validation_units",
        )
