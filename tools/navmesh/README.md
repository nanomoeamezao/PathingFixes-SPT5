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

Check the stock issues, staged candidate match, comparison reasons and group counts. A successful command can report an ineligible asset. The reader checks the named surface against its AI scene reference and backing asset. Run the two Woods surfaces separately. Use the corresponding run for each Ground Zero variant, even though both select the same Waypoints bundle.

Use `--origin` only with independent provenance for the candidate. The JSON must identify the map, scene, surface, build and SHA-256 of those exact bytes. Copying these values from a proposed destination cannot establish the source build. Unknown provenance blocks eligibility. Matching serialized edges also needs a runtime check of link direction, clearance and movement.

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
