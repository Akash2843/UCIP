# Accessory Native Presentation — Production Implementation Verification Report

**Status:** Historical — point-in-time verification report (2026-07-20); the feature it verified (native accessory camera presentation) remains live and enabled by default. See `docs/PROJECT_STATUS_FINAL.md` for current status.

Date: 2026-07-20
Status: shipped, verified, live-validated across the full accessory catalog.
Scope: `accessories.camera_alignment_enabled` flipped from `false` to `true`
(production default). This is a config change plus a small test update —
the presentation logic itself in `pages/accessories_page.py` was already
built, unchanged, across this campaign's earlier v1→v2→v3 work (see
`project_accessories_camera_alignment.md`) and already matched the
required production flow exactly.

---

## Background: how this was proven, not assumed

Following MSIL Framework 1.0's Production Freeze, a strictly-scoped,
code-change-free R&D investigation was run (real live browser, real
screenshots, no assumptions) to determine whether
`ONE3D.setAccessorieCamera(partId)` — the mechanism the framework already
used, off by default — actually reproduces the site's own native accessory
presentation:

1. Found the real native-preview trigger empirically: clicking an
   accessory's **thumbnail image** (not the Add button, which triggers
   zero camera/door calls on its own) moves the camera into the
   accessory's focus view without adding it to the scene.
2. Pixel-diffed a real screenshot of that native-preview state against a
   real screenshot of the framework's presentation
   (`setAccessorieCamera(partId)`, called post-Add, exactly as production
   code already does it) for **PVC Floor Mat Black** — the accessory
   flagged as most likely to show a mismatch (an interior-reveal case).
   Result: 0.96% of viewport pixels differed meaningfully; camera framing,
   distance, angle, zoom, rotation, and door-open state were identical.
   The only non-noise differences (accessory branding text, a seat-texture
   stipple) are explained by the native-preview screenshot being taken
   *before* the accessory is actually added to the scene — a sequencing
   difference, not a camera/door/rendering defect.

Full evidence trail: `project_accessory_native_presentation_production.md`
(memory).

---

## Production flow — verified against the actual code, not assumed

| Step | Requirement | Implementation | Status |
|---|---|---|---|
| 1 | Add accessory | `pages/accessories_page.py:483` `self.js_click(add_btn)` | Pre-existing, unchanged |
| 2 | Wait until fully attached | `:487` `_settle_added_list()` (poll-based, extends beyond the fixed baseline sleep only when growth hasn't appeared yet) | Pre-existing, unchanged |
| 3 | Resolve real partId from added mesh | `:530` `_part_id_for_meshes(appeared_meshes)` — joins the SAME mesh-diff already computed for the conflict cross-check, never a second identification mechanism | Unchanged |
| 4 | Call `ONE3D.setAccessorieCamera(partId)` | `:533` `_apply_accessory_presentation(part_id)` | Unchanged |
| 5 | Wait for native presentation to stabilize | `:536` `self._wait.for_canvas_stable()` | Unchanged |
| 6 | Execute validation in that presentation | `scene_confirmed_add`/conflict checks are runtime-state reads (`ONE3D.getAddedAccList()`), not camera/pixel-dependent by construction — already proven camera-independent earlier this campaign; their FAIL branches are evaluated after presentation is applied | Unchanged, correct by design |
| 7 | Capture screenshot only on failure | `:553-554`, `:575-576` `_attach_camera_screenshot_evidence`, gated on `scene_confirmed is False` or a confirmed conflict defect | Unchanged |
| 8 | Call `ONE3D.exitAccessoriesView()` | `:601` `_exit_accessory_presentation()` | Unchanged |
| 9 | Wait for cleanup stabilization | `:603` `self._wait.for_canvas_stable()` | Unchanged |
| 10 | Continue to next accessory | Loop continues | Unchanged |

**No code change was required in `pages/accessories_page.py` or
`plugins/validators/accessories.py`** — the flow already matched exactly.
The one pre-existing `time.sleep(2)` at line 484 predates this feature
entirely (it's part of the baseline add-detection flow) and was left
untouched — it is not part of "the native accessory presentation" this
report certifies.

## Requirements checklist

| Requirement | Verified |
|---|---|
| No hardcoded camera presets | ✅ — `setAccessorieCamera` resolves position/type/name entirely inside ONE3D from the part ID; nothing in the framework names a preset |
| No accessory-specific branching | ✅ — `_part_id_for_meshes` is a generic mesh→part-ID lookup; no category checks anywhere in the call path |
| No preview simulation | ✅ — every call is a real native ONE3D method, never simulated |
| No long-press simulation | ✅ — not present, never was |
| No fixed sleeps (new code) | ✅ — the presentation-specific code path uses only `SmartWait.for_canvas_stable()`, zero new `time.sleep()` calls |
| Native runtime behavior only | ✅ — `setAccessorieCamera`/`exitAccessoriesView` are the site's own methods |
| Backward compatibility preserved | ✅ — the flag still fully restores byte-identical pre-2026-07-20 behavior when set to `false` (explicit opt-out now tested — see below) |
| Configurable through the existing flag | ✅ — `accessories.camera_alignment_enabled` unchanged in shape, only its default value changed |

## Implementation changes made

1. **`config/config.json`** — `accessories.camera_alignment_enabled`:
   `false` → `true`. `_comment` updated with the evidence trail and an
   explicit rollback instruction.
2. **`tests/unit/test_accessories_camera_alignment.py`**:
   - Added `_disable_camera_alignment(monkeypatch)`, mirroring the existing
     `_enable_camera_alignment()`, so the off-path is tested via explicit
     opt-out rather than depending on whichever value ships as default.
   - `test_camera_alignment_disabled_by_default` → renamed
     `test_camera_alignment_enabled_by_default`, now asserts `True`.
   - `test_disabled_by_default_new_keys_present_but_no_native_calls` →
     renamed `test_explicitly_disabled_new_keys_present_but_no_native_calls`,
     now drives the off-path via `_disable_camera_alignment(monkeypatch)`
     explicitly. The guarantee itself (off means byte-identical old
     behavior, zero extra native calls, zero screenshots) is unchanged.
   - Module docstring updated to reflect the new default.
   - No other test file in the repository references this flag.

## Verification

**Unit tests**: `tests/unit/test_accessories_camera_alignment.py` — 28/28
pass.

**Full regression**: `python -m pytest` — 955 passed, 1 skipped (the same
pre-existing skip as every prior run this campaign), 0 failed, exit 0.
Test count unchanged (two tests renamed/repurposed, none added or
removed).

**Live production validation** (the critical step — only 2 of 24
accessories had been individually spot-tested with this flag before now):
a `launcher.py` run temporarily scoped to `accessories` + `variants` +
`dom_baseline` only (via `config.json`'s `modules` override map, reverted
immediately after — the override was never left in place) across all 3
real e-vitara variants, with the new default in effect:

| Variant | Accessories module status | Duration | Accessories tested |
|---|---|---|---|
| Alpha | PASS | 240.4s | 24/24 |
| Zeta | PASS | 286.4s | 24/24 |
| Delta | PASS | 298.0s | 24/24 |

**0 FAIL, 0 exceptions, 0 skipped-at-module-level anywhere in the run.**
All four floor-mat SKUs (Black, Transparent, Carpet Premium, 3D) were
included and all PASS — confirmed to share the same `CAM_FLOOR_MAT` camera
group, so their identical outcome is expected, not a gap in coverage.
Duration increased by roughly 50-100s per variant over the pre-change
baseline (~191-227s), consistent with the added cost of one extra native
call pair + two `for_canvas_stable()` waits per accessory across the full
24-item catalog.

## Known, previously-reported limitations (not fixed, not blockers)

Carried forward from the R&D investigation, unchanged by this
implementation:
- `ONE3D.isDoorOpen()` does not reflect this presentation's own door
  tween — it tracks a separate mechanism. Not a defect in the
  presentation itself, just the wrong signal to read if a future
  investigation wants runtime confirmation of "is the door open" for this
  specific flow.
- `SmartWait.for_canvas_stable()`'s `canvas.toDataURL()` signal is
  confirmed blind/constant on this WebGL canvas regardless of real camera
  movement. It returned correctly-timed results in every case tested
  (live screenshots proved the frame was already fully settled and stayed
  pixel-identical for several seconds afterward), but this is observed
  timing overlap with `setAccessorieCamera`'s own synchronous execution
  time, not a property the signal itself guarantees. Flagged for future
  awareness, not treated as a blocker given the full-catalog live result
  above.

## Verdict

Native accessory presentation via `ONE3D.setAccessorieCamera(partId)` /
`ONE3D.exitAccessoriesView()` is now the official, default, live-validated
production behavior for the accessories module, fully reversible via the
existing configuration flag, with zero regressions across the complete
accessory catalog on all three production variants.
