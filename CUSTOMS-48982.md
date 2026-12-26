# Customs navigation on SPT 5

On EFT 48982, a locally built Customs mesh gave the scanner **12 more clear routes across 8,700 matched queries**. Fifteen queries gained clearance and three lost it. Unity reported 117 more complete paths, but many still ran into obstacles. The player walked six test legs successfully. Neither controlled ORBIT bot finished the round trip.

Use the [converted bundle and matching Waypoints loader](#try-the-conversion) to test this trade-off. The original Waypoints 1.9.0 bundle leaves Customs on the game's mesh. **Mazuto upstairs remains inaccessible** with the conversion.

## What changed

Customs (`bigmap`) uses agent `1479372276` on `NavMesh-Main_Customs`. The original Waypoints bundle uses agent `0`. The build settings otherwise match, but the original bundle has 3,396 tile records and the game has 989. Changing the ID alone would leave gaps at spawns and mismatched tile boundaries.

The [generator](tools/navmesh/customs.py) starts with the game's surface and replaces **308 tiles** using polygons from the largest connected Waypoints region. It keeps **681 stock tiles**, including those around spawns, conditional rooms, exits, Mazuto and known trouble spots. It also keeps the original tile wherever the replacement would lose at least 10 m² of connected floor.

Two failed trials shaped that choice.

| Trial | What happened | Decision |
|---|---|---|
| Replace 473 tiles | Gravity lost two spawn positions. Low-clearance exclusions rose from four to nine. | Protect spawn areas, including isolated sniper positions. |
| Include the Mazuto stairs and landing | Unity found paths both ways and the player walked them. A BEAR and a USEC fell while climbing. The USEC dropped 3.71 m in one frame. | Keep stock tiles at Mazuto. The final walker rejected the upstairs route before moving. |

The [Waypoints loader](https://github.com/nanomoeamezao/SPT-Waypoints/blob/dee0ba571f87f3c38b28c40b6b36b30607e882b0/Patches/WaypointPatch.cs) checks the bundle hash. The [runtime replacement](https://github.com/nanomoeamezao/SPT-Waypoints/blob/dee0ba571f87f3c38b28c40b6b36b30607e882b0/Components/RuntimeNavMeshReplacement.cs) checks the original surface, samples three vulnerable spawn positions and calculates paths both ways between two eastern spawns. If the route checks fail, it restores the original surface. Pathing Fixes still manages conditional room floors.

## What the scanner measured

OpenAI Codex compared two isolated solo raids on SPT 5.0.0, EFT 48982. The earlier raid used the game's Customs mesh. The later one used the conversion. Both loaded ORBIT, Pathing Fixes, Waypoints and SAIN. The plugin and scanner builds differed between raids, so the comparison cannot isolate the effect of geometry alone.

The scans shared 2,175 target IDs, two eastern spawn positions and two directions. We matched target ID, state, origin and direction before door interactions and excluded the randomly positioned player target. Both scans used the same origins near `(569.05, 1.46, -54.53)` and `(654.80, 1.12, -164.44)`. One physical location can have multiple target IDs, so these counts cannot predict a map-wide bot success rate.

| Check on the same 8,700 queries | Stock | Converted | Gained | Lost | Net |
|---|---:|---:|---:|---:|---:|
| Unity returned `PathComplete` | 737 | 854 | 118 | 1 | +117 |
| Path reached the target itself | 701 | 815 | 115 | 1 | +114 |
| Scanner found a clear route | 245 | 257 | 15 | 3 | +12 |

Unity can finish a path at an approach point short of the target. The [scanner](testing/Scanner/Paths.cs) also checks the endpoint, obstacles and hazards. A clear result still requires a movement test before claiming a bot can use the route.

**How much did small position changes matter?** For 64 target IDs the recorded target coordinates differed by less than 9 mm between scans. Restricting the comparison to the 8,444 queries with identical target coordinates left 235 clear routes on stock and 245 on the conversion. Thirteen gained clearance and three lost it.

The 15 newly clear queries covered eight patrol routes, four spawn routes, two container approaches and one switch. Nine were in the reverse direction, from target back to spawn. All three losses were forward approaches that Unity still marked complete.

| Lost approach | What stopped the scanner |
|---|---|
| Pump Station door from one spawn | The route met the shut Mazuto door `door_custom_mazuto_00006`. |
| Patrol point `(659.25, 5.67, 50.25)` from both spawns | Both routes hit the terrain collider `Slice_3_3`. |

The single lost Unity path was a different query. The stock route already hit terrain.

## What moved in game

The [walker](testing/Scanner/Walk.cs) took the player from the eastern spawn to the bank, slope and road, then back from each. All six legs finished without a recorded teleport or rescue. The separate Mazuto landing check found no safe route.

Two populated raids used ORBIT 1.0.1, Pathing Fixes 1.0.1, Waypoints 1.9.0, SAIN 4.5.1, BigBrain 2.0.0, Gravity 2.0.5 and Satellite 2.0.0. Both passed the same 95 path queries. The controlled movement trials asked a solo PMC to follow an east-bank objective.

| Raid | Bots observed | Result after placement |
|---|---|---|
| First | 14 SAIN, 2 vanilla | A BEAR crossed the tile boundary and walked 31.22 m. The objective failed after 19 of 20 checkpoints. The test required arrival within 0.4 m, tighter than ORBIT's usual 1.5 m. |
| Repeat | 12 SAIN, 2 vanilla | With a 1.5 m radius, a USEC walked 12.11 m and switched objectives after 8 of 20 checkpoints. |

Outside the staged objective, position samples showed an awake USEC crossing from stock tiles onto converted tiles and back. Knight, Big Pipe and Birdeye moved on converted tiles. These observations exclude initial placement. They establish that bots used parts of the replacement, while controlled arrival and return remain unverified.

In both raids the [registration probe](testing/driver/NavigationProbe.cs) recorded the expected agent, an inactive original handle and 215 door links with no duplicates or registration conflicts. Gravity checked 277 points with zero missing and zero disconnected. The same four low-clearance exclusions occurred on stock. All 71 player starts passed.

## Test scope and build identity

The trials used [SPT Raid Tools](https://github.com/nanomoeamezao/SPT-Raid-Tools), a disposable profile and software rendering. The populated runs used the installed bot mod binaries plus the candidate Waypoints files and test instrumentation. The test environment omitted unrelated UI mods and did not reproduce every live setting. The two populated runs used the following files.

| File | SHA-256 |
|---|---|
| `bigmap-navmesh.bundle` | `BF1F07535573F558043B0219D6114EE3E631192338AEC763E672E01041A74968` |
| `DrakiaXYZ-Waypoints.dll` | `789AA39AB04F727C83C124B20CA37F0EBC9F98A2251D4D042F9B71821DAFF18E` |
| `PathingFixes.dll` | `C4E9396B7731A64F7CD3BF1471ECE63A9192E76768B8CF0932B6BF4855D6DACE` |
| `ORBIT.dll` | `58267CD826823352E8FD6522F2E6F48872746D61425BC5D10B80B2C5F79C5745` |

The populated raids predate the [later Pathing Fixes build](https://github.com/nanomoeamezao/PathingFixes-SPT5/commit/0b68df73273ba97ea79f5a1e93b4475c5a9e6cb5). Its 26 offline navmesh tests and 63 reporting tests passed. The raid results above apply to the binaries listed here. The loader pins only the Customs bundle hash.

The client logged a Reflex exception on both meshes and a Partisan karma lookup error in both populated raids. The repeat also logged compass collider and ADAR weapon errors. Their connection to the conversion is unknown. These trials did not cover a live profile, long sessions, event props or other maps with this DLL.

## Try the conversion

1. Close the client and server. Back up the Waypoints DLL and original Customs bundle outside the plugin directory. Follow the [SPT 5 Waypoints build instructions](https://github.com/nanomoeamezao/SPT-Waypoints/blob/dee0ba571f87f3c38b28c40b6b36b30607e882b0/SPT5/README.md).
2. [Generate the Customs bundle locally](tools/navmesh/README.md#customs-on-eft-48982) from EFT 48982 and the original Waypoints 1.9.0 input. Check its SHA-256 against the table above. Keep the generated manifest with the test files.
3. Under `BepInEx/plugins/DrakiaXYZ-Waypoints`, install the matching SPT 5 DLL and replace only `navmesh/bigmap-navmesh.bundle`. Leave `EnableCustomNavmesh` enabled. Keep the standard Pathing Fixes room package. Do not add the experimental `bigmap-mazuto.bundle`.

To roll back, close the game and restore both backed-up files. An absent or original Customs bundle leaves the stock mesh active with this loader.
