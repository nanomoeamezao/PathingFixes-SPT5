# Navmesh tools

Offline navmesh tools behind Pathing Fixes' navmesh fills (`tools/navpaint`) and room floors (`tools/rooms`):
read the map's 1.3.5 colliders, rebake the navmesh in Unity, merge the rebake with the stock navmesh tile by tile,
and read or strip Detour tiles inside Unity `NavMeshData`.

## Needs
- `SPT_ROOT`: the SPT 5.0 game folder.
- `NAVPILOT_WORK`: a work folder (a Unity project `NavPilot` is created in it on the first bake).
- `PYTHON`: Python with UnityPy 1.25+ and numpy. `UNITY`: the Unity 2022.3 editor executable.

## Check an existing navigation surface

The [compatibility reader](compatibility.py) works offline without an editor. Use the same game files as the saved [navigation survey](../../testing/README.md#comparing-navigation-providers). OpenAI Codex tested these checks with UnityPy 1.25.2 and NumPy on EFT 48982. Keep the environment and output in an ignored work folder.

Run this example from the repository root in PowerShell. Set `$attempt` to a single saved Waypoints attempt directory for Interchange, containing its status and navigation observation.

```powershell
python -B tools/navmesh/compatibility.py --game-data "$env:SPT_ROOT\EscapeFromTarkov_Data" --run $attempt --surface NavMesh-Road --candidate "$env:WAYPOINTS_NAVMESH\interchange-navmesh.bundle"
```

Check the stock issues, staged candidate match, comparison reasons and group counts. A successful command can report an ineligible asset. The reader checks the named surface against its AI scene reference and backing asset. Run the two Woods surfaces separately. Use the corresponding run for each Ground Zero variant, when checking the original shared Waypoints bundle. The local conversions below use separate files.

Use `--origin` only with independent provenance for the candidate. The JSON must identify the map, scene, surface, build and SHA-256 of those exact bytes. Copying these values from a proposed destination cannot establish the source build. Unknown provenance blocks eligibility. Matching serialized edges also needs a runtime check of link direction, clearance and movement.

## Ground Zero on EFT 48982

[The converter](sandbox.py) needs the installed EFT 48982 data, SPT 5 location databases, the existing room list and the original Waypoints 1.9.0 `sandbox-navmesh.bundle`. Set `WAYPOINTS_NAVMESH` to the original bundle directory if the game folder already contains a conversion. Use UnityPy 1.25.2 and a fresh output directory. The generator refuses to overwrite a bundle or its manifest.

```powershell
New-Item -ItemType Directory testing/work/ground-zero-output
python -B tools/navmesh/sandbox.py "$env:SPT_ROOT" testing/work/ground-zero-output
python -B -m unittest discover -s tools/navmesh -p 'test_sandbox.py'
```

Each scene uses agent -1923039037 with 0.07 m cells. The converter follows the surface reference in level 508 or 512, checks the backing asset and keeps that scene's 1,080 native tile records. It isolates 252 Waypoints polygons at the Kord stairs and upper floor. Clipping them to the native 17.92 m grid produces 304 additions across seven tiles. The stair flights keep their detail heights. At the bottom three triangles join the two lowest samples across the width of the stairs. This keeps the slope from extending onto the flat landing. The foot joins one native edge, which differs between the two variants. The converter rebuilds the affected spatial indexes. The original stock polygons remain in place, including the sniper floor. The conditional room and eastern transit area stay outside the addition.

The tested bundles are available in the [matching Waypoints repository](https://github.com/nanomoeamezao/SPT-Waypoints/tree/master/navmesh). Its loader checks the bundle per scene. The private runner also checks its adjacent manifest. See the [trial results](../../GROUND-ZERO-48982.md) for what the checks cover.

## Customs on EFT 48982

Customs uses `bigmap`. Its 989-tile stock surface uses agent 1479372276. The original Waypoints 1.9.0 bundle uses agent 0 and 3,396 tiles. The SPT 5 port cannot register that file on Customs. Read the [Customs trial results and limitations](../../CUSTOMS-48982.md) before choosing the conversion.

### Waypoints replacement

[customs.py](customs.py) builds a local Waypoints bundle with the stock agent and build settings. It uses 308 tiles from the largest connected Waypoints area and keeps 681 stock tiles. It checks the hashes of both source meshes, the SPT 5 Customs location database and the Pathing Fixes room list. No Unity editor is needed.

The generator keeps stock tiles around every spawn, including detached sniper positions. It reserves a 10 m margin around PMC starts and 1.25 m elsewhere. The protected tiles also cover conditional rooms, exits, targets lost in the offline comparison, terrain obstructions and Mazuto. Other tiles keep their stock geometry when the Waypoints main component loses at least 10 m² of coverage in that tile.

Two private trials explain these exclusions. A 473-tile conversion lost two Gravity spawn positions and added five low-clearance starts. A four-tile Mazuto conversion restored those positions. Unity found paths up and down the stairs and the player walked both ways, but two ORBIT PMCs dropped to the ground floor while climbing. The upper landing remains inaccessible on the stock tiles.

Use the unmodified Waypoints 1.9.0 input. If the game already has a converted bundle, set `WAYPOINTS_NAVMESH` to the directory containing the original `bigmap-navmesh.bundle`. The two Customs writers read this variable first. Both refuse to overwrite output files.

```powershell
New-Item -ItemType Directory testing/work/customs-output
python -B tools/navmesh/customs.py "$env:SPT_ROOT" testing/work/customs-output
python -B -m unittest discover -s tools/navmesh -p 'test_*.py'
```

The matching Waypoints SPT 5 build accepts SHA-256 `BF1F07535573F558043B0219D6114EE3E631192338AEC763E672E01041A74968` for this map. The tested bundle is available in the [Waypoints repository](https://github.com/nanomoeamezao/SPT-Waypoints/tree/master/navmesh). The private runner needs both the bundle and its `bigmap-navmesh.json` manifest in the directory supplied to `-WaypointsNavmesh`. The manifest records the input hashes and selected tiles.

Back up the installed Waypoints DLL and original Customs bundle before replacing the pair. The game only needs the DLL and bundle. Use the ordinary Pathing Fixes room package. For rollback, close the game and restore both originals.

### Separate room-floor experiment

The Mazuto stairs and upper floor are missing from the stock surface. [mazuto.py](mazuto.py) extracts the connected 154 polygons in four tiles from the local Waypoints bundle. It checks both input hashes and reloads the output to check connectivity and agent IDs. No Unity editor is needed. Use a fresh output directory.

```powershell
New-Item -ItemType Directory testing/work/mazuto
python -B tools/navmesh/mazuto.py "$env:SPT_ROOT" testing/work/mazuto
python -B -m unittest discover -s tools/navmesh -p 'test_*.py'
```

Use this experiment only on a stock Customs surface. Put `bigmap-mazuto.bundle` in the matching Pathing Fixes DLL's `rooms` folder. Keep the generated bundle local. The existing **Room floors** option controls it. The loader skips an occupied landing or room and checks a short two-way link at the stair foot. It removes the addition if either route fails after settling. Removing just this bundle before the next game launch disables the addition.

## Verify the Interchange writer

[repair.py](repair.py) reads the pinned EFT 48982 stock asset and the original Pathing Fixes bundle with its adjacent manifest. Start with a new output directory for each control. These commands create two local experiments.

```powershell
$stock = "$env:SPT_ROOT\EscapeFromTarkov_Data\sharedassets66.assets"
$fill = "assets/fills/interchange-navmesh.bundle"
python -B tools/navmesh/repair.py --stock $stock --fill $fill --output testing/work/roundtrip
python -B tools/navmesh/repair.py --stock $stock --fill $fill --output testing/work/stock-clone --stock-clone
```

Keep the printed SHA-256 for each `candidate.json` independently. The default control preserves all original fill records. The stock clone uses every original stock tile inside the fill container. The recipe records the removed fill probes and additional stock samples. The loader tests those additional points before emptying the game mesh. They cannot distinguish two overlapping stock surfaces. Check the actual registration, stock removal and routes after settling.

For a demonstrated local defect, `--selected` accepts a JSON array with integer `x` and `z` tile coordinates and a nonempty `reason` for each restored group. Every record at a coordinate moves together. The writer rejects groups near retained probes and mixed boundaries with unverified portals. It reloads the output and compares the serialized data with the expected result. The current Interchange search results did not justify selecting any groups.

Keep generated bundles, their manifests and source data out of Git. See the [isolated trial procedure](../../testing/README.md#local-interchange-trials).

## Rebake one map
    bash run_map.sh <bundle id> <scene folder> <AI scene> [report map id]
    # e.g. bash run_map.sh shoreline shorline shoreline_AI Shoreline

1. `mapinfo.py`: scene levels, NavMeshSurface volume and layer mask, the stock bake settings.
2. `export.py`: every collider, NavMeshModifier and NavMeshModifierVolume from the level files into a binary
   source list. Leaves out the LevelBorder layer (29), door leaves and loot objects.
3. `bake.sh` + `NavPilotBake.cs`: bakes with the stock agent settings, builds the bundle.
4. `merge2.py` (+ `comp.py`, `tilestrip.py`, `doorways.json`): stock clone plus variants `n_main5`, `n_main1`,
   `n_loot`, `n_clean5`, `n_full`. `tools/rooms/rooms.py` cuts the room floors out of `n_full`.

## Libraries
- `comp.py`: Detour tile reader, connected areas per file.
- `tilestrip.py`: keeps only chosen polygons of a tile. The BV tree must keep Unity's layout: exactly
  `2 x polyCount` nodes, real leaf boxes copied, never recomputed (see `DEVELOPMENT.md`, navmesh fills).
- `vaultcand.py`: navmesh border edges and tile helpers (used by `tools/rooms` and `tools/navpaint/paintprep.py`).

The other tools find this folder through `NAVTOOLS`, or by default at `tools/navmesh` in this repo.
