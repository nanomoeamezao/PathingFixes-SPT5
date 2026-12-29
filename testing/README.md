# Navigation raid runner

OpenAI Codex developed the scanner and walker using the isolated launch from the SPT 5 bot-port tests and the raid lifecycle from [SPT Raid Tools](https://github.com/nanomoeamezao/SPT-Raid-Tools/tree/main). The [tested revision](https://github.com/nanomoeamezao/SPT-Raid-Tools/tree/19f82e27b7b8c1290e8eff9e87b439da7b8ffc4e) includes the private desktop, loopback launcher, display guard and empty-raid checks. The runner targets EFT build 48982 and SPT 5.0.0, using PowerShell 7.5, Python 3.11+ and .NET 10.

## Prepare a disposable runtime

Use separate sibling checkouts. From their parent directory run

```powershell
git clone -b navigation-comparison https://github.com/nanomoeamezao/PathingFixes-SPT5.git pathing-fixes-spt5
git clone -b navigation-comparison https://github.com/nanomoeamezao/ORBIT-for-SPT-5.git orbit-spt5
git clone https://github.com/nanomoeamezao/SPT-Raid-Tools.git
Set-Location pathing-fixes-spt5
```

Close EFT and any other raid test. In the current PowerShell session, point `SPT_ROOT` at an SPT install that has generated its interop assemblies. Create a disposable Raid Tools profile with both username and PMC nickname `SAINTest`, finish initial setup and unlock Factory. Preparation checks that exact fixture and copies it into `testing/runtime`. Each attempt resets the copy. Test raids can lose gear. Leave at least 90 GB free on the checkout volume and keep loopback port 17698 free.

For SAIN runs, point `SAIN_STAGE` at an extracted test package containing the matching client and server, BigBrain 2.0.0 and Waypoints 1.9.0. The reported tests used [SAIN cf0a332b](https://github.com/nanomoeamezao/SAIN/tree/cf0a332b121913be3242356a00eebcac118ece91). For Pathing Fixes without SAIN, omit `-SainStage` and use `-WithoutSain`. The test copy is created once. Never put the game or the package inside it.

```powershell
.\testing\prepare.ps1 -SPTPath $env:SPT_ROOT -SainStage $env:SAIN_STAGE
```

Build the scanner, the private driver, the stock Raid Observer from SPT Raid Tools, and the gameplay variants with deployment disabled. The runner stages the selected variant automatically. It takes Reference Pathing Fixes from `testing/reference/bin/Release` and Candidate from `bin/Release`. With `-WithOrbit`, it also takes the matching ORBIT client and server from `orbit-spt5/work/reference` or `orbit-spt5`, plus the ORBIT observer under `orbit-spt5/testing/observer`. Keep **SAIN Extract Behavior** off in the private ORBIT preset and restart after changing it. `-ForceRat` adds the built Personality Mixer and sets its private weights to 100 for Rat in a populated ORBIT trial.

Use the unmodified [Pathing Fixes reference](https://github.com/MrFums/PathingFixes-SPT5/tree/92c97f224f6167542a908fdda54b762d44703304) under `testing/reference` and [ORBIT RC1](https://github.com/MrFums/ORBIT-for-SPT-5/tree/8ef881c7b6140817270b3966a3870e039840cd67) under `../orbit-spt5/work/reference`. Build the observer against RC1 so the same observer can load with both versions.

```powershell
$game = (Resolve-Path -LiteralPath $env:SPT_ROOT).Path
$orbit = (Resolve-Path ..\orbit-spt5).Path
foreach ($dir in '.','testing/reference','testing/Scanner','testing/driver') {
    dotnet build $dir -c Release "-p:SPTPath=$game" -p:DeployOnBuild=false
    if ($LASTEXITCODE) { throw "Build failed in $dir" }
}
foreach ($dir in $orbit,"$orbit\work\reference") {
    dotnet build "$dir\Orbit" -c Release -p:SPTVersion=5.0 "-p:SPTPath=$game" -p:DeployOnBuild=false
    if ($LASTEXITCODE) { throw "ORBIT client build failed in $dir" }
    dotnet build "$dir\Orbit.Server" -c Release -p:SPTVersion=5.0 "-p:SPT_DIR=$game\SPT_Runtime" -p:DeployOnBuild=false
    if ($LASTEXITCODE) { throw "ORBIT server build failed in $dir" }
}
dotnet build "$orbit\testing\observer" -c Release "-p:SPTPath=$game" "-p:OrbitDll=$orbit\work\reference\Orbit\bin\Release\ORBIT.dll"
if ($LASTEXITCODE) { throw 'ORBIT observer build failed' }
$runtime = (Resolve-Path testing/runtime).Path
foreach ($probe in 'Stock','Sain','Mixer') {
    if ($probe -ne 'Stock' -and !(Test-Path "$runtime\BepInEx\plugins\SAIN\SAIN.dll")) { continue }
    dotnet build ..\SPT-Raid-Tools\observer -c Release "-p:Spt5GameDir=$runtime" "-p:SainProbe=$($probe -ne 'Stock')" "-p:MixerProbe=$($probe -eq 'Mixer')" -o "testing/work/observers/$probe"
    if ($LASTEXITCODE) { throw "Raid Observer build failed for $probe" }
}
```

Run one command at a time. Repeat the two survey commands with `-WithOrbit` for generated patrols and ORBIT destinations. To include a short movement control on each map in the same raid, use `-Mode Walk` in both survey commands. Use `-ExcludeMap Interchange` with `-Map All` when you have already run a separate matched Interchange pair. Report that pair alongside the main batch.

A default Walk raid also looks for one complete route to an active regular PMC exit without requirements or switches. When available, it rechecks and walks a short final section starting at least 7 m outside the volume. These rows have an `approach:` origin and include both endpoints in the comparison. They measure only that section. A forward exit walk must start outside and finish inside. An explicit `-Walks` file replaces these automatic walks. Use Scan mode to avoid staging or moving the test player.

The BTR gunner can spawn even with No Bots and zero vehicle chance. Before an empty trial on a BTR map the runner sets the local and per-map chances to zero inside the isolated database, records the settings hash and restores the original file after shutdown. The private driver completes the BTR server startup task before it creates a gunner. The hook targets build 48982's generated state machine. IL2CPP inlined the two individual spawn methods. The roster check remains active. Populated trials use normal spawn settings.

The private Labs copy clears the two direct menu access dictionaries. Transit access stays unchanged. Ground Zero retains its level cap so the driver can select the high-level pool from the same map button. For `Sandbox_high` the runner raises only the per-attempt test character to the level above that cap, with matching experience. New quest availability can follow this change. The next attempt restores the original seed. Co-located exits use separate PMC, `#scav` and `#shared` identities.

Use `-ChanceExtracts` for a separate diagnostic pair if an exit depends on a random roll. This follows GhostFenixx's Server Value Modifier 2.2.3 `ChanceExtracts` setting in `ServerValueModifier/Sections/Raids.cs`. The runner raises both chance fields to 100 for exits with a nonzero `Chance` on the selected private map. Disabled exits, entry sides, payments and other requirements remain intact. SVM installation is unnecessary. The runner records the override hash in the inputs and status, then restores the original map bytes at shutdown. The report rejects a comparison with an ordinary run.

```powershell
.\testing\run.ps1 -Invisible -Map TarkovStreets -Mode Walk -Variant Candidate -Batch streets-exits -WithOrbit -ChanceExtracts
.\testing\run.ps1 -Invisible -Map TarkovStreets -Mode Walk -Variant Reference -Batch streets-exits -WithOrbit -ChanceExtracts
python -B testing/report.py testing/work/streets-exits --output testing/work/streets-exits.json
```

```powershell
.\testing\run.ps1 -Map factory4_day -Mode Walk -Variant Reference -Batch factory-calibration -Repetitions 2
.\testing\run.ps1 -Map factory4_day -Mode Walk -Variant Candidate -Batch factory-calibration -Repetitions 2
.\testing\run.ps1 -Map All -Mode Scan -Variant Reference -Batch navigation-survey
.\testing\run.ps1 -Map All -Mode Scan -Variant Candidate -Batch navigation-survey
.\testing\run.ps1 -Map Interchange -Mode Populated -Variant Candidate -Batch orbit-sain -WithOrbit
python -B testing/report.py testing/work/navigation-survey --output testing/work/navigation-survey.json
```

Start on Desktop 1 with Desktop 2 available. The runner waits for Desktop 1 and launches a WARP-rendered client on a private Windows desktop by default. The driver checks the desktop name and input isolation before entry. Explicit `-Invisible:$false` selects the older Desktop 2 workflow and may briefly take focus. Use identical launch settings in each comparison.

Scans and walks request No Bots and disable boss waves. Populated runs require active bots and advancing bot-controller ticks. The runner stages the stock observer for scans and selects the SAIN or Mixer probe for populated raids according to the active plugins. Check each populated SAIN attempt with `python -B ../SPT-Raid-Tools/observer/verify_sain.py ATTEMPT/observer.jsonl --raids 1 --map factory4_day --personalities`, substituting the actual map. A walk without `-Walks` requests the scanner's calibration route. Supply a JSON array to select specific routes. Each entry contains `target`, `origin` and `direction` (`forward` or `reverse`).

Rerun the same command with the same batch name to resume. The runner skips a repetition after matched completion and clean return to the menu. It keeps interrupted attempts under `testing/work/<batch>/<variant>/<mode>/<stack>/<map>/<repeat>/<attempt>` and retries with a new attempt ID. The stack fingerprint and per-map route inputs must match on resume.

Preparation unlocks normal raid access only in the private copy and records original map flags. The coverage catalogue currently records Labyrinth as transition-only and secret dark Labs as unavailable through the direct map selector. Icebreaker, Terminal and the tutorial are excluded as scripted maps. Preserve these rows when comparing variants.

The scanner checks the whole spawn catalogue for a settled mesh. It selects a connected pair of catalogue anchors for directed queries and uses the first as the default calibration origin. The random player spawn remains a target. To include it as another origin, request `spawn:player` in a walk. If no pair is found, the scanner reports an input issue and retains the player origin. A failed search for a usable door or switch position records `interaction_gap` with the native stand, floor ray, nearest mesh within 12 m and reach check. These diagnostics never unlock a door or turn on power.

Use the scanner JSONL and reporting tools to assess reachability and traversal. The runner's `complete` status confirms the raid lifecycle and scanner completion in scan modes. Populated completion confirms the observation period and cleanup. Assess objectives, handoffs, loot transfer and actual bot extraction from their individual evidence. Keep `runtime`, `work`, captures, logs and profiles private.

## Comparing navigation providers

OpenAI Codex added the [staging checks](stage.ps1), [registration probe](driver/NavigationProbe.cs) and [paired report](navigation_report.py). Use the SAIN preparation above to supply [the SPT 5 Waypoints port](https://github.com/NeoMindStd/SPT-Waypoints/tree/a49fd40e129cc1fe521b0b0521f1dee67a627612). Get the `navmesh` directory from [DrakiaXYZ's 1.9.0 release](https://github.com/DrakiaXYZ/SPT-Waypoints/releases/tag/1.9.0). Keep the port DLL. The runner checks bundle hashes and stages only the requested map in the disposable runtime. Both Factory variants use `factory4`. Both Ground Zero controls use the original shared `sandbox` file and should fall back. The [local Ground Zero conversions](../tools/navmesh/README.md#ground-zero-on-eft-48982) use separate `sandbox` and `sandbox_high` files. Pass the output directory to `-WaypointsNavmesh` and the matching DLL to `-WaypointsDll`. Swapped or unrecognized files and missing or altered conversion manifests stop staging.

The [companion Waypoints branch](https://github.com/nanomoeamezao/SPT-Waypoints/blob/navigation-comparison/SPT5/README.md) fixes duplicate links found on Streets. For the repaired comparison use that build in the test package, or supply `-WaypointsDll` with its DLL path on the bundled runs. The runner stages it only for the test and fingerprints the actual file. Without the override it uses the private runtime's copy.

The four comparisons use the same test profile and no bots. They temporarily remove SAIN, BigBrain and ORBIT to isolate the navigation providers. `Stock` uses EFT navigation, `Pathing` adds Pathing Fixes, `Waypoints` uses Waypoints with its map bundle and `Combined` loads both plugins. Run the following in PowerShell from the repository root with `WAYPOINTS_NAVMESH` pointing to the extracted folder.

```powershell
& ./testing/test_stage.ps1 -WaypointsNavmesh $env:WAYPOINTS_NAVMESH
foreach ($provider in 'Stock','Waypoints','Pathing','Combined') {
    & ./testing/run.ps1 -Map factory4_day -Mode Scan -Variant Candidate -Navigation $provider -Batch factory-survey -Invisible
}
python -B testing/report.py testing/work/factory-survey --navigation --output testing/work/factory-survey.json
```

Use the same batch for matching inputs. Start a new batch after changing builds, settings or route requests. The driver records the loaded plugins, patch owners, original surfaces, replacement handles, door links and settled state in each attempt's `navigation.json`. Check the run's `valid` flag and the pair's `comparable` flag before interpreting changes. A successful return to the menu alone cannot establish that the intended geometry was active. A fallback, ambiguous registration or conflicting providers disqualify that comparison.

On `Sandbox_high`, the level adjustment may generate repeatable quests when the game saves. Discard a run if its quest snapshot changes. For a repeat, prepare a separate copy of the disposable SAINTest seed under `testing/work` using the same profile filename. Copy both the active repeatable quest definitions and their matching new available quest rows from the same high-level calibration raid. Preserve existing objectives, inventory and notes. Pass the file to each provider with `-HighLevelSeed` before the repeatables expire. The runner checks the private profile identity, fingerprints that input and compares the saved quest state against it. The original seed remains unchanged.

The paired report matches target and anchor identities, coordinates, direction and access conditions. It separates differing or missing sampled endpoints under `exact_samples`. The top-level gains and regressions use the scanner's obstruction checks. The `mesh_only` section asks whether Unity reached the requested target even when a door, obstacle or hazard prevents traversal. Both are path queries. Only `Walk` records physical movement. Flare and secret-item exits are excluded from these scores.

The report lists collocated scene spawns with the same identity and conflicting activation under `excluded_spawns`. It excludes those targets and origins. Conflicting results for a remaining route invalidate the run.

For a separate gameplay check, keep the full stack and pass the bundle folder explicitly.

```powershell
& ./testing/run.ps1 -Map factory4_day -Mode Populated -Variant Candidate -WithOrbit -WaypointsNavmesh $env:WAYPOINTS_NAVMESH -Batch factory-bots -Invisible
python -B testing/report.py testing/work/factory-bots --output testing/work/factory-bots.json
```

## Replaying Interchange

OpenAI Codex added the replay, timing and focused survey tools for EFT 48982. Use a disposable runtime prepared as above. Keep the saved surveys, application logs, profile and generated files local.

[Route cases](route_cases.py) expects full Interchange Walk captures under a common work directory. Exact replay requires the original local captures in the layout below. Those captures are private and do not ship with the checkout.

| Batch | Required captures |
|---|---|
| `legs01`, `terrain02` | Independent Stock and Pathing comparisons with shared origins |
| `cross02` | Stock and Pathing with the outdoor crossing and IDEA approach |
| `nofill01` | Separate Pathing diagnostic with only the Interchange fill disabled, otherwise identical to `cross02` |

From a fresh checkout, recapture these batches in `testing/work`. Use the same disposable seed, builds and settings for all runs. Copy the `walks` array from a local saved `request.json` when available. Otherwise, make an invisible Interchange Scan in a separate discovery batch and select local catalogue spawn origins and target keys from its `path` rows. Save `target`, `origin` and `direction` for each selected walk in a JSON array. Use the same walk file for both providers in each batch. Fresh captures can have different route counts or missing targets.

For `legs01`, `terrain02` and `cross02`, run the command below once per provider in each fresh batch. Set `$batch` to the batch name, `$provider` to `Stock` or `Pathing` and `$walks` to the matching JSON file. Use the first repetition with one unambiguous attempt per provider.

```powershell
& ./testing/run.ps1 -Map Interchange -Navigation $provider -Variant Candidate -Mode Walk -Invisible -Batch $batch -Walks $walks
```

For `nofill01`, save the original `testing/runtime/BepInEx/config/com.fums.pathingfixes.cfg` bytes locally. In that disposable copy, set only `Interchange = false` under `[Navmesh fills]`. Run Pathing with the `cross02` walk file and the same controls in the fresh `nofill01` batch. Restore the saved settings bytes after the attempt, including after a failure. The capture must show the stock surface and a disabled fill. Keep it outside normal provider scoring and keep all captures and profile data private.

```powershell
python -B testing/route_cases.py testing/work > testing/work/routes.json
python -B testing/focus.py testing/work > testing/work/focus.json
& ./testing/run.ps1 -Map Interchange -Navigation Pathing -Variant Candidate -Mode Scan -Invisible -Batch focus01 -Focus testing/work/focus.json
$attempt = (Get-ChildItem testing/work/focus01/Candidate/Scan/PathingFocus/Interchange/1/*/scan.jsonl).DirectoryName
python -B testing/focus.py testing/work --attempt $attempt
python -B testing/raid_timing.py $attempt
```

Check `issues` before using the replay. A focused list is a JSON array of unique objects with `target` and `origin` keys from the catalogue. Both directions run automatically. The selector includes the wider fill changes, repeated gains and nearby controls. Missing or differently sampled requests produce a nonzero replay status. The counts for the wider changes overlap the priority groups. A direct failure stays in the direct counts even if two independent forward searches succeed.

Use `-Mode Walk -Walks <file>` with the same focus list to batch selected walks. Each request must name one of those exact pairs and its direction. Keep door operations and first-entry trials separate. For a partial spawn or door route the focused walker may use two verified forward legs, recorded as `clear_legs`. Reverse corners only suggest intermediate points. The active agent must complete both searches in travel order, including a join within 1 mm. The assembled path still needs the existing obstruction and hazard checks. Inspect the final walk record for continuous movement, floor and interaction range. Reaching an open door does not demonstrate an interaction.

Focused runs retain normal discovery, late rechecks, world checks and cleanup. The driver can shorten menu waits when the observer, display, scanner, disposal events and saved profile confirm readiness. Each trial starts a fresh client. Use a new batch, omit `-Focus` and keep the same explicit walks for the full cold comparison. Pass `--full` to `focus.py` when scoring that attempt. An unanchored Scan can choose different origins.

[Raid timing](raid_timing.py) accepts several attempt directories and optionally `--logs` for archived EFT log folders. Application dates default to local time. Supply `--application-offset=+02:00` for an archive recorded at UTC+2. The report uses wall time between markers and separates nested observations from additive phases. Missing or ambiguous evidence remains unresolved. The period between pooling and game start includes more than the deployment countdown.

## Local Interchange trials

Use the [writer](../tools/navmesh/README.md#verify-the-interchange-writer) after confirming the original control with the same requests. Keep the SHA-256 printed at creation. Use separate fresh batches for the original Pathing control and the trial, one client at a time. This example assumes the untouched round trip was generated in `testing/work/roundtrip` and its saved digest is in `$pin`.

```powershell
$recipe = "testing/work/roundtrip/candidate.json"
& ./testing/run.ps1 -Map Interchange -Navigation Pathing -Variant Candidate -Mode Scan -Invisible -Batch replay-control01 -Focus testing/work/focus.json
$baseline = (Get-ChildItem testing/work/replay-control01/Candidate/Scan/PathingFocus/Interchange/1/*/scan.jsonl).DirectoryName
& ./testing/run.ps1 -Map Interchange -Navigation Pathing -Variant Candidate -Mode Scan -Invisible -Batch replay01 -Focus testing/work/focus.json -CandidateManifest $recipe -CandidateHash $pin
$attempt = (Get-ChildItem testing/work/replay01/Candidate/Scan/PathingTrialFocus/Interchange/1/*/scan.jsonl).DirectoryName
python -B testing/focus.py testing/work --attempt $attempt --baseline $baseline --candidate $recipe --sha256 $pin
```

The runner checks the actual stock file and original fill, then stages only the two verified replacements in its disposable copy. The trial label and recipe hash bind the attempt to the registration evidence. A valid trial needs one original Road surface, the expected agent, a different registered fill handle, confirmation that the original data was emptied, stable links and clean restoration. A surface object can retain its original handle after its data is emptied.

For the full cold trial, omit `-Focus` in both runs and use `-Mode Walk -Walks <file>` with the same explicit walk file. Select the original attempt in the `Pathing` stack for `--baseline` and the candidate attempt in `PathingTrial` for `--attempt`. Add `--full` to the scoring command above. Both modes require matching controls and allow the two pinned replacement files.

Missing requests and changed samples stay unresolved. The scorer also lists `changed_baseline` when the original fill gives a different result on the same samples. A route that already works on the new baseline cannot demonstrate a repair. Generic reports and bot-trial exports exclude these experiments. Controlled player movement cannot verify bot navigation, combat handoff or extraction.

## Inspecting missing floor

[The approach survey and rebuild preview](Scanner/Rebuild.cs) run inside the game. A survey checks priority exits without a supported interior. It searches for a supported edge and samples the straight approach at half-metre intervals. The `approach_profile` row records floor breaks, slope, standing clearance, walls and known hazards. A blocked straight approach leaves alternate routes open for investigation.

To try a temporary local build, use a separate empty Candidate scan. The [area limits](Scanner/RebuildWindow.cs) restrict the preview to the listed map and exit combinations. The example uses one of Shoreline's vehicle approaches.

```powershell
& ./testing/run.ps1 -Map Shoreline -Mode Scan -Variant Candidate -Navigation Pathing -Batch vehicle-preview -RebuildTarget 'Shorl_V-Ex' -Invisible
```

Inspect the `rebuild` row in the attempt's `scan.jsonl`. Once the ordinary survey has finished, the preview collects physics colliders inside a bounded box, uses the observed agent settings and asks Unity to build a mesh in memory. It checks for a supported endpoint inside the actual trigger and queries a path from the previous edge. The handle is removed before teardown. An unavailable exit or a missing bounded gap records a diagnostic instead of building. Preview runs are excluded from paired scores. A floor inside a trigger can still be disconnected, dangerous, gated or inaccessible from a real spawn. No replacement bundle is exported or installed.

## Reading the evidence

For a regular exit where the centre route crosses a drop inside the trigger, try a separate forward walk with `"first_entry": true`. Use the exact exit key and the same external origin. The [entry probe](Scanner/Walk.cs) requires a complete, unblocked path to an active exit without additional requirements or switches. It samples along that path for supported floor inside the live trigger and asks Unity for a fresh route from the original start. The new path and walk use the origin prefix `approach:`. The ordinary query remains in the capture. A missing or blocked alternative records `no_supported_entry`. A successful walk still needs an outside start, measured movement, the correct floor and actual entry.

The Streets check used this request on EFT 48982 with `-Mode Walk -Variant Candidate -Map TarkovStreets -Navigation Combined -ChanceExtracts -Invisible`. Save the array in a JSON file and pass it with `-Walks`. Include the bundle folder and the companion DLL as described above.

```json
[
  {
    "target": "exit:E8_yard@-148.95,1.79,500.15",
    "origin": "spawn:3c1d2c05-3f5b-42da-82d0-5a3b0deb3263",
    "direction": "forward",
    "first_entry": true
  }
]
```

The [walker](Scanner/Walk.cs) stages the player once, then follows the recorded path under movement input. Long straight segments have extra checkpoints roughly 1.8 m apart. On a slope, a line between two corners can pass above or below the walking surface. For an intermediate point only, a downward ray can adjust its height within 1.25 m if the slope and nearby navigation support pass the floor checks. Each adjustment produces a `walk_floor` row with the original point and measured floor. The original corners, destination, entry checks and movement limits stay unchanged.

The [comparison report](https://github.com/nanomoeamezao/ORBIT-for-SPT-5/blob/navigation-comparison/NAVIGATION-COMPARISON.md) shows where those checks mattered on Lighthouse. Compare the original `path` corners between attempts before attributing a movement change to the walker.

The walk allowance is 0.75 seconds per planned metre with a 90 second minimum and 270 second maximum. The 4.5 second stall check still applies. The scanner's eight minute total work budget includes all walks in one raid. Split long requests across raids if necessary.

Export a verified, regular exit walk with `python -B testing/report.py ATTEMPT --bot-trial TARGET ORIGIN --output testing/work/trial.json`. The exporter keeps every original corner and inserts only the measured heights at matching intermediate points, in order. An adjustment outside the route or a route over 128 points stops the export. The bot observer independently checks clearance, floor support, eligibility and departure in a new populated raid.

For uneven terrain, add `--measured` to export the player's actual starting position, ordered checkpoint positions and final position. This option requires a verified walk and a continuous sequence of up to 128 positions, each within 2.5 m of the preceding one. The observer still checks every segment and the live trigger. Use the full `approach:` origin from the walk row for a first-entry capture. Keep results for the two export methods separate.

The population report counts unassisted departures in `exits`. It reports a controlled departure separately in `trial`. For `trial: extracted`, the trial record must agree with the independent departure, live leave and roster removal for the same bot and exit. A staged bot can register a jump in the general observer before scoring. The controlled observer checks continuity during the scored walk. When an ID reappears after confirmed removal, the report starts a new bot history and ignores the inventory delta on its first sample.

For one ordinary door trial, use a single forward route with the exact scene key and a catalogue spawn. Add `"open_door": true` to that entry. Leave the field absent for normal walks. The scanner checks access, line of sight, stand position and hazards before requesting the normal interaction. The `door_interaction` records distinguish a request, refusal and observed opening. The report keeps the original query results and separates the affected post-open paths under `after_door`. A reachable route through the open door still needs a measured walk.

To reproduce the Factory door control on build 48982, run this from the Pathing Fixes checkout with the private runtime prepared. This trial uses Pathing Fixes and SAIN without ORBIT. The door must start shut and be available from the recorded side.

```powershell
$walk = 'testing/work/factory-door.json'
'[{"target":"door:door_Factory_Rework_Areas_00004@-35.27,1.45,9.24","origin":"spawn:0246436c-7d69-4036-999d-ebcb956970b5","direction":"forward","open_door":true}]' | Set-Content -LiteralPath $walk -Encoding utf8NoBOM
.\testing\run.ps1 -Invisible -Map factory4_day -Mode Walk -Variant Candidate -Batch factory-door -Walks $walk
python -B testing/report.py testing/work/factory-door --output testing/work/factory-door-report.json
```

For a paired Ground Zero survey with ORBIT, omit the door request and keep both runs in the same batch. The automatic exit walk depends on the active exits and the path conditions in that particular raid.

```powershell
.\testing\run.ps1 -Invisible -Map Sandbox -Mode Walk -Variant Reference -Batch ground-zero -WithOrbit
.\testing\run.ps1 -Invisible -Map Sandbox -Mode Walk -Variant Candidate -Batch ground-zero -WithOrbit
python -B testing/report.py testing/work/ground-zero --output testing/work/ground-zero.json
```

The report retains interrupted and unavailable attempts and exits with status 1 when any are present. Compare matching target IDs, coordinates, spawn anchors, directions and access states under identical inputs. The player spawn can differ between raids. Prefer a shared catalogue anchor. A shortfall in `exit_gap` is the distance from a sampled mesh point to the volume, with an 80 m diagnostic search radius. The gameplay approach limit stays at 30 m. Check floor support and hazards before requesting a walk. Mesh queries use all areas and record the inferred agent type without filtering.

Copy `target`, `origin` and `direction` from the chosen path rows to a JSON array under `testing/work`. Run both variants with the same `-Map`, `-Batch`, `-Walks` and stack switches. A verified walk requires measured movement between staging and arrival, with no rescue. Use [the controlled bot trial](https://github.com/nanomoeamezao/ORBIT-for-SPT-5/blob/main/testing/observer/BotTrial.md) only after a verified candidate forward walk into a regular exit. A real leave requires a matching eligible bot, trigger, live leave callback and removal.
