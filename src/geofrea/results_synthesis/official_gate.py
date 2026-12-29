"""The publication gate of F8 (M-F7-13, DEC-154): F8 publishes an official result only from a complete official round.

The gate reads the PRESERVED declaration of the round, `outputs/official/<invocation_id>/official_round.json`, and never the active
`outputs/official_round.json`: every real invocation of `main.py` rewrites the active file at its start and at its end, so while F8 runs the active
declaration says `complete: false`. The preserved copy is written once by the finalizer of the round and never rewritten.

It refuses unless the preserved declaration is complete, has no problem, was made from a clean tree under the methodology version of this build (with the
single authorized exception `AUTHORIZED_EXCEPTION`, DEC-164), lists the
country, sits in the folder of its own invocation, and every official F7 product it names still has the SHA-256 recorded. It checks the registration
tag in force at the round, the highest `prereg-v2-a<N>` whose commit is an ancestor of the commit of the round (DEC-166): the tag must exist and be
annotated, and an amendment registered after the round does not replace it. For each phase the round executed in
the country it checks that the manifest of the country still records the finish time of the round, so a later rerun of an upstream phase (a partial or
provisional result) is refused. Nothing is recomputed: the gate only reads declarations, hashes and the tag.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from geofrea.results_synthesis.inputs import sha256_of

ROUND_FILE = "official_round.json"
OFFICIAL_DIR = "official"


@dataclass(frozen=True)
class VersionException:
    """One round that a later methodology version may publish: every identity is pinned, nothing is a range."""

    round_version: str
    build_version: str
    invocation_id: str
    declaration_sha256: str
    preregistration_tag: str
    preregistration_aggregate: str
    decision: str
    added_item: str


# DEC-164: methodology 12.3.0 only adds the exploratory question RQ-T (DEC-163) to the text the official V2-5 round was run under.
AUTHORIZED_EXCEPTION = VersionException(
    round_version="12.2.0",
    build_version="12.3.0",
    invocation_id="20261216T023657Z-699973b1",
    declaration_sha256="db60af0b6d77fff6ddb272fd778b78b4e4b9485cd163de5c582409ace7357df7",
    preregistration_tag="prereg-v2-a3",
    preregistration_aggregate="e800ea503cbd9790aaa3664ec502d7843d0875a540b6d14246c81b2b87234412",
    decision="DEC-163",
    added_item="RQ-T",
)


class OfficialRoundError(RuntimeError):
    """F8 refuses to publish an official result: the round is not complete or does not match the files on disk."""


@dataclass(frozen=True)
class OfficialRound:
    """What an official publication cites: the round, the registration tag and the official F7 products of the country with their hashes."""

    invocation_id: str
    run_id: str
    git_commit: str
    methodology_version: str
    preregistration_tag: str
    preregistration_aggregate: str
    declaration_sha256: str
    f7_products: dict[str, str]
    version_exception: str = ""
    countries: tuple[str, ...] = ()

    def provenance(self) -> dict:
        block = {
            "official": True,
            "invocation_id": self.invocation_id,
            "round_run_id": self.run_id,
            "round_git_commit": self.git_commit,
            "round_methodology_version": self.methodology_version,
            "round_declaration_sha256": self.declaration_sha256,
            "preregistration_tag": self.preregistration_tag,
            "preregistration_aggregate": self.preregistration_aggregate,
            "f7_official_products": dict(sorted(self.f7_products.items())),
        }
        if self.version_exception:
            block["methodology_version_exception"] = self.version_exception
        return block


def not_official_provenance() -> dict:
    """The block of a build that is not an official publication (a synthetic fixture with test values)."""
    return {"official": False}


def preserved_declaration(outputs: Path) -> Path:
    """The preserved declaration of the latest complete round under `outputs/official/`, or raise.

    Only a file in the folder of its own invocation counts, and only if it says `complete: true`; the highest invocation identifier wins (they begin
    with the UTC time of the invocation).
    """
    found: list[tuple[str, Path]] = []
    for candidate in sorted((Path(outputs) / OFFICIAL_DIR).glob(f"*/{ROUND_FILE}")):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("complete") is True and data.get("invocation_id") == candidate.parent.name:
            found.append((candidate.parent.name, candidate))
    if not found:
        raise OfficialRoundError(
            f"no complete preserved declaration under {Path(outputs).name}/{OFFICIAL_DIR}/: there is no official round to publish from"
        )
    return max(found)[1]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


def _tag_in_force(repo: Path, commit: str) -> str:
    """The highest amendment tag whose commit is an ancestor of `commit`; with none, the highest tag, which the checks then refuse."""
    from geofrea.core import preregistration as prereg

    listed = _git(repo, "tag", "-l", "prereg-v2-a*", "--merged", commit)
    found = [(int(m.group(1)), line.strip()) for line in listed.stdout.splitlines() if (m := prereg.AMENDMENT_TAG.match(line.strip()))] if listed.returncode == 0 else []
    if found:
        return max(found)[1]
    if _git(repo, "merge-base", "--is-ancestor", f"{prereg.TAG_NAME}^{{commit}}", commit).returncode == 0:
        return prereg.TAG_NAME
    return prereg.resolve_tag_name(repo)


def _tag_problems(repo: Path, commit: str) -> tuple[list[str], str, str]:
    """(problems, tag name, aggregate digest of the tag) for the registration tag in force at the commit of the round (DEC-166)."""
    from geofrea.core import preregistration as prereg

    name = _tag_in_force(repo, commit)
    try:
        message = prereg.read_tag_message(repo, name)
    except prereg.PreregistrationError as exc:
        return [str(exc)], name, ""
    if message is None:
        return [f"the registration tag {name} does not exist"], name, ""
    aggregate = prereg.parse_tag_message(message).aggregate or ""
    problems: list[str] = []
    if not aggregate:
        problems.append(f"the tag {name} carries no aggregate digest")
    tagged = _git(repo, "rev-list", "-n1", name).stdout.strip()
    if not tagged or _git(repo, "merge-base", "--is-ancestor", tagged, commit).returncode != 0:
        problems.append(f"the commit of the tag {name} is not an ancestor of the commit of the round ({commit[:7]})")
    return problems, name, aggregate


def _without_addition(text: str, rule: VersionException) -> list[str]:
    """The lines of METHODOLOGY without the added item, its sub-bullets, the version row and the changelog row of the new version."""
    kept: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith(f"- **{rule.added_item} "):
            inside = True
            continue
        if inside and line.startswith("  "):
            continue
        inside = False
        if line.startswith(("| Version |", f"| {rule.build_version} |")):
            continue
        kept.append(line)
    return kept


def _exception_problems(rule: VersionException, repo: Path | None, path: Path, declaration: dict, tag: str, aggregate: str) -> list[str]:
    """Why the authorized exception does not cover this round; empty when it does."""
    problems: list[str] = []
    if repo is None:
        return ["the methodology exception needs the repository (tag, DEC and METHODOLOGY are checked)"]
    if declaration.get("invocation_id") != rule.invocation_id or sha256_of(path) != rule.declaration_sha256:
        problems.append(f"the methodology exception covers only the preserved declaration of {rule.invocation_id}")
    if tag != rule.preregistration_tag:
        problems.append(f"the methodology exception needs the tag {rule.preregistration_tag}, found {tag}")
    if aggregate != rule.preregistration_aggregate:
        problems.append(f"the aggregate digest of the tag {tag} is not the registered one")
    decisions = repo / "docs" / "DECISIONS.md"
    if not decisions.is_file() or f"{rule.decision} - " not in decisions.read_text(encoding="utf-8"):
        problems.append(f"{rule.decision} is not recorded in docs/DECISIONS.md")
    then = subprocess.run(
        ["git", "-C", str(repo), "show", f"{declaration.get('git_commit')}:docs/METHODOLOGY.md"],
        capture_output=True, encoding="utf-8", check=False,
    )
    now = repo / "docs" / "METHODOLOGY.md"
    if then.returncode != 0 or not now.is_file():
        problems.append("docs/METHODOLOGY.md of the round or of this build cannot be read")
    elif _without_addition(now.read_text(encoding="utf-8"), rule) != _without_addition(then.stdout, rule):
        problems.append(f"docs/METHODOLOGY.md differs from the text of the round by more than {rule.added_item}")
    return problems


def verify_official_round(
    outputs: Path,
    iso: str,
    manifest: Path,
    *,
    methodology_version: str,
    repo: Path | None = None,
) -> OfficialRound:
    """Return the official round of `iso`, or raise `OfficialRoundError` with every reason found.

    Args:
        outputs: The `outputs` directory (holds `official/<invocation_id>/`).
        iso: The country to publish.
        manifest: The run manifest of `iso` at the active scale.
        methodology_version: The version of `docs/METHODOLOGY.md` of this build.
        repo: The repository whose tags register the subset; without it the tag is not checked (tests of the declaration alone).
    """
    outputs = Path(outputs)
    path = preserved_declaration(outputs)
    declaration = json.loads(path.read_text(encoding="utf-8"))
    folder = path.parent.relative_to(outputs).as_posix()
    problems: list[str] = []
    if declaration.get("problems"):
        problems.append(f"the round lists problems: {declaration['problems']}")
    if declaration.get("dirty") is not False:
        problems.append("the round was made from a tree that was not clean")
    if iso not in declaration.get("countries", []):
        problems.append(f"{iso} is not a country of the round")
    products = declaration.get("official_products") or {}
    mine = {n: h for n, h in products.items() if n.startswith(f"{folder}/{iso}/")}
    if not mine:
        problems.append(f"the round names no official F7 product of {iso} in {folder}")
    for name, expected in sorted(products.items()):
        file = outputs / name
        if not name.startswith(f"{folder}/"):
            problems.append(f"official product outside the folder of its invocation: {name}")
        elif not file.is_file():
            problems.append(f"official product missing: {name}")
        elif sha256_of(file) != expected:
            problems.append(f"official product changed after the round: {name}")
    tag_name, aggregate = "", ""
    if repo is not None:
        tag_issues, tag_name, aggregate = _tag_problems(Path(repo), str(declaration.get("git_commit", "")))
        problems.extend(tag_issues)
    exception = ""
    used = declaration.get("methodology_version")
    if used != methodology_version:
        rule = AUTHORIZED_EXCEPTION
        mismatch = f"the round used methodology {used}, this build reads {methodology_version}"
        if (used, methodology_version) != (rule.round_version, rule.build_version):
            problems.append(mismatch)
        else:
            issues = _exception_problems(rule, None if repo is None else Path(repo), path, declaration, tag_name, aggregate)
            if issues:
                problems.extend([mismatch, *issues])
            else:
                exception = rule.decision
    phases = json.loads(Path(manifest).read_text(encoding="utf-8")).get("phases", {}) if Path(manifest).is_file() else {}
    for phase, record in sorted(declaration.get("execution", {}).get(iso, {}).items()):
        entry = phases.get(phase) or {}
        if entry.get("status") != "success":
            problems.append(f"{iso} {phase}: status {entry.get('status')!r} in the manifest, not success")
        elif entry.get("finished_at") != record.get("finished_at"):
            problems.append(
                f"{iso} {phase}: finished {entry.get('finished_at')} in the manifest, {record.get('finished_at')} in the round "
                "(the phase ran again after the round)"
            )
    if problems:
        raise OfficialRoundError("F8 refuses to publish an official result: " + "; ".join(problems))
    return OfficialRound(
        invocation_id=declaration["invocation_id"],
        run_id=declaration["run_id"],
        git_commit=declaration["git_commit"],
        methodology_version=declaration["methodology_version"],
        preregistration_tag=tag_name,
        preregistration_aggregate=aggregate,
        declaration_sha256=sha256_of(path),
        f7_products=mine,
        version_exception=exception,
        countries=tuple(declaration.get("countries", ())),
    )
