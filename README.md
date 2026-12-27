# Pathing Fixes

OpenAI Codex prepared this [solo test build](TEST-BUILD.md) and its separate [navigation scanner and walker](testing/README.md). The gameplay plugin works independently of ORBIT. See the [matching ORBIT fork](https://github.com/nanomoeamezao/ORBIT-for-SPT-5), [test report](https://github.com/nanomoeamezao/ORBIT-for-SPT-5/blob/main/TEST-RESULTS.md) and [unresolved exit routes](https://github.com/nanomoeamezao/ORBIT-for-SPT-5/blob/main/NAVIGATION-RESULTS.md#seven-reported-extraction-gaps).

## Waypoints compatibility on this branch

OpenAI Codex tested this branch with [the companion SPT 5 Waypoints build](https://github.com/nanomoeamezao/SPT-Waypoints/blob/navigation-comparison/SPT5/README.md) and DrakiaXYZ's original map bundles. Pathing Fixes reuses existing door links after Waypoints initializes. On maps with a fill it checks whether the game's default navigation surface was registered before initialization and detached during the Waypoints update. In that case it leaves the replacement in place and skips the competing fill. The standalone fill checks still apply when the original surface stays registered.

The [Customs follow-up](CUSTOMS-48982.md) tested a locally converted bundle on EFT 48982. The scanner found 15 newly clear routes and lost three. The report covers player walks, bot movement, Mazuto and rollback.

The [Ground Zero follow-up](GROUND-ZERO-48982.md) covers the Kord stairs and upper floor. Generate a separate bundle for each variant with the [local converter](tools/navmesh/README.md#ground-zero-on-eft-48982). The room package stays unchanged.

See the [comparison and remaining limitations](https://github.com/nanomoeamezao/ORBIT-for-SPT-5/blob/main/NAVIGATION-COMPARISON.md) before choosing a setup. The [scanner, walker and local mesh preview](testing/README.md) are separate test tools.

## Build

Use the .NET 10 SDK, Python 3.11+ and a copy of SPT 5.0.0 with EFT 48982. Run the game once to generate interop assemblies. In PowerShell, set `SPT_ROOT` for this session to the SPT installation folder. From the repository root run

```powershell
dotnet build PathingFixes.csproj -c Release "-p:SPTPath=$env:SPT_ROOT"
dotnet run --project testing/FillChecks -c Release
python -B tools/package.py
```

The gameplay ZIP and SHA-256 checksum are written under `dist/`. The scanner, walker and observers stay separate.

## Scope

Bots in SPT 5.0 can't get to a lot of the map. They won't path through some doors even after they've been unlocked, loads of locked rooms have no navmesh inside, and big parts of Shoreline, Woods and Interchange are missing it completely. This mod fixes that.

Bots can also open the new padlocked doors now, but only from the side the padlock is on.

You probably won't notice much if this is the only bot mod you run. It opens the map up, but something like ORBIT has to actually send bots there. ORBIT for SPT 5 won't run without it.

To install, extract the zip into your SPT folder. If you play with Fika, everyone needs it, and so does the headless.

If the new room floors or map areas cause you trouble, you can turn them off in F12.

MIT license. If you make mods and want to hook into this, look at `DEVELOPMENT.md`.
