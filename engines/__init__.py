"""
engines/ — additive, top-level home for UCIP's Functional Defect Detection
capabilities (Functional Outcome Validation, Functional Anomaly, Content
Presence, Regression Intelligence, Root Cause Analysis, ...).

Nothing under this package is imported by discovery/, verification/,
runner/, plugins/, or reports/ — the dependency arrow only ever points
the other way (engines/ reads their already-public data/return values).
Adding a module here never requires touching any of those.
"""
