"""Export package of the public platform (V3): the contract of the bundle, its validation and the region correspondence.

It reads nothing of the pipeline itself: the contract is independent of the phases, so the package is the last layer of the import
graph. The site (`web/`) reads the bundle that this contract describes. See `docs/platform/BUNDLE_CONTRACT.md`.
"""
