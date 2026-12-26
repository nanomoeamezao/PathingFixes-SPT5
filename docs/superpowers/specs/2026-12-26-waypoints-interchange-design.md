# Waypoints compatibility and targeted Interchange repairs

OpenAI Codex prepared this proposal for solo SPT 5.0.0, EFT 48982. The user selected approach B. The engineering choices below are proposed for review.

## What should improve

Keep useful new paths on Interchange while restoring routes that worked on the original map. Determine where the original Waypoints 1.9.0 data can safely serve SPT 5 bots. A map can keep its current provider if that gives better verified movement. Make candidate testing faster without weakening the evidence used to recommend a change.

The [previous comparison](https://github.com/nanomoeamezao/ORBIT-for-SPT-5/blob/5c3d6330b7d57f33917548c0e36ac6cb8a371afe/NAVIGATION-COMPARISON.md) used the repaired [Waypoints loader](https://github.com/nanomoeamezao/SPT-Waypoints/tree/591e83e4eaf3c8df2032bb39a0731a8c6b2cfdc6) and [Pathing Fixes](https://github.com/nanomoeamezao/PathingFixes-SPT5/tree/f1dce9b6d780ac906d930c012240fbbe43293e86). Use these revisions as the reference. Record the hashes of actual runtime inputs, including the original bundles, the current fill and its manifest.

## Approaches

| Option | Scope and tradeoff |
|---|---|
| A. Compatibility only | Check agent settings and compare existing providers. Quickest, but leaves the Interchange fill regression in place. |
| B. Targeted reconstruction, selected | Compare existing data, isolate the lost connections and combine compatible tiles. Preserves valid improvements if the losses can be separated. |
| C. New geometry | Rebuild from current scene colliders where existing geometry cannot work. Requires a separate decision on editor tooling, geometry and validation. Deferred. |

Budget roughly 5–9 hours for B, including trials, assuming the original data can be read and repacked. This is an estimate. A missing source or incompatible format can leave a diagnosis instead of a working replacement. Keep any result that needs C separate.

## Waypoints compatibility

The port detaches active default-agent surfaces. All tested 1.9.0 bundles reported agent 0. Seven direct-launch variants already registered a replacement. The other five registered different original agents.

| Variant | Observed original agent | Current provider with both repaired plugins |
|---|---:|---|
| Interchange | -334000983 | Pathing Fixes fill |
| Woods | -1923039037 | Pathing Fixes fill |
| Ground Zero, both variants | -1923039037 | Game |
| Customs | 1479372276 | Game |

Compare each map's live surface identity, asset, agent, orientation, bounds, local origin, horizontal tile grid, vertical layers, build settings and links. Compare radius, height, climb and slope to the actual bot agent. Check floor support and clearance against the current scene. Sharing an agent ID does not imply shared geometry. Keep both Ground Zero variants in the evidence even though they share a bundle.

Test a private converted copy only if geometry and traversal settings are compatible and the difference can be isolated to representation. Reject unknown or incompatible fields. Changing only an ID does not establish compatibility. Bind any trial to the map, game build, asset hashes and exact observed surface. Keep the existing default behavior outside those trials.

Allow only one active provider for the target surface. Preserve unrelated surfaces. Coordinate Waypoints registration and Pathing Fixes deferral for the observed agent. Verify replacement, removal of the targeted original, door links and clean teardown. Reject ambiguous matches. Restore the original on a failed reversible registration. If a swap already emptied the original data, abort that trial and start a fresh disposable client. Never claim in-place recovery in that case.

## Interchange repair

Use the [existing tile tools](../../../tools/navmesh/README.md) with locally supplied game data. The original painting pipeline is absent. Start with a round trip of untouched data through the candidate writer. Validate tile content, stock links, settings, height information, bounds and connectivity before using it. Compare the original surface, current fill and Waypoints map data. Use the original and the current fill as primary sources. Exclude incompatible sources from merging.

Reconstruct the original comparison using identical starts, target identities, direction, floor and access state. Preserve the two repeated surveys and the fill-disabled control. The priority cases are the 21 clear queries that became partial with the fill and returned when it was disabled. Track the wider 28 gains and 12 losses from disabling the fill separately. These sets overlap. They count directed queries, not independent places.

Protect the union of the 10 and 8 gains in the two stock comparisons and the 12 routes lost with the fill disabled. Deduplicate only identical directed requests and retain their control of origin. Replay every case against the current fill first. A route that cannot be matched or reproduced stays unresolved. Report it separately and withhold a general recommendation until it can be checked.

Locate where successful and failed routes diverge. Inspect changed polygons, boundary connections, heights and tile metadata around the breaks. Check both directions. Test a stock clone and compare the same path with and without the fill to separate serialization, path-search and door effects from geometric defects. A partial path by itself cannot identify a bad tile.

Restore the smallest failing tile groups from stock, including every relevant vertical layer. Preserve untouched tile bytes and existing links. Recheck adjacent boundaries, floor selection and reachability in both directions. Never join different storeys, bridge walls, bypass locks or add a teleport. If the stock clone also fails, diagnose the writer or loader before changing geometry. Reject a candidate that repairs a crossing by sacrificing other confirmed routes.

Generate a reproducible local recipe with input and output hashes, selected tiles and reasons, plus a verified fill manifest. Preserve independent stock and retained-fill probes. Report removed or moved samples explicitly. Keep original manifest validation intact. Generated maps, proprietary assets and raw captures stay private.

## Faster experiments

Use timing from driver, observer and game logs. Report cold startup, menu actions, map load, preparation through object pooling, final startup, scanning, travel and return separately. Eight empty Interchange runs took roughly 34 seconds from driver acceptance to raid request, including about 28 seconds of client startup. Matching finished in under 0.2 seconds. The game then took 83–104 seconds to start. An ordinary scan took another 35–44 seconds and exit took 28–29 seconds.

Screen geometry and replay saved evidence offline before launching. Reuse unchanged valid controls by exact input hash. Run a focused list of failed routes, known gains, reverse directions and nearby controls in one empty raid per candidate. Batch compatible walks using the existing request format. Keep state-changing interactions separate. Label focused results separately from full surveys.

Measure time saved against equivalent cold runs. The driver pauses for two seconds before entering the menu flow and 15 seconds after the menu is ready again. For screening only, test replacing these pauses with readiness checks for the menu, flushed observations, settled profile and teardown. Keep the existing behavior on missing evidence. The 10-second deployment settings do not explain the entire final startup interval. Measure that phase before attributing any delay to the countdown.

If repeats with identical inputs justify it, evaluate the [Raid Tools two-raid lifecycle](https://github.com/nanomoeamezao/SPT-Raid-Tools/tree/19f82e27b7b8c1290e8eff9e87b439da7b8ffc4e) for screening. Require clean world disposal, fresh surfaces and separate evidence for each raid. Stop reuse on any drift. Changing plugins or bundles always starts a fresh process. Retain the normal deployment timing, cleanup checks and cold launches for final verification. No edits to installed EFT binaries or system settings.

## Evidence and acceptance

- Keep upstream bundle pins and normal report checks intact. Use a separate candidate manifest for generated inputs with source hashes, expected providers, agent, alias, variant and output hashes. Reject swapped maps, stale builds, extra plugins, duplicate registrations, unexpected fallback or failed cleanup. Preserve the distinction between an intentional stock baseline and a failed replacement.
- Test malformed inputs, bad height or layer matches, one-way paths, disconnected boundaries, unsupported settings, failed registration and interrupted staging. The existing all-area scanner is a screening tool. Use agent-specific queries where supported and require actual bot travel for gameplay claims.
- Compare stock, the current fill, fill disabled and the candidate on the same requests. Repeat candidate gains and losses with matched controls. Require all 21 reproduced losses to recover, preserve the current fill's confirmed gains and reject any new repeatable loss. Report missing pairs separately. Unmatched priority cases leave the result provisional.
- Walk the approximately 213 m outdoor crossing through the recorded 132 intermediate checkpoints and repeat it. Check the reverse direction separately. Recheck the IDEA entrance for interaction range. Even stock missed that final check. Count interaction only after observing the required state change. Keep KIBA's wrong-floor problem separate.
- For each changed provider and map variant proposed for use, run a populated test with both plugins, ORBIT and updated SAIN. This includes both Ground Zero variants if both qualify. Verify actual bot travel on the changed route and clean disposal. A staged start is sufficient for a controlled traversal if all scored movement is continuous and unassisted. Label it separately from autonomous selection or squad behavior.
- Require a combat handoff on the same build and map variant before recommending the change. Track one bot yielding from ORBIT to SAIN combat and resuming its ORBIT objective. This may be a separate bot or raid from the traversal. An uneventful observation window leaves handoff unverified. Repeat affected controls and check the seven working replacements for regressions if shared loader behavior changes.
- Preserve access rules, quest state, hazards and the existing approach limit. Keep flare and secret-item exits excluded. Labyrinth, padlock behavior, new collider baking and live deployment are outside B.

## Delivery

Use the disposable profile and invisible Raid Tools runtime with one client and server pair, verified restoration and the existing session controls. Leave the regular installation unchanged. Publish verified source, tests, reproduction instructions and a sanitized per-map comparison on the user's fork branches. Credit upstream authors, Raid Tools, Raid Observer and OpenAI Codex. Keep reusable tooling separate from gameplay changes. No default branch changes or binary releases in this pass.

The builder chooses the local reader environment, diagnostic format, tile search order, batch size and exact fixtures. Keep dependencies project-local. Report any incompatible map or unresolved tradeoff with a tested fallback. If only a new bake can repair it, document the failing area and stop that branch of work at B.
