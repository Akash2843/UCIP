"""
config/version.py — the single source of truth for UCIP's version string.

Semantic versioning (https://semver.org). 1.0.0 marks the Phase 7
(Documentation & Production Freeze, 2026-07-25) baseline: the frozen
manufacturer-adapter baseline untouched, the Universal Engine layers
(AI-Assisted Validation, FOVE, Root Cause Analysis, Historical
Intelligence, Final Reporting Integration) all Production Stable, full
regression clean (1187 tests, 0 failed, 0 errors, 1 pre-existing skip).

Read by main.py, launcher.py's `--version` flag, and pyproject.toml
(via `[tool.setuptools.dynamic]`'s `attr` source) so there is exactly one
place to bump this.
"""
__version__ = "1.0.0"
