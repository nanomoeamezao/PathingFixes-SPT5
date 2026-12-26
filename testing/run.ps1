param(
    [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_]+$')][string]$Map,
    [Parameter(Mandatory)][ValidateSet('Scan','Walk','Populated')][string]$Mode,
    [Parameter(Mandatory)][ValidateSet('Reference','Candidate')][string]$Variant,
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$')][string]$Batch = (Get-Date -Format 'yyyyMMdd-HHmmss'),
    [ValidateRange(1,20)][int]$Repetitions = 1,
    [ValidateRange(120,3600)][int]$TimeoutSeconds = 1200,
    [ValidateRange(2,1800)][int]$PopulatedSamples = 90,
    [string]$Walks,
    [string]$BotTrial,
    [switch]$WithOrbit,
    [switch]$Invisible = $true,
    [switch]$ForceRat,
    [switch]$ChanceExtracts,
    [switch]$SoloPmcs,
    [ValidatePattern('^[a-zA-Z0-9_]+$')][string]$ExcludeMap
)

$ErrorActionPreference = 'Stop'
$game = Join-Path $PSScriptRoot 'runtime'
$work = Join-Path $PSScriptRoot 'work'
$serverDir = "$game\SPT_Runtime"
$serverExe = "$serverDir\SPT.Server.exe"
$clientExe = "$game\EscapeFromTarkov.exe"
$port = 17698
if (!(Test-Path -LiteralPath "$game\NavTest\ready" -PathType Leaf) -or
    (Get-Content -Raw -LiteralPath "$game\NavTest\ready") -cne 'SPT 5.0.0 EFT 48982' -or
    ((Get-Item -LiteralPath $PSScriptRoot).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    ((Test-Path -LiteralPath $work) -and ((Get-Item -LiteralPath $work).Attributes -band [IO.FileAttributes]::ReparsePoint)) -or
    ((Get-Item -LiteralPath $game).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Expected the prepared private runtime'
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

function Wait-Desktop1 {
    $deadline = (Get-Date).AddMinutes(5)
    $desktop2 = [guid]::Empty
    do {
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

function Restore-PrivateProfile([string]$MapId) {
    $seeds = @(Get-ChildItem -LiteralPath "$game\NavTest" -Filter '*.json' -File | Where-Object BaseName -Match '^[0-9a-f]{24}$')
    $profiles = @(Get-ChildItem -LiteralPath "$serverDir\user\profiles" -Filter '*.json' -File)
    if ($seeds.Count -ne 1 -or $profiles.Count -ne 1 -or $seeds[0].Name -cne $profiles[0].Name) {
        throw 'Expected the isolated SAINTest seed and exactly one matching profile'
    }
    foreach ($file in $seeds[0], $profiles[0]) {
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

function Set-WarpGraphics {
    $low = "$game\BepInEx\RaidObserver\LowSettings"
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

function Set-PrivateStack {
    if ((Get-Process EscapeFromTarkov -ErrorAction SilentlyContinue) -or
        (Get-Process SPT.Server -ErrorAction SilentlyContinue | Where-Object Path -eq $serverExe)) {
        throw 'Close EFT and the private server before staging the build'
    }
    $workspace = Split-Path $PSScriptRoot
    $sibling = Split-Path $workspace
    $orbit = Join-Path $sibling 'orbit-spt5'
    $orbitSource = if ($Variant -eq 'Reference') { "$orbit\work\reference" } else { $orbit }
    $pathingSource = if ($Variant -eq 'Reference') { "$PSScriptRoot\reference" } else { $workspace }
    $client = "$game\BepInEx\plugins"
    $mods = "$serverDir\user\mods"
    $probe = if ($ForceRat) { 'Mixer' } elseif ($Mode -eq 'Populated' -and $expectedStack.sain) { 'Sain' } else { 'Stock' }
    $observer = "$work\observers\$probe\RaidObserver.dll"
    $deploy = [ordered]@{
        "$client\NavTest.PathingFixes" = @("$pathingSource\bin\Release\PathingFixes.dll", "$pathingSource\bin\Release\fills", "$pathingSource\bin\Release\rooms")
        "$client\NavTest.Driver" = @("$PSScriptRoot\driver\bin\Release\net10.0\NavRaidDriver.dll")
        "$client\NavTest.RaidObserver" = @($observer)
        "$client\NavTest.Scanner" = @()
        "$client\NavTest.Orbit" = @()
        "$client\NavTest.OrbitObserver" = @()
        "$client\NavTest.Mixer" = @()
        "$mods\NavTest.Orbit" = @()
    }
    if ($Mode -ne 'Populated') {
        $deploy["$client\NavTest.Scanner"] = @("$PSScriptRoot\Scanner\bin\Release\net10.0\NavScanner.dll")
    }
    if ($WithOrbit) {
        $deploy["$client\NavTest.Orbit"] = @("$orbitSource\Orbit\bin\Release\ORBIT.dll")
        $deploy["$client\NavTest.OrbitObserver"] = @("$orbit\testing\observer\bin\Release\net10.0\OrbitObserver.dll")
        $deploy["$mods\NavTest.Orbit"] = @("$orbitSource\Orbit.Server\bin\Release\net10.0\Orbit.Server.dll")
    }
    if ($ForceRat) {
        if (!(Test-Path -LiteralPath "$client\SAIN\SAIN.dll" -PathType Leaf)) { throw 'Mixer trial requires staged SAIN' }
        $archive = "$sibling\sain-personality-mixer-spt5\dist\SAIN-Personality-Mixer-1.0.0-SPT5-48982.zip"
        $expected = ((Get-Content -LiteralPath "$archive.sha256" -Raw) -split '\s+')[0]
        if ((Get-FileHash -LiteralPath $archive).Hash -ne $expected) { throw 'Mixer package hash mismatch' }
        $mixer = "$work\SAINPersonalityMixer.dll"
        $zip = [IO.Compression.ZipFile]::OpenRead($archive)
        try {
            $binary = $zip.GetEntry('BepInEx/plugins/SAINPersonalityMixer/SAINPersonalityMixer.dll')
            [IO.Compression.ZipFileExtensions]::ExtractToFile($binary, $mixer, $true)
        } finally { $zip.Dispose() }
        $deploy["$client\NavTest.Mixer"] = @($mixer)
    }
    foreach ($files in $deploy.Values) {
        foreach ($file in $files) {
            if (!(Test-Path -LiteralPath $file)) { throw "Missing build input $file" }
        }
    }
    foreach ($directory in $deploy.Keys) {
        $target = [IO.Path]::GetFullPath($directory)
        if (!$target.StartsWith($client + '\NavTest.', [StringComparison]::OrdinalIgnoreCase) -and
            !$target.StartsWith($mods + '\NavTest.', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Unexpected staging path'
        }
        $parents = Get-Item -LiteralPath @((Split-Path $target), (Split-Path (Split-Path $target)), $serverDir, $game)
        if ($parents | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) {
            throw 'Unexpected link above private staging path'
        }
        if (Test-Path -LiteralPath $target) {
            if ((Resolve-Path -LiteralPath $target).Path -ne $target -or
                ((Get-Item -LiteralPath $target).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                (Get-ChildItem -LiteralPath $target -Force -Recurse -Attributes ReparsePoint)) {
                throw 'Unexpected link under private staging path'
            }
            Remove-Item -LiteralPath $target -Force -Recurse
        }
        if ($deploy[$directory].Count -gt 0) {
            New-Item -ItemType Directory -Path $target | Out-Null
            Copy-Item -LiteralPath $deploy[$directory] -Destination $target -Recurse
            foreach ($binary in $deploy[$directory] | Where-Object { $_ -like '*.dll' }) {
                $copy = Join-Path $target (Split-Path $binary -Leaf)
                if ((Get-FileHash -LiteralPath $binary).Hash -ne (Get-FileHash -LiteralPath $copy).Hash) {
                    throw "Mismatched staged DLL $copy"
                }
            }
        }
    }
    if ($ForceRat) {
        $config = @(
            '[1. General]', 'Enabled = true', 'Log assignments = true', '', '[2. Personality chances]',
            'Normal = 0', 'Chad = 0', 'Wreckless = 0', 'Rat = 100', 'Snapping Turtle = 0', 'Coward = 0', 'Timmy = 0', 'GigaChad = 0'
        )
        Set-Content -LiteralPath "$game\BepInEx\config\com.chazut.sainpersonalitymixer.cfg" -Value $config -Encoding utf8NoBOM
    }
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
    }
    Set-JsonFile (Join-Path $Attempt 'status.json') $status
    $server = $client = $null
    $originalServices = $null
    $originalMap = $null
    try {
        [IO.File]::WriteAllText($feed, '')
        $payload = [ordered]@{
            run = $identity; map = $MapId; mode = $Mode; variant = $Variant; world = 1; output = $scan
            profile = 'SAINTest'; build = $build; expectedStack = $expectedStack; timeoutSeconds = $TimeoutSeconds
            populatedSamples = $PopulatedSamples; batch = $Batch; stack = $stackName; repeat = $Repeat; inputs = $InputsHash
            invisible = [bool]$Invisible
        }
        if ($WithOrbit) { $payload.feed = $feed }
        if ($null -ne $walkRequests) { $payload.walks = $walkRequests }
        if ($null -ne $botTrialRequest) { $payload.botTrial = $botTrialRequest }
        if ((Get-Process EscapeFromTarkov -ErrorAction SilentlyContinue) -or
            (Get-Process SPT.Server -ErrorAction SilentlyContinue | Where-Object Path -eq $serverExe) -or
            [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
            throw 'Private launch requires EFT closed and its server port free'
        }
        if ($ChanceExtracts -or $SoloPmcs) {
            $originalMap = [IO.File]::ReadAllBytes($mapFile)
            [IO.File]::WriteAllText($mapFile, $overrideText)
            $mapHash = (Get-FileHash -LiteralPath $mapFile).Hash
            if ($mapHash -cne (Get-TextHash $overrideText)) { throw 'Private map override hash mismatch' }
            if ($ChanceExtracts) { $status.chanceExtracts = $mapHash }
            if ($SoloPmcs) { $status.soloPmcs = $mapHash }
        }
        if ($Mode -ne 'Populated') {
            & python -B "$PSScriptRoot\catalog.py" --runtime $game --map $MapId --output $catalog | Write-Host
            if ($LASTEXITCODE) { throw 'Map catalogue failed' }
            $payload.catalog = $catalog
        }
        Set-JsonFile $request $payload
        $desktop = Wait-Desktop1
        Restore-PrivateProfile $MapId
        $serviceFile = "$serverDir\SPT_Data\database\templates\locationServices.json"
        $services = Get-Content -Raw -LiteralPath $serviceFile | ConvertFrom-Json -AsHashtable
        $btr = $services.BTRServerSettings
        if ($Mode -ne 'Populated' -and $btr.ServerMapBTRSettings.Contains($MapId)) {
            $btr.ChanceSpawn = 0
            $btr.ServerMapBTRSettings[$MapId].ChanceSpawn = 0
            $originalServices = [IO.File]::ReadAllBytes($serviceFile)
            Set-JsonFile $serviceFile $services
            $status.locationServices = (Get-FileHash -LiteralPath $serviceFile).Hash
        }
        $server = Start-Process -FilePath $serverExe -WorkingDirectory $serverDir -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $Attempt 'server.log') -RedirectStandardError (Join-Path $Attempt 'server-error.log') `
            -Environment @{APPDATA="$game\test-home\Roaming"; LOCALAPPDATA="$game\test-home\Local"}
        $deadline = (Get-Date).AddMinutes(3)
        do {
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
        $launched = Get-Date
        $clientId = & python -B "$PSScriptRoot\driver\launch.py" $request $desktop
        if ($LASTEXITCODE -or $clientId -notmatch '^\d+$') { throw 'Private client launch failed' }
        $client = Get-Process -Id $clientId -ErrorAction Stop
        [void]$client.Handle
        if ($client.Path -ne $clientExe -or $client.StartTime -lt $launched) {
            $client = $null
            throw 'Unexpected client executable path'
        }
        $deadline = (Get-Date).AddSeconds($TimeoutSeconds + 30)
        $last = ''
        do {
            if (Test-Path -LiteralPath $trace) {
                $current = Get-Content -LiteralPath $trace -Tail 1
                if ($current -and $current -ne $last) { Write-Host $current; $last = $current }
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
                    }
                    $saved = Join-Path "$serverDir\user\profiles" $seeds[0].Name
                    $status.questStateUnchanged = (Get-QuestSnapshot $seeds[0].FullName) -ceq (Get-QuestSnapshot $saved)
                    if (!$status.questStateUnchanged) { Write-Warning 'Test PMC quest status, objectives or notes changed' }
                    $status.status = 'complete'
                    Set-JsonFile (Join-Path $Attempt 'status.json') $status
                    return $true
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
        return $false
    } finally {
        try {
            if ($null -ne $client -and !$client.HasExited) { $client.Kill(); $client.WaitForExit() }
            if ($null -ne $client -and $status.status -ne 'complete') { Copy-ObserverEvidence $Attempt }
        } finally {
            if ($null -ne $server -and !$server.HasExited) { $server.Kill(); $server.WaitForExit() }
            try {
                if ($null -ne $originalServices) { [IO.File]::WriteAllBytes($serviceFile, $originalServices) }
            } finally {
                if ($null -ne $originalMap) { [IO.File]::WriteAllBytes($mapFile, $originalMap) }
            }
        }
    }
}

$walkRequests = $null
if ($Walks) {
    if ($Mode -ne 'Walk' -or $Map -eq 'All') { throw 'A walk request file requires Walk mode and one map' }
    $walkRequests = Get-Content -Raw -LiteralPath $Walks | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($walkRequests -isnot [array]) { throw 'Walk requests must be a JSON array' }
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
if ($ForceRat -and (!$WithOrbit -or $Mode -ne 'Populated')) { throw 'ForceRat requires a populated ORBIT raid' }
$botTrialRequest = $null
if ($SoloPmcs -and (!$BotTrial -or $Map -notin 'Sandbox','Sandbox_high')) {
    throw 'SoloPmcs requires a controlled Ground Zero bot trial'
}
if ($BotTrial) {
    if ($Map -eq 'All' -or $Variant -ne 'Candidate' -or $Mode -ne 'Populated' -or !$WithOrbit -or $ForceRat) {
        throw 'BotTrial requires one map, Candidate, Populated and WithOrbit without ForceRat'
    }
    $botTrialRequest = Get-Content -Raw -LiteralPath $BotTrial | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($botTrialRequest -isnot [System.Collections.IDictionary]) { throw 'BotTrial must be a JSON object' }
}
$runtimeStack = Get-Content -Raw -LiteralPath "$game\NavTest\stack.json" | ConvertFrom-Json
if ($runtimeStack.sain -isnot [bool]) { throw 'Private runtime has no SAIN selection' }
$expectedStack = [ordered]@{ orbit = [bool]$WithOrbit; sain = $runtimeStack.sain; mixer = [bool]$ForceRat }
$stackName = if ($BotTrial) { 'OrbitBotTrial' } elseif ($ForceRat) { 'OrbitRat' } elseif ($WithOrbit) { 'Orbit' } else { 'PathingFixes' }
$workRoot = Join-Path $work "$Batch\$Variant\$Mode\$stackName"
New-Item -ItemType Directory -Path $workRoot -Force | Out-Null
$lock = [IO.File]::Open((Join-Path $work 'batch.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::Write, [IO.FileShare]::None)
try {
    $requiresRaid = @($maps | Where-Object status -eq 'ready').Count -gt 0
    $build = 'SPT-5.0.0-EFT-48982'
    if ($requiresRaid) {
        Set-PrivateStack
        $plugins = @(Get-ChildItem -LiteralPath "$game\BepInEx\plugins","$serverDir\user\mods" -Recurse -File)
        $required = @('NavRaidDriver.dll','RaidObserver.dll','PathingFixes.dll')
        if ($Mode -ne 'Populated') { $required += 'NavScanner.dll' }
        if ($WithOrbit) { $required += 'ORBIT.dll','Orbit.Server.dll','OrbitObserver.dll' }
        if ($expectedStack.sain) { $required += 'SAIN.dll','SAINServerMod.dll' }
        if ($ForceRat) { $required += 'SAINPersonalityMixer.dll' }
        foreach ($artifact in $required) {
            if (@($plugins | Where-Object Name -eq $artifact).Count -ne 1) { throw "Expected one $artifact in the private runtime" }
        }
        if ($plugins.Name -match 'QuestingBots|LootingBots|Fika') { throw 'Unexpected incompatible mod in the private runtime' }
        Set-WarpGraphics

        $stack = @(Get-FileManifest ($plugins | Where-Object { $_.Extension -in '.dll','.bundle','.json' -and
            $_.FullName -notmatch '[\\/](cache|ClientData)[\\/]' }))
        $stackJson = ConvertTo-Json -InputObject $stack -Depth 5 -Compress
        $build += '-' + (Get-TextHash $stackJson)
        $stackFile = Join-Path $workRoot 'stack.json'
        if (Test-Path -LiteralPath $stackFile) {
            if ([IO.File]::ReadAllText($stackFile).Trim() -cne $stackJson) { throw 'Variant stack changed. Start another batch for this install.' }
        } else { Set-JsonFile $stackFile $stack }

        $db = "$serverDir\SPT_Data\database"
        $seeds = @(Get-ChildItem -LiteralPath "$game\NavTest" -Filter '*.json' -File | Where-Object BaseName -Match '^[0-9a-f]{24}$')
        if ($seeds.Count -ne 1) { throw 'Expected exactly one private profile seed' }
        $controls = @(
            Get-ChildItem -LiteralPath "$serverDir\SPT_Data\configs" -File -Filter '*.json'
            Get-ChildItem -LiteralPath "$game\BepInEx\RaidObserver\LowSettings" -File -Filter '*.ini'
            Get-Item -LiteralPath "$db\locations\base.json","$db\templates\quests.json","$db\templates\items.json"
            $plugins | Where-Object { $_.Name -match '^(SAIN.*|DrakiaXYZ.*)\.dll$' -or
                $_.FullName -match '[\\/]Solarint-SAIN-ServerMod[\\/](Data|Presets)[\\/].*\.json$' -or
                $_.FullName -match '[\\/]Solarint-SAIN-ServerMod[\\/]ServerConfig\.json$' }
        )
        $config = @('BepInEx.cfg', 'me.sol.sain.cfg', 'xyz.drakia.waypoints.cfg')
        if ($ForceRat) { $config += 'com.chazut.sainpersonalitymixer.cfg' }
        $settings = @($config | ForEach-Object {
            $file = "$game\BepInEx\config\$_"
            if (Test-Path -LiteralPath $file) {
                $values = (Get-Content -LiteralPath $file).Trim() | Where-Object { $_ -and !($_.StartsWith('#')) }
                [ordered]@{ file = $_; sha256 = Get-TextHash ($values -join "`n") }
            }
        })
        $fixedInputs = [ordered]@{
            invisible = [bool]$Invisible
            expectedStack = $expectedStack; seedSha256 = (Get-FileHash -LiteralPath $seeds[0].FullName).Hash
            files = @(Get-FileManifest $controls); settings = $settings
        }
    }

    $failed = 0
    foreach ($location in $maps) {
        $mapRoot = Join-Path $workRoot $location.map
        if ($location.status -ne 'ready') {
            New-Item -ItemType Directory -Path $mapRoot -Force | Out-Null
            Set-JsonFile (Join-Path $mapRoot 'scan.jsonl') ([ordered]@{
                kind = 'unavailable'; run = "$Batch-$stackName-$($location.map)"; map = $location.map
                world = 0; variant = $Variant; mode = $Mode; seq = 1; frame = 0
                status = $location.status; reason = $location.reason; entry = $location.entry; build = $build
            })
            Write-Host "$($location.map) $($location.status) $($location.reason)"
            continue
        }
        $inputs = [ordered]@{
            fixed = $fixedInputs
            mapFiles = @(Get-FileManifest (Get-ChildItem -LiteralPath "$db\locations\$($location.directory)" -File -Recurse))
            walks = $walkRequests; botTrial = $botTrialRequest
            populatedSamples = if ($Mode -eq 'Populated') { $PopulatedSamples } else { $null }
        }
        if ($ChanceExtracts -or $SoloPmcs) {
            if ($location.directory -notmatch '^[a-zA-Z0-9_]+$') { throw 'Invalid private location folder' }
            $mapFile = "$db\locations\$($location.directory)\base.json"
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
                if (!$waves.Count) { throw 'Ground Zero has no PMC waves' }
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
        foreach ($repeat in 1..$Repetitions) {
            $slot = Join-Path $mapRoot $repeat
            New-Item -ItemType Directory -Path $slot -Force | Out-Null
            $inputsFile = Join-Path $slot 'inputs.json'
            if (Test-Path -LiteralPath $inputsFile) {
                if ([IO.File]::ReadAllText($inputsFile).Trim() -cne $inputText) {
                    throw 'Raid inputs changed. Start another batch for these inputs.'
                }
            } else { Set-JsonFile $inputsFile $inputs }
            $complete = @(Get-ChildItem -LiteralPath $slot -Filter 'status.json' -Recurse -ErrorAction SilentlyContinue | Where-Object {
                $record = Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
                $record.status -ceq 'complete' -and $record.batch -ceq $Batch -and $record.stack -ceq $stackName -and
                    $record.run -ceq $_.Directory.Name -and $record.map -ceq $location.map -and $record.repeat -eq $repeat -and
                    $record.variant -ceq $Variant -and $record.mode -ceq $Mode -and $record.build -ceq $build -and $record.inputs -ceq $inputsHash
            })
            if ($complete.Count -gt 0) { Write-Host "$($location.map) repetition $repeat already complete"; continue }
            $attempt = Join-Path $slot ([guid]::NewGuid().ToString('N'))
            New-Item -ItemType Directory -Path $attempt -Force | Out-Null
            if (!(Invoke-PrivateRaid $attempt $location.map $repeat $inputsHash)) { $failed++ }
        }
    }
    if ($failed) { throw "$failed private raid attempts failed. Resume this batch to retry them." }
} finally {
    $lock.Dispose()
}
