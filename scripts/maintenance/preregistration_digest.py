"""Print the digests of the pre-registered subset of the configuration and the text of the message of the tag `prereg-v2` (METHODOLOGY M-F7-13).

Read-only: it creates no tag, writes no file and changes nothing. The tag is created once by the author, on the commit that fills the subset, with the text
this script prints. Before any digest it reads every pinned input of the countries and compares its SHA-256, with no metadata cache and no option to skip it
(M-F4-09): the computational and validation entries of `config/raw_inputs/` and the climate files F4 consumes. It needs `GEOFREA_DATA_DIR` and takes several
minutes per country; exit 1 on any difference, and nothing is printed. It prints nothing either without the environment lock file
(`geofrea.core.preregistration.LOCK_FILE`):

    python scripts/maintenance/preregistration_digest.py                    # the registered countries (those that are not synthetic)
    python scripts/maintenance/preregistration_digest.py --countries PRT IND BRA
    python scripts/maintenance/preregistration_digest.py --check            # compares the live subset with the tag `prereg-v2` (exit 1 on a difference or no tag)

The subset and the way the digest is computed are in `geofrea.core.preregistration`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import input_integrity
from geofrea.core import paths as core_paths
from geofrea.core import preregistration as prereg
from geofrea.core.config_fingerprint import CONFIG_FILES, DiskConfigSource


def verify_data(countries: list[str]) -> None:
    """Read every pinned input of `countries` and the climate files F4 consumes; raise on the first country that differs."""
    from geofrea.climate_forcing_v2 import pipeline as v2
    from geofrea.hydrology_forcing.pipeline import verify_hydrology_inputs

    verifier = input_integrity.shared_verifier(core_paths.data_root(), "full")
    for iso in countries:
        report = verifier.verify(iso)
        manifest, root, cfg = v2.acquisition_manifest()
        climate = v2.verify_forcing_inputs(iso, cfg, manifest, root) + v2.verify_hazard_context_inputs(iso) + len(verify_hydrology_inputs(iso))
        print(f"verified {iso}: {report}; {climate} climate files", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--countries", nargs="+", help="default: every country of parameters.json that is not synthetic")
    parser.add_argument("--config-dir", type=Path, default=REPO / "config")
    parser.add_argument("--repo", type=Path, default=REPO, help="the git repository whose tag is read (default: this one)")
    parser.add_argument("--check", action="store_true", help="compare the live subset with the tag instead of printing the message")
    parser.add_argument("--tag-name", default=prereg.TAG_NAME, help="the name written in the message of the tag (an amendment is `prereg-v2-a<N>`)")
    parser.add_argument("--records-dir", type=Path, help="a directory with all the records (default: each at its place under GEOFREA_DATA_DIR/raw)")
    args = parser.parse_args(argv)

    if not (prereg.REPO_ROOT / prereg.LOCK_FILE).is_file():
        print(f"no environment lock file ({prereg.LOCK_FILE}): the environment is not frozen, no digest")
        return 1
    mismatch = prereg.lock_differences(prereg.REPO_ROOT)
    if mismatch:
        print(f"the installed environment is not the one of {prereg.LOCK_FILE}, no digest:")
        print("\n".join(f"  {line}" for line in mismatch))
        return 1
    source = DiskConfigSource({key: args.config_dir / name for key, name in CONFIG_FILES.items()}, args.config_dir / "turbines")
    countries = args.countries or prereg.registered_countries(source)
    try:
        for iso in countries:
            prereg.check_input_records(iso, source, args.records_dir)
    except (prereg.PreregistrationError, KeyError, OSError) as exc:
        print(f"climate input records: {exc}")
        return 1
    try:
        verify_data(countries)
    except Exception as exc:  # noqa: BLE001 - any integrity error refuses the digest
        print(f"input verification failed, no digest: {exc}")
        return 1
    if args.check:
        tag_name = prereg.resolve_tag_name(args.repo)
        conflict = prereg.tag_conflict(countries, source, args.repo, tag_name)
        if conflict is None:
            print(f"no tag {tag_name} in {args.repo}: the subset is a draft")
            return 1
        if conflict:
            print(f"the subset differs from the tag {tag_name}:")
            print("\n".join(f"  {line}" for line in conflict))
            return 1
        print(f"the subset of {', '.join(countries)} is the one registered in the tag {tag_name}")
        return 0

    digests = prereg.live_digests(countries, source)
    print(f"aggregate  {digests.aggregate}")
    for iso, digest in digests.countries.items():
        print(f"{iso:<10} {digest}")
    print(f"\n--- message of the tag (git tag -a {args.tag_name} -F <file>); nothing was created ---")
    print(prereg.tag_message(digests, args.tag_name), end="")
    return 0


if __name__ == "__main__":
    load_dotenv(REPO / ".env")  # GEOFREA_DATA_DIR and the shared raw directory, as `main.py` reads them; nothing of it is printed
    raise SystemExit(main())
