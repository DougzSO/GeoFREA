# Session 6C: separation of computational and presentation fingerprints (DEC-146)

Code commit `e654791`. No phase was run.

## Verification before the manifests were written

- Full suite: 2,981 passed, 2 skipped, 3 failed; the three were the F4 v2 invariants of DEC-146 (f), which pass after the adjustment (92 tests of those files and the new ones).
- Synthetic end-to-end F1 to F6 passed; hand validation of ZZZ: wind 25 of 25, solar 23 of 23.
- Internal cache keys, aligned-layer keys and the fingerprint of `technical_potential` are equal before and after.

## Rebaseline (0.05 degree manifests only)

`rebaseline_code_fingerprint.py --phases land_eligibility overview potential_maps --apply`; every entry proved. Backup with `SHA256SUMS`: `_backup/session6c_manifests_20261213/`. In each manifest only `code_fingerprint`, `cold_code_fingerprint` and `code_rebaselines` of the three phases changed; the `__0p1` manifests are unchanged.

| File | SHA-256 before | SHA-256 after |
|---|---|---|
| BRA manifest | `193ade2178c9e6b657cf713a2ac74ea5cfe172d43b0ad1d1005a2ed52b11424f` | `d611b53aacb255ef4a272fb027c9e48441915ed1a912d68ba292fd268187bfdd` |
| IND manifest | `bb51130216df2b9c7dc5f5c064ba573c38f8ffb554e90b4f11807ae0faf5e314` | `aebe38bc69d2f3578dd93628c53a0f4515f52b21e5d94e98584a5171aa8f7e74` |
| PRT manifest | `7d42c148192050bf07a82844cc1d7214b669503766df153f0b5187cfc0d64899` | `a234ad59094ae715e5318bfe3292b234dbe07f2b6cf5c20bfd00c08a658160a8` |

| Phase (equal in the three countries) | Fingerprint before | Fingerprint after |
|---|---|---|
| land_eligibility | `435496763ca06c7ec2c4ab36f92453fe67d3fd680515efa8e10485e3b2725faf` | `72dc9c865300e9490a1886420adc97af093dfe1ef99dd359be11a257a33c2870` |
| overview | `7630b4ea9d4e0df249e3f09038b3f4b9ca8f97b01b347c5019f50aeb1c4b1d1f` | `cf76eb08d41587ec183afb84dbe2ca2936c474cd797a6f3bc7f85b5db89c4f0c` |
| potential_maps | `ec6ca61bf1636d0aa85ecd438f7cf82507ba4cdcba61d080dffc1f6f70e65823` | `340b47db917f354061922ff8bec9ee919d46efe6f044eccb66134b1e74c3829a` |

## `main.py --plan` before and after

| Phase | BRA before | BRA after | IND before | IND after | PRT before | PRT after |
|---|---|---|---|---|---|---|
| data_acquisition | resume | resume | resume | resume | resume | resume |
| data_quality_audit | resume | resume | resume | resume | resume | resume |
| external_inputs | resume | resume | resume | resume | resume | resume |
| grid_alignment | resume | resume | resume | resume | resume | resume |
| climate_forcing | refused | execute | refused | execute | refused | execute |
| climate_maps | resume | execute | resume | execute | resume | execute |
| hazard_context | resume | execute | resume | execute | resume | execute |
| siting_layers | resume | resume | resume | resume | resume | resume |
| land_eligibility | resume | resume | resume | resume | resume | resume |
| overview | resume | resume | resume | resume | resume | resume |
| technical_potential | resume | resume | resume | resume | resume | resume |
| lcoe_modeling | execute | execute | execute | execute | execute | execute |
| external_validation | execute | execute | execute | execute | execute | execute |
| lcoe_maps | execute | execute | execute | execute | execute | execute |
| potential_maps | resume | resume | resume | resume | resume | resume |

`external_validation` was `execute` before (stale upstream) and `lcoe_modeling` `execute` (configuration, DEC-120). Before, `climate_forcing` was refused (artifact keys); it now executes. `technical_potential`, `potential_maps` and `overview` are listed by the plan as `may_become_stale` when an input they consume changes content.

## Closure audit (DEC-147)

- Pre-registration: `manifest_pin` of `isimip3b_v2_manifest.json` is schema 1, 1,425 entries, SHA-256 `93465de221b1045d46c4831fb0f346ac37b58530ab425464f6c6b35f007b85c2`, computed from the manifest on disk (read only). No tag and no definitive digest.
- `--plan` after the pin entered the configuration fingerprint: the actions of the table above are unchanged; the reason of `climate_forcing` and `hazard_context` is now the changed configuration.
- 0.1 degree: the `__0p1` manifests have entries up to `lcoe_modeling`; no phase of the 0.05 degree graph reads them. `results_synthesis` (F8) opens a reader of the other scale and no builder reads an artifact through it. Their SHA-256 are those of `SHA256SUMS.0p1.before`.
- Manifests on disk equal the "after" hashes above and the backups equal the "before" hashes.
- Rasters: the consumers of the rasters of `potential_maps` and `lcoe_maps` (`results_synthesis`) declare them as requirements; `tests/unit/test_raster_invalidation.py`.
- F4 v2 invariants: the integration layer is again `pipeline.py` and `__init__.py`; `maps.py` has an exact list of shared imports; every acquisition key the v2 pipeline reads is asserted to be in the configuration fingerprint.
- Verification: full suite in one process, 3,001 passed, 3 skipped, 0 failed (one of the skipped, a test of the pin against the data directory that the test environment can never run, was then removed; the check was run directly and the pin matches the manifest on disk). Synthetic end-to-end passed; hand validation of ZZZ: wind 25 of 25, solar 23 of 23. CI runs `ruff check src tests scripts main.py`, which passes; scripts under `docs/evidence/` are outside it.
