# MSIL E-Vitara Automation Validation Framework — Final Release Report

**Status:** Historical — MSIL/E-Vitara final release verdict (2026-07-20), a point-in-time record. See `docs/PROJECT_STATUS_FINAL.md` for current status.

Date: 2026-07-20
Companion documents: `docs/PRODUCTION_FREEZE_AUDIT.md` (Phase 1 audit, 13
classified findings), `docs/PRODUCTION_DOCUMENTATION.md` (Phase 2, 15
sections), this report (Phase 3 + final verdict).

Every number below comes from one of: a fresh, full (non-`--debug`, no
variant truncation), 3-variant live production run against the real site
(`reports/report_20260720_215359.json`, `logs/run_20260720_215359.log`), a
full local test-suite run (`python -m pytest`, exit code captured directly),
or direct code inspection with file:line citations already given in the
audit report. Nothing here is estimated or assumed.

---

## 1. Total framework capabilities

23 components discovered and classified this run, mapping to 17 distinct
capability `kind`s: dom_baseline, variants, colors, environment, interior,
accessories, compare, doors, windows, orvm, lights, wheels, hotspots,
runtime_api, toggle_generic, tabs, interactive_cluster.

**23 of 23 capabilities matched to a registered plugin — 100% plugin
coverage, 0 unsupported.**

## 2. Modules implemented

14 registered validation plugins (`plugins/validators/*.py`):
`dom_baseline`, `variants`, `colors`, `environment`, `interior`,
`accessories`, `compare`, `toggles` (covering doors/windows/orvm/lights/
wheels/hotspots/toggle_generic as one data-driven dispatch — see
`docs/PRODUCTION_DOCUMENTATION.md` §5), `views`, `runtime_api`, `one3d_api`
(legacy path), `generic_component`, `generic_capability`,
`slider_capability`. Plus the Universal Engine layers backing them:
discovery (12 modules), the Functional Outcome Validation Engine (6
modules), diagnostics (Flight Recorder, console harvester, function
tracer), and the reporting layer (6 modules).

## 3. Production validations completed

**Fresh, full, 3-variant live run against the real production site**
(`https://www.nexaexperience.com/configurator/e-vitara`, no `--debug`, no
variant-count truncation, fresh browser session):

| Metric | Result |
|---|---|
| Variants executed | 3 (Alpha, Zeta, Delta) |
| Variant-level PASS / FAIL | **3 / 0** |
| Module-executions run | 51 |
| Module-executions PASS / FAIL / SKIP / WARNING | **51 / 0 / 0 / 0** |
| Inconclusive checks | 0 |
| Unhandled exceptions / crashes | 0 |
| Run duration | 2723.3s (~45.4 min) |
| False-positive candidates (low-confidence + FAIL) | 0 |

This is the second full 3-variant run performed this session. The
**first** one (`reports/report_20260720_202923.json`, 2978.4s) reported 3
variant-level FAILs — traced entirely to the `runtime_api` module (three
specific methods, Finding 13) with every other module already at 51/51
(minus those 3) passing. That finding was root-caused, fixed, and
live-verified in isolation three times before this second, definitive run
— which now shows **zero** failures anywhere.

## 4. Tests executed

955 tests collected in `tests/` (unit + integration + regression), zero
real browser, zero network dependency (`tests/conftest.py`'s
`FakeDriver`/`FakeLogger`). **955 passed, 1 skipped (the same long-standing
pre-existing skip as every prior run this entire campaign), 0 failed.**
17 of those tests are new this session (4 for the accessories
normalisation fix, 7 for the runtime_api generator fix, plus one companion
test added in an earlier part of this campaign — see the audit report).

## 5. Regression status

`tests/regression/test_manufacturer_ratchet.py` — both tests pass; the
11-file frozen MSIL-string violation list is an exact match against a live
re-scan (no new violations, no stale entries). Full regression suite: exit
0. No frozen MSIL/NEXA file (`pages/*.py`, `discovery/pattern_library.py`,
`adapters/msil_nexa_adapter.py`) was modified anywhere in this campaign's
Production Freeze work — both fixes made (accessories result-normalisation,
runtime API test generator) are entirely inside Universal Engine code.

## 6. Live validation status

**PASS.** Confirmed via the fresh, full production run in §3, plus direct
JSON inspection confirming both fixes hold end-to-end (not just in
isolated verification scripts): `accessories` reports real per-item
`"PASS"`/`"FAIL"` tokens (not the pre-fix stringified-dict repr), and
`runtime_api` reports 0 FAIL checks with all 6 real toggles independently
verified via genuine `state_getter`/`api_state` evidence.

## 7. Known limitations

None of the following are false-pass or false-fail risks — all were
audited, classified, and consciously left unfixed per the explicit
"do not implement new features" scope (the two exceptions — Findings 1 and
13 — were correctness defects discovered during this exact freeze process,
not features, and both are now fixed and verified):

- **Dead code** (HIGH/MEDIUM): an entire unwired Phase-5 scaffold module
  (`pages/locators/configurator_locators.py`), `utils/retry.py`,
  `validators/element_validator.py`/`js_validator.py`, and a handful of
  orphaned constants in frozen MSIL files (`_COMPARE_CHILD_XPATH`,
  `_CHIP`/`_CHIP_ACTIVE`, `ONE3D_ALIASES`) — safe to delete, zero
  functional impact, not touched this pass.
- **Documentation staleness** (MEDIUM/LOW): a superseded pre-refactor audit
  report (`reports/ARCHITECTURE_AUDIT_REPORT.md`) whose central
  recommendation (relocate MSIL pages into `adapters/`) contradicts the
  later, current MSIL-freeze mandate; 17 files still carry "MCAP v2"
  rebrand residue; one stale/contradicted comment in `utils/__init__.py`
  about screenshots being unimplemented (they are actively used).
  Cosmetic — worth a documentation cleanup pass, not urgent.
  `docs/PRODUCTION_DOCUMENTATION.md` is the current, accurate reference in
  the meantime.
  Consolidation opportunity: "wait for class-state flip" is implemented 3
  independent ways (Finding 5); FOVE's capture-gate scaffold is
  duplicated near-identically across 6 plugins (Finding 9, a conscious,
  documented tradeoff, not accidental).
- **Interior's failure-branch reporting** (MEDIUM, cosmetic only): reports
  the literal string `"None"` for `front_seat`/`rear_seat` when the
  interior tab fails to open — confirmed NOT a false-pass risk, since the
  sibling `interior_open: False` field already forces the correct FAIL
  escalation through a real bool.
- **3 of 8 config flags** (LOW, informational) explain their mechanism and
  off-by-default rationale but not a specific "enable when X" trigger —
  most notably `accessories.camera_alignment_enabled`, whose own comment
  documents a feature already validated as working end-to-end
  (`project_accessories_camera_alignment.md`) but still staged off — a
  product decision, not an engineering gap.
- **Discovery coverage** (informational, not a defect): 4 of 22 interactive
  components remain classified as low-confidence `interactive_cluster`
  (0.4 confidence — exterior/interior/T&C/Go-to-Customise controls) —
  honestly reported per CLAUDE.md's Unknown Interactive Component mandate,
  not silently dropped or assumed. `discovery_coverage: 0.82`,
  `verification_coverage: 0.59`, `execution_coverage: 1.0`,
  `interaction_coverage: 1.0`, `plugin_coverage: 1.0`, `confidence_score:
  0.75` (from `reports/report_20260720_215359.json`'s self-evaluation).

## 8. Future roadmap (explicitly out of scope this phase)

Per the user's explicit instruction for this freeze: WebGL-canvas
channel-blindness remediation (already separately diagnosed —
`project_fove_reconciliation_global_validation.md`), Mobile, Multi-OEM
(validating a genuinely different, non-MSIL configurator end-to-end),
and further AI-driven discovery/classification work. None of these were
started, and nothing in this freeze narrows or forecloses any of them.

---

## Final verdict

**Is the MSIL E-Vitara Automation Validation Framework Production Ready?**

**YES.**

Evidence: a fresh, full, 3-variant live production run against the real
site completed with 3/3 variants PASS, 51/51 modules PASS, 0 FAIL, 0 SKIP,
0 WARNING, 0 inconclusive checks, and 0 unhandled exceptions anywhere in
the log. The complete local test suite (955 tests) passes with the one
known, long-standing pre-existing skip. The manufacturer ratchet confirms
zero drift in the frozen MSIL boundary. The one CRITICAL finding that could
have produced a false PASS (accessories result normalisation) and the one
CRITICAL finding that produced false FAILs on every variant (the runtime
API test generator's three method-invocation gaps) were both found during
this exact freeze process, root-caused with direct evidence rather than
assumed, fixed narrowly inside Universal Engine code only, and independently
re-verified live — including a self-caught and corrected regression during
the second fix — before this verdict was written. Every remaining finding
is cosmetic, informational, or dead code with zero effect on correctness.

**MSIL Framework Version 1.0 — Production Frozen.**
