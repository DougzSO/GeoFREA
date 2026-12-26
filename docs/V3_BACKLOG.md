# V3 backlog

Undated items left out of V2. The decision that opened this backlog is DEC-161; the open-question states are in
`STATUS.md`. This file collects the items in one place and does not change any V2 decision.

## From DEC-161

- Platform and hosting (OQ-013).
- Resolution sensitivity at 0.025 and 0.1 degrees (OQ-064, L-317).
- 1.8x slowdown of the BRA rivers and roads steps (OQ-095).
- Hydropower, legacy cleanup and naming.

## Added on 2026-12-26 (disk cleanup)

### Output layout

Reorganise `GeoFREA_data/outputs` so that each folder is easy to read, with short names. Deferred because the
current paths are used by the code, the run manifests, the reference store, the pre-registration baseline and the
official-round gate: changing them in V2 would require a new official round and new references.

Points to settle when this starts:

- One layout for the three countries; the layout before A-08 (`<phase>/artifacts/`) still exists under `outputs/`.
- `outputs/DATASET_INDEX.json` must be rebuilt after any move.
- Scale suffixes (`__0p05`, `__0p1deg`) used consistently in file and folder names.

### Portability of F1 keys

The `source_sha256` entries of F1 are keyed by absolute paths, so a copy of the data folder in another location
fails the check against the official reference. Use paths relative to the data folder.
