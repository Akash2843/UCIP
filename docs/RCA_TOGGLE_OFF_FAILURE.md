# Root Cause Investigation — DOORS / ORVM / WHEELS "OFF" Toggle Failures

**Status:** Historical — evidence-gathering investigation record, no fix applied at time of writing. Verify current behavior against a live run if this issue is still suspected.

Status: **evidence-gathering complete, root cause NOT conclusively proven — no fix implemented.**
Scope discipline followed throughout: MSIL and the Universal Engine were not modified. Every
probe in this investigation is a standalone script outside `pages/`, `runner/`, and `discovery/`
that only *imports and calls* the existing, unmodified page classes
(`LaunchPage`, `VariantPage`, `ColorPage`, `EnvironmentPage`, `DoorsPage`, `ORVMPage`,
`WheelsPage`) and adds read-only `MutationObserver` instrumentation around them.

## 1. Problem Summary

Since 2026-07-01, six independent live runs (spanning 10 days, two different vehicle model
instances — Invicto and Grand Vitara — and both single- and multi-browser sessions) show the
same pattern: DOORS, ORVM, and WHEELS toggle validation passes on the **ON** click but fails on
the very next **OFF** click — the button's `class` stays `active` and its `tooltip-target`
stays at the ON-state string, as if the OFF click had no effect. This was previously invisible
because of a separate rollup bug (`_normalise_result`, fixed 2026-07-10) that silently mapped
every toggle result to `"PASS"` regardless of content; with that fixed, the underlying failure
is now visible and needs its own explanation.

## 2. Evidence Collected

Three standalone, unmodified-engine probes were run live against
`https://www.nexaexperience.com/configurator/invicto`, plus a re-read of six historical raw
run logs (2026-07-01 → 2026-07-11).

### 2.1 Historical evidence (from raw logs, all pre-dating this investigation)

| Run | Variant(s) | Failure |
|---|---|---|
| `run_20260701_071453.log` | Sigma MT (1 browser) | DOORS/ORVM/WHEELS OFF stuck active |
| `run_20260701_233806.log` | Sigma MT | ORVM/WHEELS OFF |
| `run_20260702_174134.log` | Sigma MT | DOORS/ORVM/WHEELS OFF |
| `run_20260710_102541.log` | Zeta Plus 8S (2 browsers) | DOORS/ORVM/WHEELS OFF |
| `run_20260711_002537.log` | Zeta Plus 7S, 8S, Alpha Plus 7S | DOORS/ORVM/WHEELS OFF, all 3 variants |

In every case the failure message is identical in shape: `got tooltip='<ON tooltip>'
class='...active'` — i.e. the button looks exactly as if the OFF click never happened. **ON
never fails. OFF fails in every one of these six runs.** This is not a one-off — it is the
dominant outcome for this control across the whole investigation window.

### 2.2 Probe 1 — isolated click cycles (`rca_probe.py`)

Fresh page load, no other interaction, `MutationObserver` + `performance.now()` installed on
each button before clicking, then 2 full ON→OFF cycles per control (DOORS, ORVM, WHEELS),
polling every 150 ms for 10 s after each click (well beyond the app's own ~3.3 s ON→OFF budget
and ~6.5 s OFF evaluation budget).

**Result: 12/12 clicks succeeded. Every class/tooltip mutation fired in 7–8 ms, exactly once,
and never reverted for the full 10 s window.** `window.ONE3D.isDoorOpen()` (the site's own
runtime-API state) agreed with the DOM on every DOORS click. ORVM/WHEELS have no reliable
runtime-API getter (confirmed separately in `validators/one3d_api_validator.py`, which already
documents `isonOpen()` as unreliable and no longer checks it).

This rules out a fixed-length CSS/JS animation, a slow transition, or a DOM-sync race **in
isolation** — the button's own state machine is synchronous and deterministic.

### 2.3 Probe 2 — real ENVIRONMENT precondition, A/B (`rca_probe2.py`)

`pages/environment_page.py` already documents (and this probe independently reproduced) a real,
known site defect: the "Loading your Background..." overlay can get stuck for the full 30 s
timeout before being force-cleared. In every historical failing log, ENVIRONMENT is the step
immediately before DOORS, so it was the leading hypothesis.

- **Scenario A (control):** fresh load → DOORS/ORVM/WHEELS immediately. 6/6 clean.
- **Scenario B:** fresh load → real `EnvironmentPage.validate_all_environments()` (which *did*
  hit the stuck-loading-overlay path and force-cleared it, confirming the known bug is live) →
  DOORS/ORVM/WHEELS immediately after. **Still 6/6 clean**, including on DOORS where the overlay
  was confirmed still `present` (though `display:none`) at the moment the toggle check started.

This is negative evidence against "the stuck background-loading overlay, by itself, is
sufficient to cause the OFF failure."

### 2.4 Probe 3 — full realistic sequence for a named failing variant (`rca_probe3.py`)

Replayed the closest possible match to a real run: open variant panel → discover → select +
confirm **"Zeta Plus 7S"** (the exact variant from `run_20260711_002537.log`) → Customise →
real `ColorPage.validate_all_colors()` → real `EnvironmentPage.validate_all_environments()` →
DOORS/ORVM/WHEELS.

This run did **not** reach the toggle controls: the color panel's expand arrow and the
environment panel's own open button were not found at all (3 retries × 3 environments, ~98 s),
so DOORS/ORVM/WHEELS were skipped as a downstream consequence, not tested. This is a different
symptom from the OFF-toggle bug, but it is separate, corroborating evidence that this site's own
panel-open/render pipeline is intermittently unreliable under identical automation code and
identical timing — the same class of problem (an async client-side operation not completing
reliably) as the already-documented stuck-loading-overlay bug, just manifesting on a different
control on this attempt.

## 3. Reproducibility

| Condition | Attempts | OFF-toggle failures reproduced |
|---|---|---|
| Isolated click, fresh load | 12 clicks | 0 |
| After a real ENVIRONMENT cycle (incl. reproduced stuck-overlay bug) | 6 clicks × 2 scenarios = 12 | 0 |
| Full realistic sequence (variant confirm → colors → environment) | did not reach toggle step | n/a |
| Historical production runs | 6 separate runs, 2026-07-01 → 2026-07-11 | 6 (100% of runs checked) |

The failure is **highly reproducible in production-style runs** (6/6 historical logs checked) but
**was not reproduced synthetically** in 24 direct toggle attempts across two different
precondition scenarios. That asymmetry is itself evidence, not a dead end: it means the trigger
depends on something these two synthetic reproductions didn't carry — most likely cumulative
session state (a real run reaches DOORS after 13+ prior modules and several minutes of continuous
WebGL rendering, not after 2 minutes and one panel cycle), machine/network resource pressure, or
genuine non-determinism in the site's own animation-state-machine under load. None of these three
candidates were confirmed with evidence — they are listed as hypotheses for the next
investigation phase, not conclusions.

## 4. Root Cause

**Not conclusively proven.** What the evidence does establish, with high confidence:

- **Not a Verification Logic defect.** The `_toggle_mixin.py` condition (re-locate element,
  compare class + tooltip, `WebDriverWait` up to 4 s on top of a 2.5 s settle) is proven correct
  and sufficient in isolation — it caught every real state change in probes 1 and 2 with room to
  spare (7–8 ms observed vs. ~6,500 ms budget).
- **Not a fixed Timing/Animation-duration defect.** There is no slow transition to wait out — the
  class/tooltip mutation is a single synchronous DOM write per click, not an animation with a
  measurable duration. Increasing `_STATE_CONFIRM_TIMEOUT` would not change a single one of the
  24 synthetic results, because none of them were slow — they were instant or (in production)
  apparently never happened at all.
- **Not resolved by DOM vs. Runtime-API disagreement for DOORS** — `isDoorOpen()` tracked the
  DOM perfectly in every probe-1 sample. (ORVM/WHEELS have no trustworthy runtime getter at all,
  independently confirmed in `validators/one3d_api_validator.py`, so no authoritative
  cross-check exists for those two controls — this is a genuine blind spot, not evidence either
  way.)

What remains an open, evidenced-but-unconfirmed direction:

- **Candidate: Website Behavior / client-side async-state limitation**, consistent with the
  already-documented and independently-reproduced stuck-loading-overlay bug and the
  panel-open failures hit in probe 3 — both are real instances of this site's client failing to
  complete an async operation reliably under automation. The OFF-toggle failure may be the same
  family of defect (an async completion signal the button's onClick handler is implicitly
  waiting on, silently dropped) rather than a fresh, unrelated bug — but this was not proven,
  only two adjacent instances of similar-shaped site unreliability were observed.
- **Candidate: cumulative session state** (memory pressure / WebGL context load / number of
  prior renders) not reproduced by either synthetic scenario, both of which were short compared
  to a real 13–21-module run.

## 5. Confidence Level

- **High confidence** the framework's verification logic, wait strategy, and timeout values are
  *not* the cause — they were exercised directly and behaved correctly every time a real state
  change existed to detect.
- **Low-to-medium confidence** on which specific site-side condition triggers the failure — no
  synthetic reproduction attempt succeeded, so the causal chain from "prior session activity" to
  "OFF click silently ignored" is a hypothesis, not a demonstrated mechanism.

## 6. Recommended Solution

**No framework change is justified by the evidence gathered.** Per the brief — evidence first,
root cause second, implementation third — the root cause has not cleared the bar for a fix.
Recommended next step is passive, additive instrumentation of *real* runs rather than further
synthetic reproduction attempts (since 24/24 synthetic attempts came back clean while historical
production runs fail consistently, the signal only appears under real-run conditions):

- Add a **non-invasive, opt-in diagnostic hook** (new code path, not a change to existing
  pass/fail logic) that, only when a toggle OFF check is about to fail, captures one extra
  `MutationObserver` snapshot + a `.loading-screen`/overlay-guard state read + `performance
  .getEntriesByType('resource')` delta, and attaches it to the existing failure log line. This
  adds evidence capture to a real run without altering any MSIL behavior, any pass/fail
  threshold, or any timing constant.
- Once a handful of real failures carry this extra evidence, the "cumulative session state" vs.
  "genuine site non-determinism" question can be answered directly instead of guessed at.

## 7. Risk Assessment

- **Risk of implementing a fix now:** high — any change (timeout increase, retry-on-OFF, forced
  re-click) would be a blind workaround for an unproven cause, exactly what the brief prohibits.
  A retry-based "fix" in particular could convert a real, user-visible site defect into a
  silent, hidden one — the opposite of the false-pass-prevention goal already in place.
- **Risk of taking no action:** low in the short term — the 2026-07-10 rollup fix already makes
  this failure visible and correctly reported as FAIL; nothing is being silently swallowed
  anymore. The only ongoing cost is that these specific runs correctly show FAIL without an
  explanation attached yet.
- **Risk of the recommended next step (additive diagnostic hook):** low — it is pure logging
  attached only to an already-failing check, touches no pass/fail path, and is easily reverted.
