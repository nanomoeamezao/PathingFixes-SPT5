# Navigation raid runner

OpenAI Codex developed the scanner and walker using the isolated launch from the SPT 5 bot-port tests and the raid lifecycle from [SPT Raid Tools](https://github.com/nanomoeamezao/SPT-Raid-Tools/tree/main). The [tested revision](https://github.com/nanomoeamezao/SPT-Raid-Tools/tree/19f82e27b7b8c1290e8eff9e87b439da7b8ffc4e) includes the private desktop, loopback launcher, display guard and empty-raid checks. The runner targets EFT build 48982 and SPT 5.0.0, using PowerShell 7.5, Python 3.11+ and .NET 10.

## Prepare a disposable runtime

Use separate sibling checkouts. From their parent directory run

```powershell
git clone https://github.com/nanomoeamezao/PathingFixes-SPT5.git pathing-fixes-spt5
git clone https://github.com/nanomoeamezao/ORBIT-for-SPT-5.git orbit-spt5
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
    dotnet build "$dir\Orbit" -c Release "-p:SPTPath=$game" -p:DeployOnBuild=false
    if ($LASTEXITCODE) { throw "ORBIT client build failed in $dir" }
    dotnet build "$dir\Orbit.Server" -c Release "-p:SPT_DIR=$game\SPT_Runtime" -p:DeployOnBuild=false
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

## Reading the evidence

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
