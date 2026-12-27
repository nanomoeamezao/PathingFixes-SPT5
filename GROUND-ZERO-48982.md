# Ground Zero navigation on SPT 5

On EFT 48982 the player reached the Kord gun and walked back on both Ground Zero variants. The new floor opened **26 clear routes to existing targets on each map**. All gains came from the extra entrance inside the building. One loose-loot approach from a regular spawn lost clearance on Sandbox_high. The net gains were 26 and 25 respectively.

**Trade-off.** Unity lost 14 target-reaching paths on Sandbox and 25 on Sandbox_high. The scanner already found a shut door on each one. The trials leave open what happens after those doors open.

## What the conversion changes

The shared Waypoints 1.9.0 file has 3,305 tiles, agent 0 and approximately 0.110 m cells. Sandbox and Sandbox_high both use agent `-1923039037` with 0.07 m cells, but their AI scenes reference different copies of `NavMesh-Global`. Six stock tile records differ, including the bottom of the stairs. Changing the agent ID alone would keep the wrong grid.

The [converter](tools/navmesh/sandbox.py) starts from the stock surface referenced by level 508 or 512. It keeps all 1,080 tile records and every stock polygon, including the sniper floor. It clips the connected Waypoints stairwell and upper floor at native tile boundaries. This adds 304 polygons across seven tiles, with one two-way connection to the original floor. Each variant uses its own stair entrance. The [offline tests](tools/navmesh/test_sandbox.py) check connectivity, retained geometry and separation from spawn positions and the conditional room goal.

The [Waypoints loader](https://github.com/nanomoeamezao/SPT-Waypoints/blob/navigation-comparison/Patches/WaypointPatch.cs) checks the build and file hash. The [runtime replacement](https://github.com/nanomoeamezao/SPT-Waypoints/blob/navigation-comparison/Components/RuntimeNavMeshReplacement.cs) requires the correct variant, native grid, single stock surface and identity transform. It checks three spawn points and a two-way stair route after registration. Failure restores the stock surface. Pathing Fixes still owns the conditional room floor.

## Matched routes

OpenAI Codex used EFT 1.3.5.48982 and SPT 5.0.0 (`6f2bddd`). The stock controls loaded the same new DLL with the original shared bundle and verified fallback. The converted runs used the corresponding generated file. Within each pair, the staged plugin manifests differed only in Ground Zero navigation bundles. Each raid used a fresh disposable profile copy, an isolated loopback server and a private desktop with software rendering. The [scanner and walker](testing/README.md) ran without bots. Populated runs used [SPT Raid Tools](https://github.com/nanomoeamezao/SPT-Raid-Tools) and a separate local observer.

Each scan queried both directions from two game spawns and an extra entrance at `(53.00, 23.44, 151.80)`. The [report](testing/report.py) pairs the target ID, type, origin, direction, state, eligibility, requirements and coordinates rounded to centimetres. The counts below exclude the moving player target, flare and secret-item exits, and any rechecks after door interaction. One location can have several target IDs. A complete Unity path can end short of the target. A clear route must also pass the scanner's obstacle and hazard checks.

The main comparison excludes the eight hand-picked control targets and the extra entrance as a destination. It retains all three origins. The two game spawns were at `(72.81, 14.18, 5.45)` and `(57.49, 23.47, 229.57)`.

| Variant | Check | Matched | Stock | Converted | Gained | Lost |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Sandbox | Unity PathComplete | 9,642 | 4,177 | 4,243 | 82 | 16 |
| Sandbox | Reached target | 9,642 | 3,791 | 3,824 | 47 | 14 |
| Sandbox | Clear | 9,642 | 1,425 | 1,451 | 26 | 0 |
| Sandbox_high | Unity PathComplete | 9,834 | 4,232 | 4,291 | 87 | 28 |
| Sandbox_high | Reached target | 9,834 | 3,861 | 3,884 | 48 | 25 |
| Sandbox_high | Clear | 9,834 | 1,469 | 1,494 | 26 | 1 |

- Each map gained 22 clear container approaches, two door queries and two Kord quest trigger queries. From the two ordinary game spawns alone, Sandbox stayed at 1,399 clear routes out of 6,428. Sandbox_high fell from 1,445 to 1,444 out of 6,556.
- The lost forward approach from the second spawn ended near loose loot at `(17.64, 24.27, 83.88)`. Both Unity searches completed. The stock path was 191.25 m. The 184.67 m converted path used a different approach point and crossed the shut door `door_Sandbox_Area_01_00007`. The item positions differed by about 0.1 mm. The comparison cannot isolate the cause.
- Clear spawn queries stayed at 592 of 2,796 on Sandbox and 612 of 2,868 on Sandbox_high. Clear door queries rose from 96 to 98 and 94 to 96 respectively, out of 834. On each variant 7 of 54 exit queries were clear on both setups. The locked room remained blocked. The entrance-to-roof path remained partial. The separate sniper exit probe stopped 1.11 m short on all four scans.
- Both maps lost ten target-reaching patrol queries and one door query. Sandbox also lost one container query and two spawn queries. Sandbox_high also lost two rush queries and twelve spawn queries. Each affected spawn appeared twice. All those spawn losses were reverse searches from underground towards the second game spawn, blocked by `door_Sandbox_Area_01_indoor_00002`. A partial path alone cannot identify a broken tile or prove a search limit.
- Including the extra targets gives 9,696 matched queries on Sandbox and 9,888 on Sandbox_high. Ten extra clear queries per variant came from the controls. Requiring identical target coordinates removes 24 queries on Sandbox and 36 on Sandbox_high. All clear gains remain, and the loose-loot loss drops out. Requiring identical sampled endpoints leaves 8,119 and 8,250 queries with zero clear changes. This last cut excludes the new floor where stock had no sample.

## Player walks

The walker staged the player at the Kord entrance or the return point before scoring each leg. Stock passed the hall both ways on both maps. It declined the remaining six legs on each before moving. The conversion passed all eight legs per map, with no teleport, rescue or removal during a scored walk. Distances below are measured metres, outward and back.

| Target | Sandbox | Sandbox_high |
| --- | ---: | ---: |
| Hall | 4.41 / 4.65 | 4.22 / 4.41 |
| First stair turn | 8.68 / 8.57 | 8.66 / 8.49 |
| Landing | 33.93 / 34.09 | 32.86 / 33.52 |
| Kord position | 56.52 / 58.01 | 56.08 / 57.59 |

## Populated raids

ORBIT 1.0.1, Pathing Fixes 1.0.1, Waypoints 1.9.0, SAIN 4.5.1, BigBrain 2.0.0 and Gravity 2.0.5 ran together. The final pairs requested six solo PMCs and 80 complete Raid Observer samples per raid. Gravity assigned spawns and equipment independently. The [SAIN verifier](https://github.com/nanomoeamezao/SPT-Raid-Tools/blob/main/observer/verify_sain.py) checked personality assignments and disposal.

Both stock controls verified fallback and lacked a path to the landing. The observer skipped bot placement on stock. Both conversions registered one replacement each, detached the original surface and passed the two-way route check.

The observer checked floor, hazards and clearance on the recorded landing route. It selected a single ORBIT-controlled PMC, blocked sleep, waited 12 seconds and placed it at the start before scoring. ORBIT chose the bot's steps towards a synthetic objective. The observer checked intermediate positions and required a grounded arrival within 1.5 m and 0.65 m of the expected height. It stopped scoring on an objective change, loss of control, teleport, rescue or a sudden position change.

| Converted map | Bot | Ascent | Descent | Checkpoints | Largest recorded downward step |
| --- | --- | ---: | ---: | ---: | ---: |
| Sandbox | USEC | 35.82 m | 34.44 m | 62/62 | 0.19 m |
| Sandbox_high | BEAR | 35.80 m | 35.02 m | 62/62 | 0.20 m |

Both bots returned awake and on the correct floor. The test establishes that a bot can climb and descend these stairs when assigned the landing. It does not show how often an unassisted bot will choose the objective or reach the gun.

For ordinary movement the observer summed distances between consecutive active, awake ORBIT samples taken about a second apart. It excluded the staged bot, rescued actors, jumps and steps over 8 m. The distances describe these raids only.

| Variant | Setup | Unstaged bots moving at least 3 m | Total awake distance |
| --- | --- | ---: | ---: |
| Sandbox | Stock | 4 of 6 | 434.1 m |
| Sandbox | Converted | 4 of 5 | 341.1 m |
| Sandbox_high | Stock | 6 of 6 | 475.8 m |
| Sandbox_high | Converted | 4 of 5 | 473.0 m |

The [registration probe](testing/driver/NavigationProbe.cs) recorded 126 stable door links, zero duplicates and zero registration conflicts throughout the eight final raids. The room package listed one gated room and left it closed at raid start. Each test profile retained its quest state, including the level-21 high variant.

The independent spawn probe sampled every SPT spawn within 1.25 m and queried it from the Kord entrance. Both providers found floor at 233 of 233 positions on Sandbox and 239 of 239 on Sandbox_high. The sets reached with a single complete path were identical within each pair, 118 and 121 respectively. Gravity separately checked 193 eligible points per variant. It reported zero missing, disconnected or low-clearance-only points and linked all 100 player starts. These checks cover different questions from the underground reverse paths above.

## Why the first conversion changed

- In a preliminary Sandbox trial a USEC climbed 37.83 m. ORBIT rejected the route after 28 return checkpoints. A separate downhill trial failed at the same spot. ORBIT's ledge check saw drops of 0.60 and 0.58 m near `(49.2, 23.94, 151.6)`. The physical landing was at 23.36 m. Moving the original stair edge to meet stock had stretched a detail triangle over the landing.
- The fix connects the two lowest stair samples across the flight. Comparing the generated surfaces before and after the fix found three changed detail triangles in tile (2, 8) per variant. The Sandbox mesh height at X 49.15, Z 151.60 went from 23.90 m to 23.46 m. The [regression test](tools/navmesh/test_sandbox.py) checks five positions on each flight. The final USEC walked through the previous refusal point.
- On the first Sandbox_high conversion two USECs switched objectives at the bottom. A third climbed all 31 checkpoints after a delayed start, then moved 1.20 m horizontally in one frame at the turn. The observer rejected the return. A separate 35.00 m descent passed. This single discontinuity has no confirmed cause.
- Earlier default-Gravity comparisons produced one squad per converted map and no eligible solo actor. In those 50-sample windows the converted groups went dormant early. Awake distance fell from 100.7 to 1.5 m on Sandbox and 290.5 to 6.9 m on Sandbox_high. The solo trials separate movement capability from that variation. One additional Sandbox run with the final geometry lost the selected bot to SAIN combat before placement and scored no descent.

## Limits

The final comparisons used one raid per setup, map and mode. They do not measure performance, natural objective selection, extraction success, room unlocking, repeated map transitions, Fika or other maps. The maps share the door integration with earlier builds. The tests covered registration and routes with doors in their observed states.

One stock client crashed in UnityPlayer at the menu before the map loaded. A clean retry completed. Earlier trials also logged a Reflex exception, weapon utility errors and an animation event error. The final eight successful raids had no client error entries. The runner excluded incomplete attempts and restored the disposable runtime after each test.

## Local build and rollback

Follow the [conversion steps](tools/navmesh/README.md#ground-zero-on-eft-48982) and [Waypoints build instructions](https://github.com/nanomoeamezao/SPT-Waypoints/blob/navigation-comparison/SPT5/README.md#ground-zero-on-eft-48982). Keep generated bundles, manifests and raw captures private. The test runner needs both manifests. Only the DLL and the two bundles go in the Waypoints plugin folder. Keep the existing Pathing Fixes DLL, rooms, fills and other maps.

| Tested file | SHA-256 |
| --- | --- |
| `DrakiaXYZ-Waypoints.dll` | `344aaee2c0a06ccb744a976c1dee199de01bb9b1639317e6802211313922f366` |
| `navmesh/sandbox-navmesh.bundle` | `4475d8b9d1033799b17e8109fcadac9e529cb2a5623d2c891d5e5c3e81cb2fdd` |
| `navmesh/sandbox_high-navmesh.bundle` | `f1fd6a1ffe9d59c91ea616bfb924e65f7681d8f88ac62d54907716ff3d619f85` |

To roll back, close the game, restore the original DLL and shared Sandbox file, then remove the separate high-level file. To use the new DLL with stock Ground Zero navigation, leave out both conversions.
