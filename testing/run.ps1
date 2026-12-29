param(
    [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_]+$')][string]$Map,
    [Parameter(Mandatory)][ValidateSet('Scan','Walk','Populated')][string]$Mode,
    [Parameter(Mandatory)][ValidateSet('Reference','Candidate')][string]$Variant,
    [ValidateSet('Current','Stock','Waypoints','Pathing','Combined','WaypointsOnly')][string]$Navigation = 'Current',
    [string]$WaypointsNavmesh,
    [string]$WaypointsDll,
    [string]$HighLevelSeed,
    [ValidateSet('Shorl_V-Ex','Lighthouse_pass','Pier Boat','E8_yard','Coastal_South_Road','Scav_Coastal_South')][string]$RebuildTarget,
    [scriptblock]$CheckRun,
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$')][string]$Batch = (Get-Date -Format 'yyyyMMdd-HHmmss'),
    [ValidateRange(1,20)][int]$Repetitions = 1,
    [ValidateRange(120,3600)][int]$TimeoutSeconds = 1200,
    [ValidateRange(2,1800)][int]$PopulatedSamples = 90,
    [string]$Walks,
    [string]$Focus,
    [string]$CandidateManifest,
    [ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$CandidateHash,
    [string]$BotTrial,
    [switch]$WithOrbit,
    [switch]$Invisible = $true,
    [switch]$ForceRat,
    [switch]$ChanceExtracts,
    [switch]$SoloPmcs,
    [ValidatePattern('^[a-zA-Z0-9_]+$')][string]$ExcludeMap
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\stage.ps1"
$game = Join-Path $PSScriptRoot 'runtime'
$work = Join-Path $PSScriptRoot 'work'
$serverDir = "$game\SPT_Runtime"
$serverExe = "$serverDir\SPT.Server.exe"
$clientExe = "$game\EscapeFromTarkov.exe"
$port = 17698
$ready = Get-SafeStageItem "$game\NavTest\ready"
if (!$ready -or $ready.PSIsContainer -or (Get-Content -Raw -LiteralPath $ready.FullName) -cne 'SPT 5.0.0 EFT 48982') {
    throw 'Expected the prepared private runtime'
}
foreach ($path in $clientExe, $serverExe, "$serverDir\SPTarkov.Server.Core.dll", "$serverDir\SPT_Data\configs\http.json") {
    $item = Get-SafeStageItem $path
    if (!$item -or $item.PSIsContainer) { throw "Missing private runtime input $path" }
}
if ((Get-Item -LiteralPath $clientExe).VersionInfo.FilePrivatePart -ne 48982 -or
    [Reflection.AssemblyName]::GetAssemblyName("$serverDir\SPTarkov.Server.Core.dll").Version -ne [version]'5.0.0.0') {
    throw 'Expected EFT build 48982 and SPT 5.0.0'
}
$http = Get-Content -Raw -LiteralPath "$serverDir\SPT_Data\configs\http.json" | ConvertFrom-Json
if ($http.ip -ne '127.0.0.1' -or $http.backendIp -ne '127.0.0.1' -or $http.port -ne $port -or $http.backendPort -ne $port) {
    throw 'Expected a server bound to the private loopback endpoint'
}

function Set-JsonFile([string]$Path, $Value) {
    $temporary = "$Path.tmp"
    $null = Get-SafeStageItem $Path
    $null = Get-SafeStageItem $temporary
    [IO.File]::WriteAllText($temporary, (ConvertTo-Json -InputObject $Value -Depth 20 -Compress) + "`n")
    [IO.File]::Move($temporary, $Path, $true)
}

function Get-TextHash([string]$Text) {
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($Text)))
}

function Get-QuestSnapshot([string]$Path) {
    $pmc = (Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -AsHashtable -DateKind String).characters.pmc
    if ($pmc.Info.Nickname -cne 'SAINTest' -or $null -eq $pmc.Quests) { throw 'Missing private quest state' }
    $quests = @($pmc.Quests | Sort-Object qid | ForEach-Object {
        [ordered]@{ id = $_.qid; status = $_.status; conditions = @($_.completedConditions | Sort-Object) }
    })
    ConvertTo-Json -InputObject ([ordered]@{ quests = $quests; notes = $pmc.QuestNotes }) -Depth 20 -Compress
}

function Get-FileManifest([IO.FileInfo[]]$Files) {
    $Files | Sort-Object FullName -Unique | ForEach-Object {
        [ordered]@{ file = [IO.Path]::GetRelativePath($game, $_.FullName).Replace('\','/'); sha256 = (Get-FileHash -LiteralPath $_.FullName).Hash }
    }
}

function Get-StackJson([IO.FileInfo[]]$Plugins) {
    $files = @(Get-FileManifest ($Plugins | Where-Object { $_.Extension -in '.dll','.bundle','.json' -and
        $_.FullName -notmatch '[\\/](cache|ClientData)[\\/]' }))
    ConvertTo-Json -InputObject $files -Depth 5 -Compress
}

function Get-SettingsHash([string]$Path) {
    $item = Get-SafeStageItem $Path
    if (!$item) { return }
    if ($item.PSIsContainer) { throw "Unexpected settings directory $Path" }
    $values = (Get-Content -LiteralPath $item.FullName).Trim() | Where-Object { $_ -and !($_.StartsWith('#')) }
    Get-TextHash ($values -join "`n")
}

function Assert-PrivateRaidInputs([System.Collections.IDictionary]$Overrides, [switch]$Fresh, [switch]$AfterClient) {
    Assert-ActiveNavigationStage $game
    if ($AfterClient) { Set-WarpGraphics }
    $activePlugins = @(Get-PrivateStageFiles $game)
    if ($Fresh -and (Get-StackJson $activePlugins) -cne $stackJson) { throw 'Private plugin manifest changed before launch' }
    foreach ($entry in @($fixedInputs.files) + @($inputs.mapFiles)) {
        $relative = $entry.file.Replace('/','\')
        $expectedHash = if ($Overrides.Contains($relative)) { Get-TextHash $Overrides[$relative] } else { $entry.sha256 }
        $item = Get-SafeStageItem (Join-Path $game $relative)
        if (!$item -or $item.PSIsContainer -or (Get-FileHash -LiteralPath $item.FullName).Hash -cne $expectedHash) {
            throw "Private raid input changed $relative"
        }
    }
    foreach ($relative in $Overrides.Keys) {
        $path = Get-OverridePath $game $relative
        if ((Get-FileHash -LiteralPath $path).Hash -cne (Get-TextHash $Overrides[$relative])) {
            throw "Private raid override changed $relative"
        }
    }
    foreach ($setting in $settings) {
        if ((Get-SettingsHash "$game\BepInEx\config\$($setting.file)") -cne $setting.sha256) {
            throw "Private raid settings changed $($setting.file)"
        }
    }
    if ((Get-FileHash -LiteralPath $seeds[0].FullName).Hash -cne $fixedInputs.seedSha256) { throw 'Private raid seed changed' }
}

function Wait-Desktop1 {
    $deadline = (Get-Date).AddMinutes(5)
    $desktop2 = [guid]::Empty
    do {
        Confirm-RunRequested
        $view = Get-ItemProperty -LiteralPath 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops'
        if ($view.VirtualDesktopIDs.Length -lt 32) { throw 'Desktop 2 is unavailable' }
        $target = [guid]::new([byte[]]$view.VirtualDesktopIDs[16..31])
        if ($desktop2 -eq [guid]::Empty) { $desktop2 = $target }
        if ($target -ne $desktop2) { throw 'Desktop 2 changed while waiting' }
        if ($view.CurrentVirtualDesktop.Length -eq 16 -and
            [guid]::new([byte[]]$view.CurrentVirtualDesktop) -eq [guid]::new([byte[]]$view.VirtualDesktopIDs[0..15])) {
            return $desktop2
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)
    throw 'Timed out waiting for Desktop 1'
}

function Get-PrivateProfileSeed([string]$MapId) {
    $seeds = @(Get-ChildItem -LiteralPath "$game\NavTest" -Filter '*.json' -File | Where-Object BaseName -Match '^[0-9a-f]{24}$')
    if (!$HighLevelSeed) { return $seeds }
    $seed = Get-SafeStageItem $HighLevelSeed
    if ($MapId -ne 'Sandbox_high' -or $seeds.Count -ne 1 -or !$seed -or $seed.PSIsContainer -or
        $seed.Name -cne $seeds[0].Name -or !$seed.FullName.StartsWith("$work\", [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Use a matching disposable high-level profile under testing/work for Sandbox_high only'
    }
    return $seed
}

function Restore-PrivateProfile([string]$MapId) {
    $seeds = @(Get-PrivateProfileSeed $MapId)
    $profileDir = "$serverDir\user\profiles"
    $profiles = @(Get-SafeStageTree (Get-SafeStageItem $profileDir) |
        Where-Object { !$_.PSIsContainer -and $_.Extension -eq '.json' -and $_.DirectoryName -eq $profileDir })
    if ($seeds.Count -ne 1 -or $profiles.Count -ne 1 -or $seeds[0].Name -cne $profiles[0].Name) {
        throw 'Expected the isolated SAINTest seed and exactly one matching profile'
    }
    foreach ($file in $seeds[0], $profiles[0]) {
        $null = Get-SafeStageItem $file.FullName
        $profile = Get-Content -Raw -LiteralPath $file.FullName | ConvertFrom-Json -AsHashtable
        if ($profile.info.username -cne 'SAINTest' -or $profile.info.wipe -ne $false -or
            $profile.characters.pmc.Info.Nickname -cne 'SAINTest' -or $profile.characters.pmc._id -cne $file.BaseName) {
            throw 'Unexpected profile identity or wipe request'
        }
    }
    Copy-Item -LiteralPath $seeds[0].FullName -Destination $profiles[0].FullName -Force
    if ($MapId -eq 'Sandbox_high') {
        $profile = Get-Content -Raw -LiteralPath $profiles[0].FullName | ConvertFrom-Json -AsHashtable -DateKind String
        $profile.characters.pmc.Info.Level = $sandboxLevel
        $profile.characters.pmc.Info.Experience = $sandboxExperience
        $profile | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $profiles[0].FullName -Encoding utf8NoBOM
    }
}

function Assert-RebuildResult([string]$Path, [string]$Run, [string]$Target) {
    $rows = @(Select-String -LiteralPath $Path -SimpleMatch '"kind":"rebuild"' | ForEach-Object { $_.Line | ConvertFrom-Json })
    if ($rows.Count -ne 1 -or $rows[0].run -cne $Run -or !$rows[0].status -or
        ($rows[0].target -cne $Target -and !$rows[0].target.StartsWith("exit:$Target@", [StringComparison]::Ordinal)) -or
        ($null -ne $rows[0].sources -and $rows[0].removed -ne $true)) {
        throw 'Missing or unverified rebuild result'
    }
}

function Set-WarpGraphics {
    $low = "$game\BepInEx\RaidObserver\LowSettings"
    $null = Get-SafeStageTree (Get-SafeStageItem $low)
    New-Item -ItemType Directory -Path $low -Force | Out-Null
    Get-ChildItem -LiteralPath "$serverDir\user\sptSettings" -File -Filter '*.ini' | Copy-Item -Destination $low -Force
    $path = Join-Path $low 'Graphics.ini'
    $gfx = Get-Content -Raw -LiteralPath $path | ConvertFrom-Json -AsHashtable
    $display = $gfx.DisplaySettings
    $display.FullScreenMode = 3
    $display.Resolution = [ordered]@{Width=800; Height=600}
    $display.AspectRatio = [ordered]@{X=4; Y=3}
    foreach ($stored in $gfx.Stored | Where-Object Index -eq $display.Display) {
        $stored.WindowResolution = $display.Resolution
        $stored.WindowAspectRatio = $display.AspectRatio
    }
    $minimum = [ordered]@{
        GraphicsQuality=$null; TextureQuality=0; ShadowsQuality=0; CloudsQuality='Low'
        LodBias=2.0; OverallVisibility=400.0; VSync=$false; LobbyFramerate=30; GameFramerate=60
        DisableGameFramerateLimit=$false; NVidiaReflex='Off'; AntiAliasing='None'
        SuperSampling='DownX05'; SuperSamplingFactor=0.5; AnisotropicFiltering='Disable'
        Ssao='Off'; SSR='Off'; VolumetricLight='Off'; Sharpen=0.0; HighQualityFog=$false
        GrassShadow=$false; ChromaticAberrations=$false; Noise=$false; ZBlur=$false
        HighQualityColor=$false; DLSSMode='Off'; FSR2Mode='Off'; FSR3Mode='Off'
        DLSSEnabled=$false; FSR2Enabled=$false; FSR3Enabled=$false
    }
    foreach ($key in $minimum.Keys) { $gfx[$key] = $minimum[$key] }
    Set-JsonFile $path $gfx
}

function Assert-PrivateClient($Process, [datetime]$Launched) {
    [void]$Process.Handle
    for ($retry = 0; $retry -le 20; $retry++) {
        if ($Process.HasExited) { throw 'Private client exited during startup' }
        $path = $Process.Path
        if ($path -and $path -ne $clientExe) { throw 'Unexpected client executable path' }
        if ($path -and $Process.StartTime) {
            if ($Process.StartTime -lt $Launched) { throw 'Client process predates the private launch' }
            return
        }
        if ($retry -eq 20) { throw 'Private client identity unavailable' }
        Start-Sleep -Milliseconds 100
        $Process.Refresh()
    }
}

function Assert-PrivateRuntimeIdle {
    if ((Get-Process EscapeFromTarkov -ErrorAction SilentlyContinue) -or
        (Get-Process SPT.Server -ErrorAction SilentlyContinue | Where-Object { !$_.Path -or $_.Path -eq $serverExe }) -or
        [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
        throw 'Close EFT and the private server before staging the build'
    }
}

function Restore-PrivateRun {
    if ((Get-SafeStageItem "$game\NavTest\stage-active") -or (Get-SafeStageItem "$game\NavTest\overrides-active")) {
        Assert-PrivateRuntimeIdle
        try { Restore-PrivateOverrides $game }
        finally { Restore-NavigationStage $game }
    }
}

function Confirm-RunRequested {
    if ($CheckRun) {
        foreach ($result in @(& $CheckRun)) {
            if ($result -is [bool] -and !$result) { throw 'Private run stopped by supervisor' }
        }
    }
}

function Set-PrivateStack($Bundle) {
    Assert-PrivateRuntimeIdle
    $workspace = Split-Path $PSScriptRoot
    $sibling = Split-Path $workspace
    $orbit = Join-Path $sibling 'orbit-spt5'
    $orbitSource = if ($Variant -eq 'Reference') { "$orbit\work\reference" } else { $orbit }
    $pathingSource = if ($Variant -eq 'Reference') { "$PSScriptRoot\reference" } else { $workspace }
    $client = $clientStageRoot
    $mods = $serverStageRoot
    $probe = if ($ForceRat) { 'Mixer' } elseif ($Mode -eq 'Populated' -and $expectedStack.sain) { 'Sain' } else { 'Stock' }
    $observer = "$work\observers\$probe\RaidObserver.dll"
    $deploy = [ordered]@{
        "$client\NavTest.PathingFixes" = @()
        "$client\NavTest.Driver" = @("$PSScriptRoot\driver\bin\Release\net10.0\NavRaidDriver.dll")
        "$client\NavTest.RaidObserver" = @($observer)
        "$client\NavTest.Scanner" = @()
        "$client\NavTest.Orbit" = @()
        "$client\NavTest.OrbitObserver" = @()
        "$client\NavTest.Mixer" = @()
        "$mods\NavTest.Orbit" = @()
    }
    if ($expectedStack.pathing) {
        $deploy["$client\NavTest.PathingFixes"] = @("$pathingSource\bin\Release\PathingFixes.dll", "$pathingSource\bin\Release\fills", "$pathingSource\bin\Release\rooms")
    }
    if ($Navigation -ne 'Current') {
        $pathingConfig = Get-SafeStageItem (Join-Path $game $pathingStageConfig)
        if ($pathingConfig.PSIsContainer) { throw 'Unexpected Pathing Fixes configuration directory' }
        $deploy[$pathingStageConfig] = @()
        if ($pathingConfig) { $deploy[$pathingStageConfig] = @($pathingConfig.FullName) }
    }
    if (!$expectedStack.sain) {
        $deploy["$client\SAIN"] = @()
        $deploy["$client\DrakiaXYZ-BigBrain.dll"] = @()
        $deploy["$client\DrakiaXYZ-BigBrain-LICENSE.txt"] = @()
        $deploy["$mods\Solarint-SAIN-ServerMod"] = @()
    }
    $waypoints = Join-Path $game $waypointsStagePath
    if (!$expectedStack.waypoints) {
        $deploy[$waypointsStagePath] = @()
    } elseif ($Navigation -ne 'Current' -or $Bundle -or (Get-SafeStageItem "$waypoints\navmesh")) {
        $dll = if ($WaypointsDll) { Get-SafeStageItem $WaypointsDll } else { Get-SafeStageItem "$waypoints\DrakiaXYZ-Waypoints.dll" }
        if (!$dll -or $dll.PSIsContainer -or $dll.Name -cne 'DrakiaXYZ-Waypoints.dll') { throw 'Expected DrakiaXYZ-Waypoints.dll' }
        $deploy[$waypointsStagePath] = @($dll.FullName)
        foreach ($asset in 'LICENSE','mesh','points') {
            if (Get-SafeStageItem "$waypoints\$asset") { $deploy[$waypointsStagePath] += "$waypoints\$asset" }
        }
    }
    if ($Mode -ne 'Populated') {
        $deploy["$client\NavTest.Scanner"] = @("$PSScriptRoot\Scanner\bin\Release\net10.0\NavScanner.dll")
    }
    if ($WithOrbit) {
        $output = if (Test-Path -LiteralPath "$orbitSource\Directory.Build.props") { 'bin\5.0\Release' } else { 'bin\Release' }
        $deploy["$client\NavTest.Orbit"] = @("$orbitSource\Orbit\$output\ORBIT.dll")
        $deploy["$client\NavTest.OrbitObserver"] = @("$orbit\testing\observer\bin\Release\net10.0\OrbitObserver.dll")
        $deploy["$mods\NavTest.Orbit"] = @("$orbitSource\Orbit.Server\$output\net10.0\Orbit.Server.dll")
    }
    if ($ForceRat) {
        if (!$expectedStack.sain) { throw 'Mixer trial requires staged SAIN' }
        $archive = "$sibling\sain-personality-mixer-spt5\dist\SAIN-Personality-Mixer-1.0.0-SPT5-48982.zip"
        $expected = ((Get-Content -LiteralPath "$archive.sha256" -Raw) -split '\s+')[0]
        if ((Get-FileHash -LiteralPath $archive).Hash -ne $expected) { throw 'Mixer package hash mismatch' }
        $mixer = "$work\SAINPersonalityMixer.dll"
        $null = Get-SafeStageItem $mixer
        $zip = [IO.Compression.ZipFile]::OpenRead($archive)
        try {
            $binary = $zip.GetEntry('BepInEx/plugins/SAINPersonalityMixer/SAINPersonalityMixer.dll')
            [IO.Compression.ZipFileExtensions]::ExtractToFile($binary, $mixer, $true)
        } finally { $zip.Dispose() }
        $deploy["$client\NavTest.Mixer"] = @($mixer)
        $config = @(
            '[1. General]', 'Enabled = true', 'Log assignments = true', '', '[2. Personality chances]',
            'Normal = 0', 'Chad = 0', 'Wreckless = 0', 'Rat = 100', 'Snapping Turtle = 0', 'Coward = 0', 'Timmy = 0', 'GigaChad = 0'
        )
        $mixerConfig = "$work\com.chazut.sainpersonalitymixer.cfg"
        $null = Get-SafeStageItem $mixerConfig
        Set-Content -LiteralPath $mixerConfig -Value $config -Encoding utf8NoBOM
        $deploy[$mixerStageConfig] = @($mixerConfig)
    }
    Set-NavigationStage $game $deploy $Bundle -Trial $fillTrial
}

function Copy-ObserverEvidence([string]$Attempt) {
    $clientLog = "$game\BepInEx\LogOutput.log"
    if (Test-Path -LiteralPath $clientLog) { Copy-Item -LiteralPath $clientLog -Destination (Join-Path $Attempt 'client.log') }
    $reference = Join-Path $Attempt 'observer.path'
    if (!(Test-Path -LiteralPath $reference)) { return }
    $capture = [IO.File]::ReadAllText($reference)
    $directory = "$game\BepInEx\RaidObserver"
    if ((Split-Path $capture) -ne $directory -or (Split-Path -Leaf $capture) -notmatch '^\d{8}-\d{6}-\d{3}-\d+\.jsonl$') {
        throw 'Unexpected observer capture path'
    }
    Copy-Item -LiteralPath $capture -Destination (Join-Path $Attempt 'observer.jsonl')
    foreach ($extension in '.sain','.bots','.vision','.weapons') {
        $other = [IO.Path]::ChangeExtension($capture, $extension)
        if (Test-Path -LiteralPath $other) { Copy-Item -LiteralPath $other -Destination (Join-Path $Attempt "observer$extension") }
    }
}

function Invoke-PrivateRaid([string]$Attempt, [string]$MapId, [int]$Repeat, [string]$InputsHash) {
    $feed = Join-Path $Attempt 'orbit.jsonl'
    $scan = Join-Path $Attempt 'scan.jsonl'
    $catalog = Join-Path $Attempt 'catalog.jsonl'
    $trace = Join-Path $Attempt 'driver.log'
    $request = Join-Path $Attempt 'request.json'
    $identity = Split-Path -Leaf $Attempt
    $status = [ordered]@{
        run = $identity; map = $MapId; mode = $Mode; variant = $Variant; status = 'interrupted'; build = $build
        batch = $Batch; stack = $stackName; repeat = $Repeat; inputs = $InputsHash
        navigation = $Navigation; navigationBundle = $navigationBundle; waypointsConfig = $waypointsConfig
    }
    if ($Focus) { $status.focus = $focusRequests }
    if ($fillTrial) { $status.candidateManifest = $fillTrial.identity }
    Set-JsonFile (Join-Path $Attempt 'status.json') $status
    $server = $client = $null
    try {
        [IO.File]::WriteAllText($feed, '')
        $payload = [ordered]@{
            run = $identity; map = $MapId; mode = $Mode; variant = $Variant; world = 1; output = $scan
            profile = 'SAINTest'; build = $build; expectedStack = $expectedStack; timeoutSeconds = $TimeoutSeconds
            populatedSamples = $PopulatedSamples; batch = $Batch; stack = $stackName; repeat = $Repeat; inputs = $InputsHash
            invisible = [bool]$Invisible; navigation = $Navigation; navigationBundle = $navigationBundle; waypointsConfig = $waypointsConfig
        }
        if ($WithOrbit) { $payload.feed = $feed }
        if ($null -ne $walkRequests) { $payload.walks = $walkRequests }
        if ($Focus) { $payload.focus = $focusRequests }
        if ($fillTrial) { $payload.candidateManifest = $fillTrial.identity }
        if ($RebuildTarget) { $payload.rebuild_target = $RebuildTarget }
        if ($null -ne $botTrialRequest) { $payload.botTrial = $botTrialRequest }
        if ((Get-Process EscapeFromTarkov -ErrorAction SilentlyContinue) -or
            (Get-Process SPT.Server -ErrorAction SilentlyContinue | Where-Object Path -eq $serverExe) -or
            [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
            throw 'Private launch requires EFT closed and its server port free'
        }
        $overrides = [ordered]@{}
        if ($ChanceExtracts -or $SoloPmcs) {
            $overrides[$mapTarget] = $overrideText
            $mapHash = Get-TextHash $overrideText
            if ($ChanceExtracts) { $status.chanceExtracts = $mapHash }
            if ($SoloPmcs) { $status.soloPmcs = $mapHash }
        }
        $serviceTarget = 'SPT_Runtime\SPT_Data\database\templates\locationServices.json'
        $serviceFile = Get-OverridePath $game $serviceTarget
        $services = Get-Content -Raw -LiteralPath $serviceFile | ConvertFrom-Json -AsHashtable
        $btr = $services.BTRServerSettings
        if ($Mode -ne 'Populated' -and $btr.ServerMapBTRSettings.Contains($MapId)) {
            $btr.ChanceSpawn = 0
            $btr.ServerMapBTRSettings[$MapId].ChanceSpawn = 0
            $overrides[$serviceTarget] = (ConvertTo-Json -InputObject $services -Depth 20 -Compress) + "`n"
            $status.locationServices = Get-TextHash $overrides[$serviceTarget]
        }
        Set-PrivateOverrides $game $overrides
        if ($Mode -ne 'Populated') {
            & python -B "$PSScriptRoot\catalog.py" --runtime $game --map $MapId --output $catalog | Write-Host
            if ($LASTEXITCODE) { throw 'Map catalogue failed' }
            $payload.catalog = $catalog
        }
        Set-JsonFile $request $payload
        $desktop = Wait-Desktop1
        Restore-PrivateProfile $MapId
        $null = Get-SafeStageTree (Get-SafeStageItem "$game\test-home")
        Assert-PrivateRaidInputs $overrides -Fresh
        Confirm-RunRequested
        $server = Start-Process -FilePath $serverExe -WorkingDirectory $serverDir -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $Attempt 'server.log') -RedirectStandardError (Join-Path $Attempt 'server-error.log') `
            -Environment @{APPDATA="$game\test-home\Roaming"; LOCALAPPDATA="$game\test-home\Local"}
        $deadline = (Get-Date).AddMinutes(3)
        do {
            Confirm-RunRequested
            if ($server.HasExited) { throw 'Private SPT server exited during startup' }
            $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
            if ($listeners.Count -gt 0) {
                if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1' -or $listeners[0].OwningProcess -ne $server.Id) {
                    throw 'Unexpected owner or binding for private port'
                }
                if (Test-Path -LiteralPath "$serverDir\user\certs\server.crt") { break }
            }
            Start-Sleep -Seconds 1
        } while ((Get-Date) -lt $deadline)
        if ((Get-Date) -ge $deadline) { throw 'Private SPT server startup timed out' }

        if ((Wait-Desktop1) -ne $desktop -or (Get-Process EscapeFromTarkov -ErrorAction SilentlyContinue)) {
            throw 'Desktop target changed or EFT is already running'
        }
        $null = Get-SafeStageTree (Get-SafeStageItem "$game\test-home")
        Assert-PrivateRaidInputs $overrides
        Confirm-RunRequested
        $launched = Get-Date
        $clientId = & python -B "$PSScriptRoot\driver\launch.py" $request $desktop
        if ($LASTEXITCODE -or $clientId -isnot [string] -or $clientId -notmatch '^\d+$') { throw 'Private client launch failed' }
        $candidate = Get-Process -Id $clientId -ErrorAction Stop
        Assert-PrivateClient $candidate $launched
        $client = $candidate
        $deadline = (Get-Date).AddSeconds($TimeoutSeconds + 30)
        $last = ''
        $profileHash = $null
        $settled = Join-Path $Attempt 'profile-settled'
        do {
            Confirm-RunRequested
            if (Test-Path -LiteralPath $trace) {
                $current = Get-Content -LiteralPath $trace -Tail 1
                if ($current -and $current -ne $last) { Write-Host $current; $last = $current }
                if ($Focus -and $current -match ' Results menu-ready$' -and !(Test-Path -LiteralPath $settled)) {
                    $saved = Get-SafeStageItem (Join-Path "$serverDir\user\profiles" $seeds[0].Name)
                    $leave = @(Select-String -LiteralPath $trace -SimpleMatch ' Results leave samples=')
                    if ($saved -and $leave.Count -eq 1 -and $saved.LastWriteTimeUtc -gt [DateTimeOffset]::Parse($leave[0].Line.Split(' ')[0]).UtcDateTime) {
                        try {
                            $digest = (Get-FileHash -LiteralPath $saved.FullName).Hash
                            if ($digest -ceq $profileHash -and (Get-QuestSnapshot $saved.FullName) -ceq (Get-QuestSnapshot $seeds[0].FullName) -and
                                (Get-FileHash -LiteralPath $saved.FullName).Hash -ceq $digest) {
                                [IO.File]::WriteAllText($settled, $digest)
                            }
                            $profileHash = $digest
                        } catch { $profileHash = $null }
                    }
                }
                if ($current -match ' Done complete$') {
                    if (!$client.WaitForExit(30000) -or $client.ExitCode -ne 0) { throw 'Client quit failed or timed out' }
                    Copy-ObserverEvidence $Attempt
                    $verify = @("$PSScriptRoot\..\..\SPT-Raid-Tools\observer\verify.py", (Join-Path $Attempt 'observer.jsonl'), '--map', $MapId, '--raids', '1')
                    if ($Mode -ne 'Populated') { $verify += '--empty' }
                    & python -B @verify | Write-Host
                    if ($LASTEXITCODE) { throw 'Raid Observer capture did not verify' }
                    if ($Mode -ne 'Populated') {
                        $terminal = Get-Content -LiteralPath $scan -Tail 1 | ConvertFrom-Json
                        if ($terminal.kind -ne 'complete' -or $terminal.run -cne $identity -or $terminal.map -ne $MapId -or $terminal.world -ne 1 -or
                            $terminal.truncated -ne $false -or $terminal.roster_ok -ne $true -or $terminal.settled -ne $true -or $terminal.world_verified -ne $true) {
                            throw 'Scanner output did not confirm this world'
                        }
                        if ($RebuildTarget) { Assert-RebuildResult $scan $identity $RebuildTarget }
                    }
                    $saved = Join-Path "$serverDir\user\profiles" $seeds[0].Name
                    $status.questStateUnchanged = (Get-QuestSnapshot $seeds[0].FullName) -ceq (Get-QuestSnapshot $saved)
                    if (!$status.questStateUnchanged) { Write-Warning 'Test PMC quest status, objectives or notes changed' }
                    $file = Get-SafeStageItem (Join-Path $Attempt 'navigation.json')
                    if (!$file -or $file.PSIsContainer) { throw 'Navigation observation missing' }
                    $observation = Get-Content -Raw -LiteralPath $file.FullName | ConvertFrom-Json
                    if ($observation.run -cne $identity -or $observation.map -ne $MapId -or $observation.world -ne 1 -or
                        $observation.navigation -cne $Navigation -or $observation.state -notin 'registered','stock','fallback','conflicting','unresolved') {
                        throw 'Navigation observation did not confirm this world'
                    }
                    $status.navigationState = $observation.state
                    if ($fillTrial -and ($observation.state -cne 'registered' -or
                        $observation.candidateHash -cne $fillTrial.identity.sha256)) {
                        throw 'Unverified trial registration'
                    }
                    return $status
                }
                if ($current -match ' Done (scanner-abort|bot-trial-failed)$') { [void]$client.WaitForExit(30000) }
                if ($current -match ' Done ') { throw "Raid driver stopped early ($current)" }
            }
            if ($client.HasExited) { throw 'Private client exited before cleanup' }
            if ($server.HasExited) { throw 'Private server exited during the raid' }
            Start-Sleep -Seconds 1
        } while ((Get-Date) -lt $deadline)
        throw 'Private raid timed out'
    } catch {
        $status.status = 'failed'
        $status.reason = $_.Exception.Message
        Set-JsonFile (Join-Path $Attempt 'status.json') $status
        Write-Warning "${MapId}: $($status.reason). Attempt $identity"
        return $null
    } finally {
        try {
            if ($null -ne $client -and !$client.HasExited) { $client.Kill(); $client.WaitForExit() }
            if ($null -ne $client -and $status.status -eq 'failed') { Copy-ObserverEvidence $Attempt }
        } finally {
            if ($null -ne $server -and !$server.HasExited) { $server.Kill(); $server.WaitForExit() }
        }
        if ($status.navigationState) { Assert-PrivateRaidInputs $overrides -AfterClient }
    }
}

$walkRequests = $null
if ($WaypointsDll -and $Navigation -notin 'Waypoints','Combined' -and !($Navigation -eq 'Current' -and $WaypointsNavmesh)) {
    throw 'A Waypoints DLL override requires a bundled Waypoints test'
}
if ($RebuildTarget) {
    $allow = @{
        shoreline = @('Shorl_V-Ex','Lighthouse_pass','Pier Boat')
        tarkovstreets = @('E8_yard')
        lighthouse = @('Coastal_South_Road','Scav_Coastal_South')
    }
    if ($Mode -ne 'Scan' -or $Variant -ne 'Candidate' -or $WithOrbit -or $Navigation -eq 'Current' -or
        $RebuildTarget -cnotin $allow[$Map]) { throw 'Preview needs one matching isolated Candidate scan and exit' }
}
if ($Walks) {
    if ($Mode -ne 'Walk' -or $Map -eq 'All') { throw 'A walk request file requires Walk mode and one map' }
    $walkRequests = Get-Content -Raw -LiteralPath $Walks | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($walkRequests -isnot [array]) { throw 'Walk requests must be a JSON array' }
}

$null = Get-SafeStageItem "$game\NavTest\locations.json"
$fillTrial = $null
if ($CandidateManifest -or $CandidateHash) {
    if (!$CandidateManifest -or !$CandidateHash -or $Map -cne 'Interchange' -or $Variant -cne 'Candidate' -or
        $Navigation -cne 'Pathing' -or $Mode -notin 'Scan','Walk' -or !$Invisible -or $RebuildTarget) {
        throw 'A pinned trial needs an invisible Interchange Pathing Candidate survey'
    }
    $item = Get-SafeStageItem $CandidateManifest
    if (!$item -or $item.PSIsContainer -or $item.Name -cne 'candidate.json' -or
        !$item.FullName.StartsWith("$work\", [StringComparison]::OrdinalIgnoreCase)) { throw 'Expected a private work recipe' }
    $original = "$PSScriptRoot\..\bin\Release\fills"
    $stock = "$game\EscapeFromTarkov_Data\sharedassets66.assets"
    $null = Get-SafeStageItem $stock
    foreach ($ext in 'bundle','json') {
        $null = Get-SafeStageItem "$original\interchange-navmesh.$ext"
        $null = Get-SafeStageItem "$($item.DirectoryName)\fills\interchange-navmesh.$ext"
    }
    $pin = $CandidateHash.ToUpperInvariant()
    $checked = & python -B "$PSScriptRoot\candidate.py" $original --trial $item.FullName $pin $stock
    if ($LASTEXITCODE -or !$checked) { throw 'Invalid candidate inputs' }
    $identity = $checked | ConvertFrom-Json -AsHashtable
    if ($identity.sha256 -cne $pin) { throw 'Unexpected candidate identity' }
    $fillTrial = @{ directory = $item.DirectoryName; identity = $identity }
}
$focusRequests = $null
if ($Focus) {
    if ($Map -cne 'Interchange' -or $Mode -eq 'Populated' -or $Navigation -eq 'Current' -or !$Invisible -or
        $Variant -ne 'Candidate' -or $RebuildTarget -or ($Mode -eq 'Walk' -and !$walkRequests)) {
        throw 'Focused queries need one invisible Candidate navigation survey or explicit walks'
    }
    Confirm-RunRequested
    $verified = & python -B "$PSScriptRoot\focus.py" $work --check $Focus
    if ($LASTEXITCODE -or !$verified) { throw 'Unverified Interchange control list' }
    Confirm-RunRequested
    $focusRequests = $verified | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($focusRequests -isnot [array] -or $focusRequests.Count -notin (1..128)) { throw 'Expected 1 to 128 focused pairs' }
    $pairs = @{}
    foreach ($pair in $focusRequests) {
        if ($pair -isnot [System.Collections.IDictionary] -or $pair.Count -ne 2 -or
            $pair.origin -isnot [string] -or $pair.origin -cnotmatch '^spawn:[^\s]+$' -or
            $pair.target -isnot [string] -or $pair.target -cnotmatch '^(spawn|quest_trigger|container|door):.{1,256}$' -or
            $pairs.ContainsKey(@($pair.origin,$pair.target) -join "`n")) { throw 'Invalid or duplicate focus pair' }
        $pairs[(@($pair.origin,$pair.target) -join "`n")] = $true
    }
    foreach ($walk in $walkRequests) {
        if ($walk.open_door -or $walk.first_entry -or !$pairs.ContainsKey(@($walk.origin,$walk.target) -join "`n")) {
            throw 'Focused walks must match the selected pairs without interactions'
        }
    }
}
$maps = @(Get-Content -Raw -LiteralPath "$game\NavTest\locations.json" | ConvertFrom-Json)
if ($Map -ne 'All') { $maps = @($maps | Where-Object { $_.map -eq $Map -or $_.directory -eq $Map }) }
if ($ExcludeMap) {
    if ($Map -ne 'All' -or $ExcludeMap -notin $maps.map) { throw 'ExcludeMap requires All and a catalogue map ID' }
    $maps = @($maps | Where-Object map -ne $ExcludeMap)
    Write-Host "Excluded $ExcludeMap from this batch"
}
if ($maps.Count -eq 0) { throw 'Map not found in the private database catalogue' }
$Mode = (Get-Culture).TextInfo.ToTitleCase($Mode.ToLowerInvariant())
$Variant = (Get-Culture).TextInfo.ToTitleCase($Variant.ToLowerInvariant())
$Navigation = 'Current','Stock','Waypoints','Pathing','Combined','WaypointsOnly' | Where-Object { $_ -eq $Navigation }
if ($Navigation -ne 'Current' -and ($WithOrbit -or $ForceRat -or $Mode -eq 'Populated')) {
    throw 'Navigation comparisons require Scan or Walk without ORBIT or Mixer'
}
if ($WaypointsNavmesh -and $Navigation -notin 'Current','Waypoints','Combined') {
    throw 'WaypointsNavmesh requires Current, Waypoints or Combined'
}
if ($ForceRat -and (!$WithOrbit -or $Mode -ne 'Populated')) { throw 'ForceRat requires a populated ORBIT raid' }
$botTrialRequest = $null
if ($SoloPmcs -and (!$BotTrial -or $Map -notin 'Sandbox','Sandbox_high','Lighthouse')) {
    throw 'SoloPmcs requires a controlled Ground Zero or Lighthouse bot trial'
}
if ($BotTrial) {
    if ($Map -eq 'All' -or $Variant -ne 'Candidate' -or $Mode -ne 'Populated' -or !$WithOrbit -or $ForceRat) {
        throw 'BotTrial requires one map, Candidate, Populated and WithOrbit without ForceRat'
    }
    $botTrialRequest = Get-Content -Raw -LiteralPath $BotTrial | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($botTrialRequest -isnot [System.Collections.IDictionary]) { throw 'BotTrial must be a JSON object' }
}
$null = Get-SafeStageItem "$game\NavTest\stack.json"
$runtimeStack = Get-Content -Raw -LiteralPath "$game\NavTest\stack.json" | ConvertFrom-Json
if ($runtimeStack.sain -isnot [bool]) { throw 'Private runtime has no SAIN selection' }
$stackName = if ($Navigation -ne 'Current') { $Navigation } elseif ($BotTrial) { 'OrbitBotTrial' } elseif ($ForceRat) { 'OrbitRat' } elseif ($WithOrbit) { 'Orbit' } else { 'PathingFixes' }
if ($Navigation -eq 'Current' -and $WaypointsNavmesh) { $stackName += 'Bundle' }
if ($RebuildTarget) { $stackName += 'Preview' }
if ($fillTrial) { $stackName += 'Trial' }
if ($Focus) { $stackName += 'Focus' }
$workRoot = Join-Path $work "$Batch\$Variant\$Mode\$stackName"
$null = Get-SafeStageItem $workRoot
$null = Get-SafeStageItem (Join-Path $work 'batch.lock')
New-Item -ItemType Directory -Path $work -Force | Out-Null
$lock = [IO.File]::Open((Join-Path $work 'batch.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::Write, [IO.FileShare]::None)
function Invoke-PrivateMap($Location) {
    $build = 'SPT-5.0.0-EFT-48982'
    $legacy = $Navigation -eq 'Current' -and !$WaypointsNavmesh
    if ($Location.map -notmatch '^[a-zA-Z0-9_]+$' -or $Location.directory -notmatch '^[a-zA-Z0-9_]+$') {
        throw 'Invalid private location catalogue entry'
    }
    $mapRoot = Join-Path $workRoot $Location.map
    $null = Get-SafeStageItem $mapRoot
    if ($Location.status -ne 'ready') {
        New-Item -ItemType Directory -Path $mapRoot -Force | Out-Null
        Set-JsonFile (Join-Path $mapRoot 'scan.jsonl') ([ordered]@{
            kind = 'unavailable'; run = "$Batch-$stackName-$($Location.map)"; map = $Location.map
            world = 0; variant = $Variant; mode = $Mode; seq = 1; frame = 0; navigation = $Navigation
            status = $Location.status; reason = $Location.reason; entry = $Location.entry; build = $build
        })
        Write-Host "$($Location.map) $($Location.status) $($Location.reason)"
        return 0
    }

    $waypoints = Get-SafeStageItem "$game\$waypointsStagePath\DrakiaXYZ-Waypoints.dll"
    $expectedStack = Get-NavigationStack $Navigation $runtimeStack.sain ([bool]$WithOrbit) ([bool]$ForceRat) ([bool]$waypoints) ([bool]$WaypointsNavmesh)
    if ($expectedStack.waypoints -and (!$waypoints -or $waypoints.PSIsContainer)) { throw 'Missing staged Waypoints DLL' }
    if ($expectedStack.bundle -and !$expectedStack.waypoints) { throw 'Waypoints bundle requires the staged Waypoints DLL' }
    $bundle = if ($expectedStack.bundle) {
        $folder = if ($WaypointsNavmesh) { $WaypointsNavmesh } else { $env:WAYPOINTS_NAVMESH }
        Get-WaypointsStageBundle $Location.map $folder
    }
    $navigationBundle = $bundle.manifest
    try {
        Set-PrivateStack $bundle
        $plugins = @(Get-PrivateStageFiles $game)
        Assert-NavigationStage $plugins $expectedStack ($Mode -ne 'Populated') $navigationBundle
        if (!$fillTrial -and $Navigation -in 'Pathing','Combined' -and $Location.map -eq 'Interchange') {
            & python -B "$PSScriptRoot\candidate.py" "$game\$clientStageRoot\NavTest.PathingFixes\fills"
            if ($LASTEXITCODE) { throw 'Unexpected Interchange fill in ordinary stage' }
        }
        Set-WarpGraphics

        $stackJson = Get-StackJson $plugins
        $build += '-' + (Get-TextHash $stackJson)
        $manifestDirectory = if ($legacy) { $workRoot } else { $mapRoot }
        New-Item -ItemType Directory -Path $manifestDirectory -Force | Out-Null
        $stackFile = Join-Path $manifestDirectory 'stack.json'
        if (Get-SafeStageItem $stackFile) {
            if ([IO.File]::ReadAllText($stackFile).Trim() -cne $stackJson) { throw 'Variant stack changed. Start another batch for this install.' }
        } else { [IO.File]::WriteAllText($stackFile, $stackJson + "`n") }

        $db = "$serverDir\SPT_Data\database"
        $seeds = @(Get-PrivateProfileSeed $location.map)
        if ($seeds.Count -ne 1) { throw 'Expected exactly one private profile seed' }
        $null = Get-SafeStageItem $seeds[0].FullName
        $controls = @(
            Get-SafeStageTree (Get-SafeStageItem "$serverDir\SPT_Data\configs") |
                Where-Object { !$_.PSIsContainer -and $_.Extension -eq '.json' }
            Get-ChildItem -LiteralPath "$game\BepInEx\RaidObserver\LowSettings" -File -Filter '*.ini'
            foreach ($path in "$db\locations\base.json", "$db\templates\quests.json", "$db\templates\items.json") {
                Get-SafeStageItem $path
            }
        )
        $config = @('BepInEx.cfg', 'me.sol.sain.cfg', 'xyz.drakia.waypoints.cfg')
        if ($ForceRat) { $config += 'com.chazut.sainpersonalitymixer.cfg' }
        if ($Navigation -eq 'Current') {
            $controls += @($plugins | Where-Object { $_.Name -match '^(SAIN.*|DrakiaXYZ.*)\.dll$' -or
                $_.FullName -match '[\\/]Solarint-SAIN-ServerMod[\\/](Data|Presets)[\\/].*\.json$' -or
                $_.FullName -match '[\\/]Solarint-SAIN-ServerMod[\\/]ServerConfig\.json$' })
        } else {
            $config = @('BepInEx.cfg', 'com.bepis.bepinex.configurationmanager.cfg', 'com.fums.pathingfixes.cfg', 'xyz.drakia.waypoints.cfg')
            $requiredControls = @(
                $clientExe, $serverExe, "$game\GameAssembly.dll", "$game\UnityPlayer.dll", "$serverDir\SPTarkov.Server.Core.dll"
                "$db\globals.json", "$db\templates\locationServices.json", "$game\BepInEx\patchers\sptushonka-prepatch.dll"
                foreach ($name in 'Core','Custom','SinglePlayer') { "$game\$clientStageRoot\sptushonka\SPTushonka.$name.dll" }
            )
            $controls += @(foreach ($path in $requiredControls) {
                $item = Get-SafeStageItem $path
                if (!$item -or $item.PSIsContainer) { throw "Missing comparison control $path" }
                $item
            })
            $controls += @($plugins | Where-Object { $_.Extension -eq '.dll' -and
                ($_.Name -in 'NavRaidDriver.dll','NavScanner.dll','RaidObserver.dll' -or
                $_.FullName -match '[\\/](sptushonka|Astar\.DatabaseBypass)[\\/]') })
        }
        $settings = @($config | ForEach-Object {
            $hash = Get-SettingsHash "$game\BepInEx\config\$_"
            if ($hash) { [ordered]@{ file = $_; sha256 = $hash } }
        })
        $waypointsConfig = if ($expectedStack.waypoints) { ($settings | Where-Object file -eq 'xyz.drakia.waypoints.cfg').sha256 }
        $seedHash = (Get-FileHash -LiteralPath $seeds[0].FullName).Hash
        if ($Navigation -eq 'Current') {
            $fixedInputs = [ordered]@{
                invisible = [bool]$Invisible
                expectedStack = [ordered]@{ orbit = $expectedStack.orbit; sain = $expectedStack.sain; mixer = $expectedStack.mixer }
                seedSha256 = $seedHash; files = @(Get-FileManifest $controls); settings = $settings
            }
        } else {
            if (!$settings.Where({ $_.file -eq 'BepInEx.cfg' }).Count) { throw 'Missing BepInEx comparison settings' }
            $fixedInputs = [ordered]@{
                invisible = [bool]$Invisible; seedSha256 = $seedHash
                files = @(Get-FileManifest $controls)
                settings = @($settings | Where-Object file -ne 'xyz.drakia.waypoints.cfg')
                catalogSha256 = (Get-FileHash -LiteralPath "$PSScriptRoot\catalog.py").Hash
                launcherSha256 = (Get-FileHash -LiteralPath "$PSScriptRoot\driver\launch.py").Hash
            }
        }
        $inputs = [ordered]@{
            fixed = $fixedInputs
            mapFiles = @(Get-FileManifest (Get-SafeStageTree (Get-SafeStageItem "$db\locations\$($location.directory)") | Where-Object { !$_.PSIsContainer }))
            walks = $walkRequests; botTrial = $botTrialRequest
            populatedSamples = if ($Mode -eq 'Populated') { $PopulatedSamples } else { $null }
        }
        if ($RebuildTarget) { $inputs.rebuildTarget = $RebuildTarget }
        if ($Focus) { $inputs.focus = $focusRequests }
        if ($fillTrial) { $inputs.candidateManifest = $fillTrial.identity }
        if ($ChanceExtracts -or $SoloPmcs) {
            $mapTarget = "SPT_Runtime\SPT_Data\database\locations\$($location.directory)\base.json"
            $mapFile = Get-OverridePath $game $mapTarget
            $mapData = Get-Content -Raw -LiteralPath $mapFile | ConvertFrom-Json -AsHashtable -DateKind String
            if ($mapData.Id -ne $location.map) { throw 'Private map override mismatch' }
            if ($ChanceExtracts) {
                foreach ($point in $mapData.exits) {
                    if ($null -eq $point.Chance -or $point.Chance -eq 0) { continue }
                    $point.Chance = 100
                    $point.ChancePVE = 100
                }
            }
            if ($SoloPmcs) {
                $waves = @($mapData.BossLocationSpawn | Where-Object BossName -in 'pmcBEAR','pmcUSEC')
                if (!$waves.Count) { throw 'No PMC waves in the selected private map' }
                foreach ($wave in $waves) { $wave.BossEscortAmount = '0' }
            }
            $overrideText = ConvertTo-Json -InputObject $mapData -Depth 100 -Compress -WarningAction Stop
            if ($ChanceExtracts) { $inputs.chanceExtracts = Get-TextHash $overrideText }
            if ($SoloPmcs) { $inputs.soloPmcs = Get-TextHash $overrideText }
        }
        if ($location.map -eq 'Sandbox_high') {
            $lowFile = "$db\locations\sandbox\base.json"
            $sandboxLevel = 1 + (Get-Content $lowFile -Raw | ConvertFrom-Json).RequiredPlayerLevelMax
            $table = (Get-Content "$db\globals.json" -Raw | ConvertFrom-Json -AsHashtable).config.exp.level.exp_table
            if ($sandboxLevel -lt 2 -or $sandboxLevel -gt $table.Count) { throw 'Recheck the private Sandbox level cap' }
            $sandboxExperience = [int](($table | Select-Object -First $sandboxLevel | Measure-Object -Property exp -Sum).Sum)
            $inputs.sandboxLevel = $sandboxLevel
            $inputs.sandboxExperience = $sandboxExperience
            $inputs.sandboxBase = (Get-FileHash $lowFile).Hash
        }
        $inputText = ConvertTo-Json -InputObject $inputs -Depth 20 -Compress
        $inputsHash = Get-TextHash $inputText
        $failed = 0
        foreach ($repeat in 1..$Repetitions) {
            Confirm-RunRequested
            $slot = Join-Path $mapRoot $repeat
            $null = Get-SafeStageItem $slot
            New-Item -ItemType Directory -Path $slot -Force | Out-Null
            $inputsFile = Join-Path $slot 'inputs.json'
            if (Get-SafeStageItem $inputsFile) {
                if ([IO.File]::ReadAllText($inputsFile).Trim() -cne $inputText) {
                    throw 'Raid inputs changed. Start another batch for these inputs.'
                }
            } else {
                if ($legacy) { Set-JsonFile $inputsFile $inputs }
                else { [IO.File]::WriteAllText($inputsFile, $inputText + "`n") }
            }
            if (!$legacy) {
                $setup = [ordered]@{
                    navigation = $Navigation; expectedStack = $expectedStack; navigationBundle = $navigationBundle
                    build = $build; waypointsConfig = $waypointsConfig
                }
                $navigationFile = Join-Path $slot 'navigation.json'
                $setupJson = ConvertTo-Json -InputObject $setup -Depth 10 -Compress
                if (Get-SafeStageItem $navigationFile) {
                    if ([IO.File]::ReadAllText($navigationFile).Trim() -cne $setupJson) { throw 'Navigation inputs changed. Start another batch.' }
                } else { Set-JsonFile $navigationFile $setup }
            }
            $complete = @(Get-ChildItem -LiteralPath $slot -Filter 'status.json' -Recurse -ErrorAction SilentlyContinue | Where-Object {
                $record = Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
                $record.status -ceq 'complete' -and $record.batch -ceq $Batch -and $record.stack -ceq $stackName -and
                    $record.run -ceq $_.Directory.Name -and $record.map -ceq $location.map -and $record.repeat -eq $repeat -and
                    $record.variant -ceq $Variant -and $record.mode -ceq $Mode -and $record.build -ceq $build -and $record.inputs -ceq $inputsHash
            })
            if ($complete.Count -gt 0) { Write-Host "$($location.map) repetition $repeat already complete"; continue }
            if (!(Get-SafeStageItem "$game\NavTest\stage-active")) {
                Set-PrivateStack $bundle
                $plugins = @(Get-PrivateStageFiles $game)
                Assert-NavigationStage $plugins $expectedStack ($Mode -ne 'Populated') $navigationBundle
                if ((Get-StackJson $plugins) -cne $stackJson) { throw 'Private stack changed between repetitions' }
            }
            $attempt = Join-Path $slot ([guid]::NewGuid().ToString('N'))
            New-Item -ItemType Directory -Path $attempt -Force | Out-Null
            $result = Invoke-PrivateRaid $attempt $location.map $repeat $inputsHash
            Restore-PrivateRun
            if ($result) {
                $result.status = 'complete'
                Set-JsonFile (Join-Path $attempt 'status.json') $result
            } else { $failed++ }
        }
        return $failed
    } finally {
        Restore-PrivateRun
    }
}

try {
    Restore-PrivateRun
    $failed = 0
    foreach ($location in $maps) {
        Confirm-RunRequested
        $failed += Invoke-PrivateMap $location
    }
    if ($failed) { throw "$failed private raid attempts failed. Resume this batch to retry them." }
} finally {
    $lock.Dispose()
}
