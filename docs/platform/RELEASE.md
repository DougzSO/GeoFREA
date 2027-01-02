# RELEASE.md: publishing, checking, rolling back and taking down the platform site

Current scope of the first publication (owner authorization of 2027-01-01, DEC-180): world map, Overview and Fleet and gap
of BRA, PRT and IND. Every act below needs its own explicit authorization of the owner.

## What is published

- The bundle `20261216T023657Z-699973b1-bundle` (contract 1.2.0), as the asset `bundle.tar.gz` of a GitHub Release, and
  the site built from it by `.github/workflows/deploy.yml`.
- The hashes are in `web/bundle.lock.json` (in Git). Nothing else derived from the official round enters Git.

## Publish

1. Build the asset on the machine that holds the bundle: `tar -czf bundle.tar.gz -C <bundle folder> .` The folder is
   `GEOFREA_DATA_DIR/platform/<bundle version>/`. The asset stays outside the repository.
2. Check it: `node web/scripts/verify_lock.mjs <bundle folder>` must print `bundle matches the lock`.
3. Create the Release (authorization 1): tag `platform-bundle-<round id>`, notes from `docs/platform/release_notes_draft.md`,
   asset `bundle.tar.gz`.
4. Enable Pages with source "GitHub Actions" and create the environment `production` with the owner as required reviewer
   (authorization 2).
5. Run the workflow `deploy` with the tag (authorization 3) and approve the `production` environment when asked.

## Check

- The build job stops on a wrong hash, a missing or extra file, a failed validator, a broken link, or a local path in the
  site. On the public address, repeat: numbers of the three countries against the tables, links, and a search for
  `GeoFREA_data`, drive letters and `.env`.

## Roll back

- Run `deploy` with the tag of the previous Release from the commit that holds the matching lock file (`gh workflow run deploy.yml --ref <commit> -f release_tag=<tag>`): the lock file of a later commit refuses an earlier bundle. If there is none, take the site down.

## Take the site down

- Settings, Pages, unpublish; or disable the `production` environment. Delete the Release asset if the bundle must also go.
  Copies already cached or indexed by third parties cannot be recalled.
