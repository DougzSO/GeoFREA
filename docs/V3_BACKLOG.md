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

## Added on 2026-12-27 (code cleanup)

Left in the tree because V2 changes no phase code (it enters the code fingerprints and the pre-registration).

### Unused definitions to check

No other occurrence in the code or the configuration; confirm each one before removing it (several are schema
fields that a configuration loader reads by name).

- Constants: `adaptive_expansion/contracts.py`, `core/constants.py`, `supply_gap/contracts.py`,
  `viz/mapstyle.py`, `results_synthesis/style.py`.
- Classes and fields of `core/config_schemas.py`.
- Functions: `results_synthesis/output.py:write_text_output`, `results_synthesis/profile_registry.py`
  (`register_profile`, `registered_profiles`), `results_synthesis/style.py:technology_color`,
  `supply_gap/kernels.py:s_region_index`.

### One-off scripts

Seventeen scripts under `scripts/audit`, `scripts/data` and `scripts/synthetic` are not imported by any code. All are
cited in the documents as the origin of evidence, so moving them means updating those citations.

### Documents

`METHODOLOGY.md` (Section 0 and the phase overview) still says that F4, F7 and M1 to M3 are built in later commands
and that the code holds the v1 phases; `README.md` says that M1 to M3 exist. Changing the method text needs the
author's authorization.
