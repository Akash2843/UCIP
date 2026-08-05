"""
engines/functional_outcome/oracles/accessory_conflict_crosscheck.py —
behavioral discovery of accessory conflict/dependency rules an engine
enforces internally (e.g. the real ONE3D source's conditionObject /
cameraConditionObject: adding one accessory silently hides another),
WITHOUT ever reading or assuming those rules directly.

Why behavioral, not rule-extraction: those rule tables are private, static
data on an internal accessories-controller class — never exposed on
window.ONE3D, never part of the public surface discovery/one3d_inventory.py
can enumerate, and specific to one manufacturer's bundle (mesh names like
Z_RED_CIRCUIT_ACC_SEAT). Parsing/hardcoding them would be exactly the
"manufacturer-specific assumption in a universal layer" this project's audit
forbids (tests/regression/test_manufacturer_ratchet.py) — and would break
silently the moment a different vehicle/channel's bundle uses different
names, as already proven live (NEXA Invicto vs ARENA S-Presso expose
different capability profiles from the same engine). Instead: never assume
WHICH accessories conflict — observe THAT a conflict fired, purely from
getAddedAccList() before/after an action.

Detects two independent defect directions from one before/after mesh-list
pair plus one before/after DOM-"added"-count pair:
  * SCENE_RETAINS_STALE_MESH — DOM's added-count dropped by MORE than the
    engine's own list did: the UI claims more was removed than
    getAddedAccList() confirms, so a conflicting accessory may still be
    rendered in the 3D scene despite the UI showing it as gone. (The
    scenario this oracle was asked to catch.)
  * GHOST_UI_STATE — the opposite: the engine's list dropped by MORE than
    DOM's added-count did — a UI element still claims an accessory is
    active that the scene no longer holds.
Both are reported as findings, never silently dropped — CLAUDE.md's "never
silently skip an interactive component" applies just as much to a
discovered rule as to a discovered button.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Set, Union

CONFLICT_FIRED = "conflict_fired"                    # observed, DOM agrees — not a defect
SCENE_RETAINS_STALE_MESH = "scene_retains_stale_mesh"  # defect: UI updated, scene didn't
GHOST_UI_STATE = "ghost_ui_state"                      # defect: scene updated, UI didn't

# Appearance kinds (the symmetric REMOVE-side check — the engine's own
# remove flow can re-add/un-hide meshes, e.g. restoring a factory default
# after a seat-cover accessory is removed):
DEFAULT_RESTORED = "default_restored"        # unknown-to-catalog mesh returned — expected shape
APPEARANCE_OBSERVED = "appearance_observed"  # catalog mesh returned, DOM agrees/uncorroborated
GHOST_APPEARANCE = "ghost_appearance"        # defect: catalog mesh in scene, UI denies it


@dataclass
class ConflictFinding:
    kind: str
    vanished_from_scene: List[str] = field(default_factory=list)
    appeared_in_scene: List[str] = field(default_factory=list)
    scene_added_before: int = 0
    scene_added_after: int = 0
    dom_added_before: Optional[int] = None
    dom_added_after: Optional[int] = None
    detail: str = ""

    @property
    def is_defect(self) -> bool:
        return self.kind in (SCENE_RETAINS_STALE_MESH, GHOST_UI_STATE, GHOST_APPEARANCE)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "is_defect": self.is_defect,
            "vanished_from_scene": self.vanished_from_scene,
            "appeared_in_scene": self.appeared_in_scene,
            "scene_added_before": self.scene_added_before,
            "scene_added_after": self.scene_added_after,
            "dom_added_before": self.dom_added_before,
            "dom_added_after": self.dom_added_after,
            "detail": self.detail,
        }


def detect_conflict(
    scene_before: Optional[List[str]],
    scene_after: Optional[List[str]],
    triggering_mesh: Union[str, Iterable[str], None] = None,
) -> Optional[ConflictFinding]:
    """Pure behavioral detection: did anything besides the mesh we
    deliberately acted on change in the scene's added-accessory list?

    Returns None when either capture is unavailable (never guessed — an
    unreadable scene state is not evidence of anything) or when nothing
    besides the expected action happened (the ordinary, non-conflict case
    — most add/remove actions never trigger a rule, and that must stay
    silent, not reported as a non-finding).

    `triggering_mesh`, when known, is excluded from "vanished" — a
    deliberate remove of that exact mesh is not a side effect. Accepts a
    single mesh name or an iterable of them: one UI accessory can attach
    MULTIPLE meshes (the engine's own add flow appends a merged companion
    mesh for some parts), and all of them are deliberate on that item's
    remove. Safe to leave as None for an ADD action (nothing we just
    added should ever be in the "vanished" set anyway, since vanished is
    computed from before minus after).
    """
    if scene_before is None or scene_after is None:
        return None

    before_set: Set[str] = set(scene_before)
    after_set: Set[str] = set(scene_after)

    vanished = before_set - after_set
    if triggering_mesh:
        if isinstance(triggering_mesh, str):
            vanished.discard(triggering_mesh)
        else:
            vanished -= set(triggering_mesh)
    appeared = after_set - before_set

    if not vanished:
        return None

    return ConflictFinding(
        kind=CONFLICT_FIRED,
        vanished_from_scene=sorted(vanished),
        appeared_in_scene=sorted(appeared),
        scene_added_before=len(before_set),
        scene_added_after=len(after_set),
        detail=f"{len(vanished)} accessorie(s) silently left the scene as a "
               f"side effect of this action: {sorted(vanished)}",
    )


def check_dom_scene_agreement(
    finding: ConflictFinding,
    dom_added_before: int,
    dom_added_after: int,
) -> ConflictFinding:
    """Given a conflict already detected (the scene's list changed by more
    than the deliberate action alone), does the DOM's own "added" count
    agree with the scene's? Mutates and returns `finding` — a verdict is
    only ever asserted from a comparison of both sides' evidence, never
    from either alone."""
    finding.dom_added_before = dom_added_before
    finding.dom_added_after = dom_added_after

    scene_delta = finding.scene_added_after - finding.scene_added_before
    dom_delta = dom_added_after - dom_added_before

    if dom_delta < scene_delta:
        finding.kind = SCENE_RETAINS_STALE_MESH
        finding.detail = (
            f"DOM 'added' count changed by {dom_delta} but getAddedAccList() "
            f"only changed by {scene_delta} — the 3D scene may still be "
            "rendering an accessory the UI no longer shows as added"
        )
    elif dom_delta > scene_delta:
        finding.kind = GHOST_UI_STATE
        finding.detail = (
            f"getAddedAccList() changed by {scene_delta} but the DOM "
            f"'added' count only changed by {dom_delta} — the UI may "
            "still show an accessory as added that the 3D scene no "
            "longer holds"
        )
    # else: deltas agree — leave kind as CONFLICT_FIRED (a real business
    # rule fired and both sides moved in lockstep — not a defect).
    return finding


def corroborate_scene_absence(
    dom_before: Optional[int], dom_after: Optional[int],
) -> Optional[bool]:
    """Given a scene-list check (_scene_grew/_scene_shrank on
    getAddedAccList()) that already read False — no growth/shrink observed
    — does the DOM's OWN added-count independently agree something should
    have changed?

    True: the DOM count moved while the scene list didn't — a genuine,
    corroborated mismatch (two independent signals disagree; safe to treat
    as a confirmed defect). False: the DOM ALSO shows no change — both
    signals agree nothing has happened yet, which is at least as consistent
    with a still-resolving async attach animation (addAccessory() only
    mutates getAddedAccList() inside ONE3D's playFTF completion callback —
    see docs/ONE3D_API_INVENTORY.md) as with a real defect, so this alone
    must never be escalated to confirmed-defect confidence. None when
    either DOM count is unavailable — never guessed either way.
    """
    if dom_before is None or dom_after is None:
        return None
    return dom_after != dom_before


def check_appearances(
    scene_before: Optional[List[str]],
    scene_after: Optional[List[str]],
    triggering_mesh: Union[str, Iterable[str], None] = None,
    known_catalog_meshes: Optional[Set[str]] = None,
    ui_added_count: Optional[int] = None,
) -> List[ConflictFinding]:
    """Symmetric REMOVE-side check: did meshes APPEAR in the scene as a
    side effect of a removal? The engine's own remove flow legitimately
    re-adds meshes (restoring a factory default hidden while an accessory
    was fitted), so an appearance alone is never a defect — classification
    needs two further evidence channels:

      * `known_catalog_meshes` — the union of behaviorally-mapped meshes
        (each item's ADD-click set-difference) seen so far this run. A
        factory-default mesh is never in the accessory catalog, so an
        appearing mesh NOT in this set is the expected restoration shape
        (DEFAULT_RESTORED, informational). Incomplete knowledge degrades
        safely: an unmapped catalog mesh classifies as DEFAULT_RESTORED
        (under-flagging), never as a fabricated defect.
      * `ui_added_count` — how many items the UI newly shows as added, net
        of the deliberate action (caller computes it; it knows what it
        deliberately removed). A KNOWN catalog mesh appearing while the UI
        added nothing means the 3D scene holds an accessory the UI denies
        — GHOST_APPEARANCE, a defect. If the UI moved too, or the count is
        unavailable, the appearance is observed but never confirmed as a
        defect from scene evidence alone (APPEARANCE_OBSERVED).

    Returns at most two findings (one per classification group present);
    empty list when captures are unreadable or nothing unexpected
    appeared. Never raises.
    """
    try:
        if scene_before is None or scene_after is None:
            return []

        appeared: Set[str] = set(scene_after) - set(scene_before)
        if triggering_mesh:
            if isinstance(triggering_mesh, str):
                appeared.discard(triggering_mesh)
            else:
                appeared -= set(triggering_mesh)
        if not appeared:
            return []

        known = set(known_catalog_meshes or set())
        catalog_hits = sorted(appeared & known)
        unknown_hits = sorted(appeared - known)

        findings: List[ConflictFinding] = []

        if unknown_hits:
            findings.append(ConflictFinding(
                kind=DEFAULT_RESTORED,
                appeared_in_scene=unknown_hits,
                scene_added_before=len(set(scene_before)),
                scene_added_after=len(set(scene_after)),
                detail=(f"{len(unknown_hits)} non-catalog mesh(es) returned to the "
                        f"scene on removal: {unknown_hits} — consistent with the "
                        "engine restoring factory defaults (expected business logic)"),
            ))

        if catalog_hits:
            if ui_added_count is not None and ui_added_count <= 0:
                kind = GHOST_APPEARANCE
                detail = (f"catalog accessory mesh(es) {catalog_hits} appeared in the "
                          "3D scene on removal while the UI shows nothing newly "
                          "added — the scene holds an accessory the UI denies")
            elif ui_added_count is None:
                kind = APPEARANCE_OBSERVED
                detail = (f"catalog accessory mesh(es) {catalog_hits} appeared on "
                          "removal; no UI added-count available to corroborate — "
                          "observed, not asserted as a defect")
            else:
                kind = APPEARANCE_OBSERVED
                detail = (f"catalog accessory mesh(es) {catalog_hits} appeared on "
                          f"removal and the UI newly shows {ui_added_count} item(s) "
                          "as added — both sides moved (rule fired, not a defect)")
            findings.append(ConflictFinding(
                kind=kind,
                appeared_in_scene=catalog_hits,
                scene_added_before=len(set(scene_before)),
                scene_added_after=len(set(scene_after)),
                detail=detail,
            ))

        return findings
    except Exception:
        return []
