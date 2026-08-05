# ONE3D Runtime API — Discovered Function Inventory

**Status:** Reference — discovered ONE3D runtime API inventory; verify against a live run if the API surface is suspected to have changed since writing.

There is no vendored `one3d_functions.min.js` in this repo — the runtime API
lives only inside the live page bundle at the configured `config/config.json`
`url` (e.g. `marutisuzuki.com/arena/configurator/...`). This project never
reads that file statically; instead `discovery/one3d_inventory.py`
(`enumerate_api`) walks `window.ONE3D` (or its alias — `t`/`one3d`/`One3D`,
resolved by `validators/one3d_api_validator.py::detect_one3d_alias`) live, in
one JS round-trip, via `Object.getOwnPropertyNames` + a prototype walk. That
is the correct approach here, not a gap: the method surface is genuinely
**model/page-dependent** (a Panoramic Sunroof car exposes `PanoramicSunroof`,
`TailLamps_View`, `VentilatedSeats`, etc.; others don't), so a static file
would drift. Treat every list below as "observed live on these runs," not a
frozen contract — `discovery/one3d_inventory.py` must keep re-enumerating
per run, per model.

This doc consolidates real captures already sitting in `reports/*.json`
(`api_inventory.methods`) from runs on 2026-07-02, covering two vehicle
configs (225-262 methods each). Regenerate/extend it any time by reading the
`api_inventory` block of a fresh report.

## Update — verified against the real engine source (`one3d_funtions.min.js`)

A copy of the actual (lightly-formatted, not single-line-minified) `ONE3D`
engine source was made available outside the repo. Cross-checking it against
the live-captured inventories below confirms they agree — same method names,
same accessory surface — and reveals exact implementation semantics no
runtime enumeration can show:

- **`addAccessory(partId, opts)` / `addAccessorie(...)`** (the second is a
  thin alias forwarding to the first) returns a real `Promise`. It **rejects**
  `{status:1, message:...}` for: unknown part ID, part ID not present in
  `getAllAccessories()`, or a concurrent add already `loadingInProgress`. On
  success it does NOT resolve immediately — it resolves `{status:0,
  message:"Accessory Loaded"}` only inside the completion callback of
  `ONE3D.playFTF(...)`, i.e. only after the attach animation has actually
  finished playing, and only then does it call `_onAddAcc()` +
  `_updateAccList(mesh, Add)` (the call that mutates the list
  `getAddedAccList()` reads). So the promise resolution is already gated on
  the visual add completing — exactly the ground-truth signal the user's
  original note described ("if added and returned a promise with fulfilled
  then it is working").
- **`getAddedAccList()`** returns `addedAccessoriesList` directly — a flat
  array of **mesh-name strings** (e.g. `"COMMON_ACC_EX_SIDE_MOULDING..."`),
  NOT part IDs and NOT the display names shown in the accessories panel.
  Matching a DOM-clicked item to a list entry requires `getAccData()` →
  `jsonData.Accessories[partId].mesh` as the join.
- **`removeAccessory(partId)` is asymmetric with add**: it calls
  `_updateAccList(mesh, Remove)` **synchronously**, before the visual hide
  even starts — the actual `ONE3D.hideAccessoryList([mesh])` call is
  scheduled 500ms later inside a `setTimeout`. So for remove,
  `getAddedAccList()` no longer containing the mesh is NOT proof the item is
  visually gone yet; a remove cross-check needs either the same 500ms+
  settle wait accessories_page.py already sleeps, or to also watch
  `getAccessoriesAttachedToCam()` / a scene channel.
- **There's a whole conflict/dependency rules engine** (`conditionObject`,
  `cameraConditionObject`) that isn't exercised by either the current DOM
  validator or a naive `getAddedAccList()` check: adding certain seat-cover
  accessories must hide the default seat mesh (`hideDefaultSeat`); switching
  to certain accessory cameras must hide/show whole accessory groups
  (`cameraConditionObject`); "styling kit" accessories get their paint
  chosen by substring-matching a color keyword (`"blue"`/`"red"`/`"grey"`/
  `"black"`/etc.) out of the mesh name against the current background mode —
  an accessory whose mesh name doesn't contain a recognized color keyword
  silently gets no paint applied. Each of these is a distinct, real bug
  class beyond simple add/remove — worth a follow-up pass once the base
  cross-check exists.
- Confirms `one3d_prober.py`'s alias/inventory approach is correct: nothing
  here contradicts what live enumeration already found; it only adds the
  "why" behind the numbers.

## UI → mesh mapping (probed live on Invicto, 2026-07-15)

The join question ("which mesh does this DOM accessory card own?") was
resolved empirically against `nexaexperience.com/configurator/invicto`:

- **`getAccData()` is the engine's own join table**: on Invicto it holds 26
  entries keyed by Maruti part number (e.g. `990J0M59Z07-020`), each with
  `mesh`, `camera`, and `variant` (the trim codes the part applies to —
  `ALPHA_PLUS_7S`, `ZETA_PLUS_8S`, ...). `addAccessory(partId)` resolves
  through exactly this table.
- **No static DOM join exists**: a full attribute scan of the rendered
  accessory cards found ZERO occurrences of part IDs or mesh names in any
  DOM attribute (image URLs use slugified headings, not part numbers).
  Do not build anything that assumes a `data-id`/`data-part-number`.
- **The behavioral join is exact and confirmed end-to-end**: clicking Add on
  "EXHAUST GARNISH" made `getAddedAccList()` grow by exactly
  `ACC_EX_ACC_EXHAUST_GARNISH`, which reverse-maps through `getAccData()` to
  part `990J0M59ZMF-010`. The ADD-click set-difference of
  `getAddedAccList()` IS the mapping — `pages/accessories_page.py` now
  captures it per item (`scene_meshes`) and uses it as the deliberate-mesh
  exclusion for the REMOVE-flow conflict cross-check.
- The Invicto configurator uses the classic MSIL/NEXA accessory DOM
  (`.accessory-item`, `button.accessory-action`,
  `button.accessories__expand-icon`) behind the Customise tab.

## Accessories (the gap this doc exists to close)

The current accessory flow (`pages/accessories_page.py::validate_all`,
called from `plugins/validators/accessories.py`) is **DOM-only**: it clicks
`.accessory-action`, sleeps, and marks `add: True` the moment the click
doesn't throw and (for remove) the Add button reappears. It never calls into
`window.ONE3D` at all. These are the live methods that exist to close that
gap:

| Method | Shape | Use |
|---|---|---|
| `getAddedAccList` | getter, no args | **Ground truth** — list of accessories currently attached in the 3D scene. Call before and after a DOM add/remove click; the item's id/name must appear/disappear here, not just in the DOM. |
| `getAllActiveAccessories` | getter | Alternate/overlapping ground-truth getter, seen alongside `getAddedAccList` in every capture — worth cross-checking both agree. |
| `getAllAccessories` | getter | Full catalog (not just added) — useful for id/name resolution. |
| `addAccessory` / `addAccessorie` | action | Both spellings are real on-site (typo variant kept for compat) — either may be the one actually wired to a given button. |
| `removeAccessory` / `removeAccessorie` / `removeAccessories` / `removeAllAccessories` | action | Remove path(s). |
| `getAccessoriesAttachedToCam` / `getAccessoriesIDAttachedToCam` | getter | Camera-scoped accessory state — useful if `getAddedAccList` is ever absent on a given model. |
| `getAccessoryGroups` / `getAccData` | getter | Grouping/metadata, not membership — not a substitute for `getAddedAccList`. |
| `hideAccessory` / `showAccessory` / `hideAccessoryGroup` / `showAccessoryGroup` | action | Visibility toggle, distinct from add/remove — a hidden-but-still-added accessory would still show in `getAddedAccList`. |
| `hideAccessoryList` / `showAccessoryList` / `setAccessoryListVisibility` | action | UI panel visibility (the picker itself), not scene state. |
| `hideAddedAccessories` / `showAddedAccessories` | action | Bulk visibility for everything already added. |
| `setAccessoryVisibility` / `switchAccessory` / `switchAccessoryGroup` / `orderByAccessoryName` / `setAccessorieCamera` / `exitAccessoriesView` | action | Secondary controls, not needed for the add/remove ground-truth check. |

**Confirmed across every captured run that had accessories present**:
`getAddedAccList` is not a one-off — it showed up consistently in both
distinct vehicle configs sampled (2026-07-02 reports, 230- and 262-method
inventories), so it's safe to treat as a reliable, inventory-gated getter the
same way `one3d_prober.py::_find_getter` already treats `getVariantList` /
`getColorList` / `getCameraList` — never called unconditionally, only after
`inventory.has("getAddedAccList")`.

## Doors / Lights / Sunroof / ORVM / Wheel / Boot (already covered by the frozen validator)

`toggleDoors`/`isDoorOpen`, `toggleLights`/`isLightsOn`,
`toggleSunroof`/`isSunroofOpen`/`resetSunroof`/`tweenBetaForSunroof`,
`toggleORVM` (its `isonOpen` getter is documented-unreliable — see
`validators/one3d_api_validator.py::_check_orvm`), `toggleWheel`,
`toggleBootdoor`/`bootdoorOpen`/`bootdoorClose`/`isBootdoorOpen`/
`tweenThetaForBootdoor`, `blinklights`.

## Color / Paint

`getColorList`, `getColorData`, `changeColor`, `setPaint`, `setPaintMulti`.

## Variant

`getVariantList`, `getVariantData`, `getCurrentVariant`, `changeVariant`,
`getConfigVariantList`, `getDigitalVariantList`, `getOnlyVariantList`,
`getVariantListByName`.

## Camera / Views

`getCameraList`, `getCameraData`, `getCurrentCameraData`,
`getCurrentCameraView`, `setCamera`, `getCameraPosition`/`setCameraPosition`,
`getCameraRotation`/`setCameraRotation`,
`getCameraSphericalRotation`/`setCameraSphericalRotation`,
`getCameraZoom`/`setCameraZoom`, `getCameraFOV`/`setCameraFOV`,
`getCameraLookAt`/`setCameraLookAt`, `cameraOffset`, `camTweenTo`,
`tweenToCamera`, `tweenToCameraSpherical`, `fitToCam`,
`cameraAllowUserControl`, `cameraEnableZoom`, `setCameraRotationSpeed`,
`removecameratutorial`; view switches: `exteriorView`, `interiorView`,
`frontseatView`, `backseatView`, `lastseatView`, `visualizerView`,
`configuratorView`, `screen360View`.

## Environment / Background

`ChangeEnv`, `setEnvironment`, `nextEnvironment`, `getEnvList`,
`getBackgroundData`, `getBackgroundGroundColor`, `getBackgroundSkyColor`,
`setBackgroundColor`, `tweenBackgroundColor`, `getBgColor`,
`getdarkModeValue`.

## Button / UI visibility (native to ONE3D, not the site's own DOM buttons)

`showButton`/`hideButton`, `showButtonList`/`hideButtonList`,
`showAllButtons`/`hideAllButtons`, `showButtonsByType`/`hideButtonsByType`,
`showButtonsExterior`/`hideButtonsExterior`,
`showButtonsInterior`/`hideButtonsInterior`, `showButtonDebug`,
`disableAllButtons`/`enableAllButtons`, `buttonEventListener`,
`buttonHoverEvent`, `buttonHoverEventListener`, `buttonHoverOutEventListener`.

## Feature hotspots / animation / cinematic

FTF (feature-transform) playback: `playFTF`, `playFTFList`, `playFTFbyName`,
`playFTFbyNameList`, `playFTFbyNameSequence`, `getFTFFXList`,
`getFTFFXSettings`, `playFeatureTransform`.
Hotspots: `getFeatureExtHotspot`, `getFeatureIntHotspot`, `showFeature`,
`showFeaturePoint`, `closeFeature`, `closeFeatureView`, `viewFeatureHotspot`,
`onFeatureComplete`, `getFeatureCompleteEvent`, `setHotspot`,
`removeAllHotspot`, `sortHotspot`, `getHotspotEvent`.
Model animation: `setAnimation`, `setAnimationList`, `toggleAnimation`,
`toggleAnimationList`, `tweenAnimation`, `tweenAnimationList`,
`resetAnimationAction`, `playAnimationActionTo`, `positionModelAnimation`,
`rotationModelAnimation`, `loadAnimationModel`, `removeAnimationModel`,
`getAnimateList`, `getAnimationList`, `getModelAnimations`, `zoomAnimation`,
`zoomAnimation_stop`, `handAnimation`, `handAnimation_stop`.
Cinematic/tutorial: `startCinematic`, `exitCinematic`, `playIntroAnimation`,
`setIntroCameraStart`, `createTutorialUI`, `startTutorial`; timelines:
`timelinePlay`, `timelinePlayList`, `timelinePlayMovie`,
`timelinePlayReverse`, `timelineStopAll`, `timelineToggle`,
`playtimeline_features`, `playtimeline_features_reverse`; video:
`one3dVideoStart`/`one3dVideoEnd`, `one3dScneVideoStart`/`one3dScneVideoEnd`.

## Model-specific extras (seen on some configs, not others — never assume present)

`PanoramicSunroof`, `Projector_lamp`, `TailLamps_View`, `PlayAmbientLight`,
`PlayBossMode`, `PlayDigitalCluster`, `PlayKickToOpen`, `PlayTrailerMode`,
`SeatHighlight`, `Thigh_Extender`, `VentilatedSeats`, `airbag`,
`ambient_lamps`, `showGlow`, `showCubeReflection`, `showhighlightsMesh`,
`stopHighlightsMesh`, `refreshHighlightMeshRefs`,
`forceResetMicroInteraction`, `handleComponentSounds*`,
`collectSoundsFromSubClips`, `getSoundClip`, `toggleExternalGlb`,
`hideGlbObject`, `showBag`, `showBox`, `showBootSpace`, `closeBootSpace`,
`disabeFrameFreeze`/`enableFrameFreeze`/`refreshFrameFreeze`, `toggleMove`,
`setMove`, `tweenMove`, `toggleRotation`, `setRotation`, `tweenRotation`,
`loopRotationStart`/`loopRotationStop`, `setHorizontalLock`.

## Rendering / engine / device utility

`getScene`, `getRenderer`, `getRendererInfo`, `getModel`, `getGLTFLoader`,
`getGSAP`, `getGPUMemory`, `getPoolMaterialConfig`, `getPoolTextures`,
`getMeshIndexByName`, `getHpCanvasPosition`, `resizeHp`, `dispose`, `resize`,
`setSize`, `setRatio`, `getRatio`, `setAA`, `setAAMode`, `setSSRMode`,
`setSSRResolution`, `setTAADrawCount`, `setResetClearColor`,
`disableWindowResize`/`enableWindowResize`, `onResizeWindow`, `getDevice`,
`isMobile`, `handleDeviceOrientation`, `refitForMobileIfNeeded`,
`ExitMobilePortrait`, `fullscreen`, `fullscreenMode`, `one3d_fullscreen`,
`setExternalUpdate`, `setupView`, `start`, `stop`.

## Screenshot / export

`captureScreenshot`, `screenshot`, `screenshottoBase64`, `downloadImage`,
`CaptureExtIntShotWithResize`, `one3dCaptureExtIntShotWithResize`.

## Source captures consolidated here

- `reports/report_20260702_120026.json` — 262 methods
- `reports/report_20260702_111335.json` — 262 methods (same model)
- `reports/report_20260702_084659.json` — 230 methods (different model)
- `reports/report_20260702_110952.json` — 230 methods (same model as above)

Re-run discovery against any new URL and diff `api_inventory.methods` in the
resulting report against this doc to see what that model adds or lacks.
