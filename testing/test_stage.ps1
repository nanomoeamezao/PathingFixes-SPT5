param([string]$WaypointsNavmesh)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\stage.ps1"

function Assert-Fixture($Condition, [string]$Message) {
    if (!$Condition) { throw $Message }
}

function Assert-StageFailure([scriptblock]$Action, [string]$Message) {
    try { & $Action } catch {
        if ($_.Exception.Message -like "*$Message*") { return }
        throw
    }
    throw "Expected failure matching $Message"
}

function New-FixtureFile([string]$Path, [string]$Text = 'fixture') {
    $null = New-Item -ItemType Directory -Force -Path (Split-Path $Path)
    [IO.File]::WriteAllText($Path, $Text)
}

if ($WaypointsNavmesh) {
    foreach ($alias in $waypointsBundles.Keys) { $null = Get-WaypointsStageBundle $alias $WaypointsNavmesh }
    Write-Output 'All 11 pinned Waypoints hashes verified'
}

$testRoot = Join-Path $PSScriptRoot 'work'
$null = Get-SafeStageItem $testRoot
$null = New-Item -ItemType Directory -Force -Path $testRoot
$fixture = Join-Path $testRoot ('stage-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $fixture
try {
    $project = "$fixture\pathing-fixes-spt5"
    $game = "$project\testing\runtime"
    $work = "$project\testing\work"
    $serverDir = "$game\SPT_Runtime"
    $clientExe = "$game\EscapeFromTarkov.exe"
    $serverExe = "$serverDir\SPT.Server.exe"
    $client = "$game\$clientStageRoot"
    $mods = "$game\$serverStageRoot"
    $orbit = "$fixture\orbit-spt5"
    $db = "$serverDir\SPT_Data\database"
    $location = [ordered]@{ map = 'factory4_day'; directory = 'factory4_day'; status = 'ready' }
    $runtimeStack = @{ sain = $true }
    $Variant = 'Candidate'
    $Mode = 'Scan'
    $Invisible = $true
    $WithOrbit = $true
    $Repetitions = 1
    $checkRun = $null
    foreach ($path in @(
        $clientExe, $serverExe, "$game\GameAssembly.dll", "$game\UnityPlayer.dll", "$serverDir\SPTarkov.Server.Core.dll"
        "$db\globals.json", "$db\templates\locationServices.json", "$db\locations\base.json", "$db\templates\quests.json", "$db\templates\items.json"
        "$db\locations\factory4_day\base.json", "$game\BepInEx\patchers\sptushonka-prepatch.dll"
        "$game\NavTest\aaaaaaaaaaaaaaaaaaaaaaaa.json", "$game\BepInEx\config\BepInEx.cfg", "$game\BepInEx\config\xyz.drakia.waypoints.cfg"
        "$game\$pathingStageConfig"
        "$serverDir\SPT_Data\configs\http.json", "$client\DrakiaXYZ-Waypoints\DrakiaXYZ-Waypoints.dll"
        "$client\SAIN\SAIN.dll", "$client\DrakiaXYZ-BigBrain.dll", "$mods\Solarint-SAIN-ServerMod\SAINServerMod.dll"
        "$client\NavTest.PathingFixes\PathingFixes.dll", "$client\NavTest.Orbit\ORBIT.dll", "$mods\NavTest.Orbit\Orbit.Server.dll"
        "$mods\NavTest.Orbit\config.json", "$orbit\Directory.Build.props", "$orbit\Orbit\bin\5.0\Release\ORBIT.dll", "$orbit\Orbit.Server\bin\5.0\Release\net10.0\Orbit.Server.dll"
        "$orbit\testing\observer\bin\Release\net10.0\OrbitObserver.dll"
        "$project\testing\driver\bin\Release\net10.0\NavRaidDriver.dll", "$project\testing\Scanner\bin\Release\net10.0\NavScanner.dll"
        "$project\testing\catalog.py", "$project\testing\driver\launch.py", "$work\observers\Stock\RaidObserver.dll"
        "$project\bin\Release\PathingFixes.dll", "$project\bin\Release\fills\fill.json", "$project\bin\Release\rooms\room.json"
        foreach ($name in 'Core','Custom','SinglePlayer') { "$client\sptushonka\SPTushonka.$name.dll" }
    )) { New-FixtureFile $path (Split-Path $path -Leaf) }
    $profileId = 'aaaaaaaaaaaaaaaaaaaaaaaa'
    $profile = '{"info":{"username":"SAINTest","wipe":false},"characters":{"pmc":{"Info":{"Nickname":"SAINTest"},"_id":"aaaaaaaaaaaaaaaaaaaaaaaa"}}}'
    New-FixtureFile "$game\NavTest\$profileId.json" $profile
    New-FixtureFile "$serverDir\user\profiles\$profileId.json" ($profile + ' ')
    New-FixtureFile "$serverDir\user\profiles\backups\old.json" 'existing backup fixture'
    New-FixtureFile "$serverDir\user\sptSettings\Graphics.ini" '{"DisplaySettings":{"Display":0},"Stored":[]}'
    $testNavmesh = "$fixture\navmesh"
    New-FixtureFile "$testNavmesh\factory4-navmesh.bundle" 'Factory test fixture'
    New-FixtureFile "$testNavmesh\sandbox-navmesh.bundle" 'Ground Zero test fixture'
    foreach ($alias in 'factory4','sandbox') {
        $waypointsBundles[$alias] = (Get-FileHash -LiteralPath "$testNavmesh\$alias-navmesh.bundle").Hash
    }

    $functions = [System.Management.Automation.Language.Parser]::ParseFile("$PSScriptRoot\run.ps1", [ref]$null, [ref]$null).EndBlock.Statements |
        Where-Object { $_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -notin 'Invoke-PrivateRaid','Assert-PrivateRuntimeIdle' }
    New-FixtureFile "$project\testing\functions.ps1" (($functions | ForEach-Object { $_.Extent.Text }) -join "`n")
    . "$project\testing\functions.ps1"
    $launchTime = Get-Date
    $started = [pscustomobject]@{ Handle = 1; Path = $null; HasExited = $false; StartTime = $launchTime }
    $started | Add-Member -MemberType ScriptMethod -Name Refresh -Value { $this.Path = $clientExe }
    Assert-PrivateClient $started $launchTime
    $started.Path = "$fixture\Other.exe"
    Assert-StageFailure { Assert-PrivateClient $started $launchTime } 'Unexpected client executable path'
    $started.Path = $clientExe
    Assert-StageFailure { Assert-PrivateClient $started ($launchTime.AddSeconds(1)) } 'predates'
    $started.HasExited = $true
    Assert-StageFailure { Assert-PrivateClient $started $launchTime } 'exited'
    $preview = "$fixture\preview.jsonl"
    New-FixtureFile $preview '{"kind":"complete"}'
    Assert-StageFailure { Assert-RebuildResult $preview 'test' 'E8_yard' } 'Missing or unverified'
    $row = '{"kind":"rebuild","run":"test","target":"exit:E8_yard@0,0,0","status":"disconnected","sources":4,"removed":true}'
    New-FixtureFile $preview $row
    Assert-RebuildResult $preview 'test' 'E8_yard'
    Assert-StageFailure { Assert-RebuildResult $preview 'test' 'Pier Boat' } 'Missing or unverified'
    New-FixtureFile $preview ($row.Replace('true','false'))
    Assert-StageFailure { Assert-RebuildResult $preview 'test' 'E8_yard' } 'Missing or unverified'
    function Assert-PrivateRuntimeIdle {}
    function Invoke-PrivateRaid($Attempt, $MapId, $Repeat, $InputsHash) {
        $status = [ordered]@{
            run = Split-Path -Leaf $Attempt; map = $MapId; repeat = $Repeat; inputs = $InputsHash
            mode = $Mode; variant = $Variant; batch = $Batch; stack = $stackName; status = 'interrupted'; build = $build
        }
        Set-JsonFile (Join-Path $Attempt 'status.json') $status
        Assert-PrivateRaidInputs ([ordered]@{}) -Fresh
        if ($Repeat -eq $interruptRepeat) { throw 'Fixture raid interruption' }
        if ($generateConfig) { New-FixtureFile "$game\$pathingStageConfig" 'generated fixture config' }
        if ($generateOrbitSettings) {
            New-FixtureFile "$client\NavTest.Orbit\Config\Maps\Geometry.json" '{}'
            New-FixtureFile "$mods\NavTest.Orbit\presets\library.json" '{}'
        }
        if ($mutateCandidate) { New-FixtureFile "$client\NavTest.PathingFixes\new-file.txt" 'preserve new text' }
        $actual = @((Get-PrivateStageFiles $game).Name | Where-Object { $_ -in $providerNames } | Sort-Object)
        Assert-Fixture (($actual -join ',') -ceq (($matrix[$Navigation] | Sort-Object) -join ',')) "Wrong providers in $Navigation"
        if ($Navigation -in 'Waypoints','Combined') {
            Assert-Fixture ((Get-Content -Raw "$client\DrakiaXYZ-Waypoints\DrakiaXYZ-Waypoints.dll") -ceq 'updated port') 'Candidate Waypoints DLL missing'
            Assert-Fixture ($navigationBundle.alias -ceq 'factory4') 'Factory bundle alias changed'
            Assert-Fixture (Test-Path "$client\DrakiaXYZ-Waypoints\navmesh\factory4-navmesh.bundle") 'Factory bundle missing'
            Assert-Fixture (!(Test-Path "$client\DrakiaXYZ-Waypoints\navmesh\sandbox-navmesh.bundle")) 'Unrelated bundle staged'
        } else {
            Assert-Fixture (!(Test-Path "$client\DrakiaXYZ-Waypoints\navmesh")) 'Unexpected Waypoints bundle folder'
        }
        if (!$mutateCandidate) {
            New-FixtureFile "$game\BepInEx\RaidObserver\LowSettings\Graphics.ini" 'client output'
            Assert-StageFailure { Assert-PrivateRaidInputs ([ordered]@{}) } 'Private raid input changed'
            Assert-PrivateRaidInputs ([ordered]@{}) -AfterClient
        }
        return $status
    }

    Set-WarpGraphics
    Restore-PrivateProfile $location.map
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$serverDir\user\profiles\$profileId.json") -ceq $profile) 'Private profile did not reset with backups present'
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$serverDir\user\profiles\backups\old.json") -ceq 'existing backup fixture') 'Private profile backup changed'
    $highSeed = "$work\level-test\$profileId.json"
    New-FixtureFile $highSeed ($profile.Replace('"Info":', '"Quests":[{"status":1}],"Info":'))
    $HighLevelSeed = $highSeed
    $sandboxLevel = 21
    $sandboxExperience = 100
    Restore-PrivateProfile 'Sandbox_high'
    $highProfile = Get-Content -Raw "$serverDir\user\profiles\$profileId.json" | ConvertFrom-Json
    Assert-Fixture ($highProfile.characters.pmc.Quests.Count -eq 1 -and $highProfile.characters.pmc.Info.Level -eq 21) 'High level quest seed not used'
    Assert-Fixture ((Get-Content -Raw "$game\NavTest\$profileId.json") -ceq $profile) 'Default profile seed changed'
    Assert-StageFailure { Restore-PrivateProfile 'Sandbox' } 'high-level profile'
    $HighLevelSeed = "$serverDir\user\profiles\$profileId.json"
    Assert-StageFailure { Restore-PrivateProfile 'Sandbox_high' } 'high-level profile'
    $HighLevelSeed = $null
    Restore-PrivateProfile $location.map
    $original = Get-StageFingerprint $game
    $providerNames = @('PathingFixes.dll','DrakiaXYZ-Waypoints.dll','DrakiaXYZ-BigBrain.dll','SAIN.dll','SAINServerMod.dll','ORBIT.dll','Orbit.Server.dll','OrbitObserver.dll')
    $matrix = [ordered]@{
        Current = $providerNames; Stock = @(); Waypoints = @('DrakiaXYZ-Waypoints.dll')
        Pathing = @('PathingFixes.dll'); Combined = @('PathingFixes.dll','DrakiaXYZ-Waypoints.dll'); WaypointsOnly = @('DrakiaXYZ-Waypoints.dll')
    }
    New-FixtureFile "$fixture\candidate\DrakiaXYZ-Waypoints.dll" 'updated port'
    $hashes = @(foreach ($Navigation in $matrix.Keys) {
        $WithOrbit = $Navigation -eq 'Current'
        $WaypointsNavmesh = if ($Navigation -in 'Waypoints','Combined') { $testNavmesh }
        $WaypointsDll = if ($WaypointsNavmesh) { "$fixture\candidate\DrakiaXYZ-Waypoints.dll" }
        $workRoot = Join-Path $work $Navigation
        Assert-Fixture ((Invoke-PrivateMap $location) -eq 0) "Fixture run failed for $Navigation"
        Assert-Fixture ((Get-StageFingerprint $game) -ceq $original) "Original bytes changed after $Navigation"
        if ($Navigation -ne 'Current') { (Get-FileHash -LiteralPath "$workRoot\factory4_day\1\inputs.json").Hash }
    })
    $WaypointsDll = $null
    Assert-Fixture (@($hashes | Sort-Object -Unique).Count -eq 1) 'Fixed controls differ between navigation modes'
    $controls = Get-Content -Raw -LiteralPath "$work\Stock\factory4_day\1\inputs.json" | ConvertFrom-Json
    Assert-Fixture ($controls.fixed.settings.file -contains 'com.fums.pathingfixes.cfg') 'Pathing Fixes config absent from shared controls'
    Write-Output 'Six stacks staged and restored, with identical comparison controls'

    $night = Get-WaypointsStageBundle 'factory4_night' $testNavmesh
    $high = Get-WaypointsStageBundle 'Sandbox_high' $testNavmesh
    Assert-Fixture ($night.manifest.alias -ceq 'factory4' -and $high.manifest.alias -ceq 'sandbox') 'Shared aliases changed'
    New-FixtureFile "$testNavmesh\sandbox_high-navmesh.bundle" 'Unrecognized high-level conversion'
    Assert-StageFailure { Get-WaypointsStageBundle 'Sandbox_high' $testNavmesh } 'hash mismatch'
    Assert-Fixture ((Get-WaypointsStageBundle 'Sandbox' $testNavmesh).manifest.alias -ceq 'sandbox') 'Low map switched to high'
    Assert-StageFailure { Get-WaypointsStageBundle Woods $testNavmesh } 'Missing matching Waypoints bundle'
    New-FixtureFile "$testNavmesh\factory4-navmesh.bundle" 'Wrong file'
    Assert-StageFailure { Get-WaypointsStageBundle 'factory4_day' $testNavmesh } 'hash mismatch'
    New-FixtureFile "$testNavmesh\bigmap-navmesh.bundle" 'Unrecognized Customs conversion'
    Assert-StageFailure { Get-WaypointsStageBundle 'bigmap' $testNavmesh } 'hash mismatch'
    Assert-StageFailure { Get-WaypointsStageBundle 'Factory' $testNavmesh } 'No pinned Waypoints bundle alias'

    $trialRoot = "$work\trial"
    $trial = @{ directory = $trialRoot; identity = @{} }
    $trialStage = @{ "$clientStageRoot\NavTest.PathingFixes" = @("$project\bin\Release\PathingFixes.dll", "$project\bin\Release\fills") }
    foreach ($ext in 'bundle','json') {
        $file = "$trialRoot\fills\interchange-navmesh.$ext"
        New-FixtureFile $file "candidate $ext"
        $key = if ($ext -eq 'bundle') { 'bundle' } else { 'manifest' }
        $trial.identity[$key] = (Get-FileHash -LiteralPath $file).Hash
        New-FixtureFile "$project\bin\Release\fills\interchange-navmesh.$ext" "original $ext"
    }
    Set-NavigationStage $game $trialStage -Trial $trial
    foreach ($ext in 'bundle','json') {
        Assert-Fixture ((Get-Content -Raw -LiteralPath "$client\NavTest.PathingFixes\fills\interchange-navmesh.$ext") -ceq "candidate $ext") 'Missing staged candidate'
        Assert-Fixture ((Get-Content -Raw -LiteralPath "$project\bin\Release\fills\interchange-navmesh.$ext") -ceq "original $ext") 'Build input changed'
    }
    Restore-NavigationStage $game
    New-FixtureFile "$trialRoot\fills\interchange-navmesh.bundle" 'tampered'
    Assert-StageFailure { Set-NavigationStage $game $trialStage -Trial $trial } 'Mismatched Interchange trial'
    Assert-Fixture (!(Test-Path -LiteralPath "$game\NavTest\stage-active")) 'Dirty trial stage'
    $deploy = [ordered]@{
        "$clientStageRoot\NavTest.PathingFixes" = @("$project\bin\Release\PathingFixes.dll")
        "$serverStageRoot\NavTest.Orbit" = @()
    }
    Assert-StageFailure {
        Set-NavigationStage $game $deploy -BeforeMove { param($target) if ($target -like '*Orbit') { throw 'Fixture interruption' } }
    } 'Fixture interruption'
    Assert-Fixture ((Get-StageFingerprint $game) -ceq $original) 'Failed transition changed original bytes'
    $childScript = "$fixture\interrupted-stage.ps1"
    New-FixtureFile $childScript @'
param($Helper, $Runtime, $Pathing)
$ErrorActionPreference = 'Stop'
. $Helper
$deploy = [ordered]@{
    "$clientStageRoot\NavTest.PathingFixes" = @($Pathing)
    "$serverStageRoot\NavTest.Orbit" = @()
}
Set-NavigationStage $Runtime $deploy -BeforeMove { param($target) if ($target -like '*Orbit') { [Environment]::Exit(76) } }
'@
    $paths = $childScript, "$PSScriptRoot\stage.ps1", $game, "$project\bin\Release\PathingFixes.dll"
    $arguments = @('-NoProfile','-File') + @($paths | ForEach-Object { '"' + $_ + '"' })
    $child = Start-Process (Get-Process -Id $PID).Path -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    Assert-Fixture ($child.ExitCode -eq 76) 'Fixture did not hard-stop during stage transition'
    Assert-Fixture (!(Test-Path "$mods\NavTest.Orbit")) 'Replacement stage failed'
    Restore-NavigationStage $game
    Restore-NavigationStage $game
    Assert-Fixture ((Get-StageFingerprint $game) -ceq $original) 'Restart recovery changed original bytes'

    $mapTarget = 'SPT_Runtime\SPT_Data\database\locations\factory4_day\base.json'
    $serviceTarget = 'SPT_Runtime\SPT_Data\database\templates\locationServices.json'
    New-FixtureFile $childScript @'
param($Helper, $Runtime, $Map, $Services)
$ErrorActionPreference = 'Stop'
. $Helper
$overrides = [ordered]@{}
$overrides[$Map] = 'changed map'
$overrides[$Services] = 'changed BTR'
Set-PrivateOverrides $Runtime $overrides -AfterApply { param($target) if ($target -eq $Services) { [Environment]::Exit(77) } }
'@
    $paths = $childScript, "$PSScriptRoot\stage.ps1", $game, $mapTarget, $serviceTarget
    $arguments = @('-NoProfile','-File') + @($paths | ForEach-Object { '"' + $_ + '"' })
    $child = Start-Process (Get-Process -Id $PID).Path -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    Assert-Fixture ($child.ExitCode -eq 77) 'Fixture did not hard-stop after applying overrides'
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$game\$mapTarget") -ceq 'changed map') 'Map override was never installed'
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$game\$serviceTarget") -ceq 'changed BTR') 'BTR override was never installed'
    New-FixtureFile "$game\$mapTarget" 'unexpected modification'
    Assert-StageFailure { Restore-PrivateOverrides $game } 'Unverified private override state'
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$game\$mapTarget") -ceq 'unexpected modification') 'Unexpected override bytes were overwritten'
    New-FixtureFile "$game\$mapTarget" 'changed map'
    Restore-PrivateOverrides $game
    Restore-PrivateOverrides $game
    Assert-Fixture ((Get-StageFingerprint $game) -ceq $original) 'Hard-stop override recovery changed original bytes'

    New-FixtureFile "$game\BepInEx\patchers\unexpected.txt"
    Assert-StageFailure { Set-NavigationStage $game $deploy } 'Unexpected private patcher set'
    Remove-Item -LiteralPath "$game\BepInEx\patchers\unexpected.txt"

    New-FixtureFile "$client\unknown.txt" 'unowned fixture input'
    Assert-StageFailure { Set-NavigationStage $game $deploy } 'Unexpected private plugin input'
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$client\unknown.txt") -ceq 'unowned fixture input') 'Unowned file changed'
    Remove-Item -LiteralPath "$client\unknown.txt"
    Copy-Item -LiteralPath "$client\DrakiaXYZ-Waypoints\DrakiaXYZ-Waypoints.dll" -Destination "$client\SAIN\DrakiaXYZ-Waypoints.dll"
    Assert-StageFailure { Set-NavigationStage $game $deploy } 'Unexpected private plugin binary'
    Remove-Item -LiteralPath "$client\SAIN\DrakiaXYZ-Waypoints.dll"
    $outside = "$fixture\outside"
    New-FixtureFile "$outside\sentinel" 'fixture sentinel'
    $junction = "$client\NavTest.PathingFixes\linked"
    $null = New-Item -ItemType Junction -Path $junction -Target $outside
    try {
        Assert-StageFailure { Set-NavigationStage $game $deploy } 'Unexpected link'
        Assert-Fixture ((Get-Content -Raw -LiteralPath "$outside\sentinel") -ceq 'fixture sentinel') 'Linked input changed'
    } finally { [IO.Directory]::Delete($junction) }
    Assert-Fixture ((Get-StageFingerprint $game) -ceq $original) 'Rejected inputs changed original bytes'

    $Navigation = 'Stock'
    $WithOrbit = $false
    $WaypointsNavmesh = $null
    $workRoot = "$work\resume"
    $Repetitions = 2
    $interruptRepeat = 2
    Assert-StageFailure { Invoke-PrivateMap $location } 'Fixture raid interruption'
    $attempts = @(Get-ChildItem -LiteralPath $workRoot -Filter 'status.json' -Recurse -File | ForEach-Object {
        Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
    } | Sort-Object repeat)
    Assert-Fixture ($attempts.Count -eq 2 -and $attempts[0].status -eq 'complete' -and $attempts[1].status -eq 'interrupted') 'Interrupted repetition affected completion records'
    Assert-Fixture ((Get-StageFingerprint $game) -ceq $original) 'Interrupted attempt did not restore original bytes'

    $stageOriginal = Get-StageFingerprint $client
    Set-NavigationStage $game $deploy
    $changes = [ordered]@{}
    $changes[$mapTarget] = 'changed map'
    Set-PrivateOverrides $game $changes
    New-FixtureFile "$game\$mapTarget" 'unexpected modification'
    Assert-StageFailure { Restore-PrivateRun } 'Unverified private override state'
    Assert-Fixture ((Get-StageFingerprint $client) -ceq $stageOriginal) 'Rejected override prevented plugin restore'
    New-FixtureFile "$game\$mapTarget" 'changed map'
    Restore-PrivateRun

    Set-NavigationStage $game $deploy
    Set-PrivateOverrides $game $changes
    New-FixtureFile "$client\NavTest.PathingFixes\new-file.txt" 'other staged text'
    Assert-StageFailure { Assert-ActiveNavigationStage $game } 'Unexpected change to staged private input'
    Assert-StageFailure { Restore-PrivateRun } 'Unexpected changes to staged files preserved'
    Assert-Fixture ((Get-Content -Raw -LiteralPath "$game\$mapTarget") -ceq 'base.json') 'Changed candidate prevented override restore'
    Assert-Fixture ((Get-StageFingerprint $client) -ceq $stageOriginal) 'Changed staged tree prevented original restore'

    $Navigation = 'Pathing'
    $workRoot = "$work\mutated-candidate"
    $Repetitions = 1
    $interruptRepeat = $null
    $mutateCandidate = $true
    Assert-StageFailure { Invoke-PrivateMap $location } 'Unexpected changes to staged files preserved'
    $attempt = Get-ChildItem -LiteralPath $workRoot -Filter 'status.json' -Recurse -File
    Assert-Fixture ((Get-Content -Raw -LiteralPath $attempt.FullName | ConvertFrom-Json).status -eq 'interrupted') 'Mutated stage counted as complete'
    $preserved = @(Get-ChildItem -LiteralPath "$game\NavTest" -Filter 'new-file.txt' -Recurse -File | ForEach-Object {
        Get-Content -Raw -LiteralPath $_.FullName
    })
    Assert-Fixture ($preserved -contains 'preserve new text' -and $preserved -contains 'other staged text') 'Changed staged file was lost'
    $mutateCandidate = $false

    Remove-Item -LiteralPath "$game\$pathingStageConfig"
    $Navigation = 'Pathing'
    $workRoot = "$work\generated-config"
    $Repetitions = 1
    $interruptRepeat = $null
    $generateConfig = $true
    Assert-Fixture ((Invoke-PrivateMap $location) -eq 0) 'Fixture generated config run failed'
    Assert-Fixture (!(Test-Path -LiteralPath "$game\$pathingStageConfig")) 'A generated config changed the fixed baseline'
    $Navigation = 'Current'
    $WithOrbit = $true
    $workRoot = "$work\generated-orbit-settings"
    $generateConfig = $false
    $generateOrbitSettings = $true
    Assert-Fixture ((Invoke-PrivateMap $location) -eq 0) 'Expected ORBIT settings caused a false failure'
    Write-Output 'Profile backups, patcher set, hard-stop recovery, independent teardown, contamination checks, and generated settings checked'
} finally {
    Remove-StageTree $testRoot $fixture
}
