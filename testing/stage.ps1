$clientStagePackages = [ordered]@{
    'sptushonka' = @('SPTushonka.Common.dll','SPTushonka.Core.dll','SPTushonka.Custom.dll',
        'SPTushonka.Debugging.dll','SPTushonka.Reflection.dll','SPTushonka.SinglePlayer.dll',
        'ConfigurationManager\BepInEx.KeyboardShortcut.dll','ConfigurationManager\ConfigurationManager.dll')
    'DrakiaXYZ-BigBrain.dll' = @('')
    'DrakiaXYZ-BigBrain-LICENSE.txt' = @()
    'DrakiaXYZ-Waypoints' = @('DrakiaXYZ-Waypoints.dll')
    'SAIN' = @('SAIN.dll','SAIN.Preset.Shared.dll')
    'NavTest.PathingFixes' = @('PathingFixes.dll')
    'NavTest.Driver' = @('NavRaidDriver.dll')
    'NavTest.RaidObserver' = @('RaidObserver.dll')
    'NavTest.Scanner' = @('NavScanner.dll')
    'NavTest.Orbit' = @('ORBIT.dll')
    'NavTest.OrbitObserver' = @('OrbitObserver.dll')
    'NavTest.Mixer' = @('SAINPersonalityMixer.dll')
}
$serverStagePackages = [ordered]@{
    'Astar.DatabaseBypass' = @('Astar.DatabaseBypass.dll')
    'Solarint-SAIN-ServerMod' = @('SAIN.Preset.Shared.dll','SAIN.ServerInterop.dll','SAINServerMod.dll')
    'NavTest.Orbit' = @('Orbit.Server.dll')
}
$waypointsBundles = @{
    bigmap = 'BB8B9A4E3969090ACE95207BCB18A1FCA2E7C7B61DE30ED8D57478ED68C22E36'
    factory4 = '07BC184F68AD9B2B7694056379587C698E715F1A70A3E4184776D29244A4EEAB'
    interchange = '1C3BDB72ED339583717C868B0BA3F95B785E008C59CE5B516B1130E928982D3E'
    laboratory = 'B751EE23C388A13C0E304E2C11FAA61CBF010527E09EC5CA5D9D1903533C6584'
    labyrinth = 'BDAF287ED9BDF39CC37E92B3052703FFF9554AB1E24DB3958990841D78FB4CA8'
    lighthouse = 'E3D9E2DCAF4AC91C5A2AA30BA2829628CD18FE2D2BBF46CC35A7EB08EDA86D79'
    rezervbase = 'D7EF5400D7F0B849E50F0B8B49A99CC3760AEE96F2D5ABC775C89D101605C7CD'
    sandbox = '8C5F2CCDB64243D90235BF92792C5C55DFB5B3A703C9DFAAB8D769B97FA1A407'
    shoreline = 'BB3344BE2958FFB43A4D5AAC25EB1BB773E7C8044131032803630D2F7AA4C5C5'
    tarkovstreets = '4A197EADCF6A983A6D11103B3F9F6B4E9109BDC98DAB8DE1A11CF64DDAD44E52'
    woods = '1141B4B1F65F19795DBBC1B9F94E00F1386DA9C4BCD286300F96B196533AB928'
}
$clientStageRoot = 'BepInEx\plugins'
$serverStageRoot = 'SPT_Runtime\user\mods'
$waypointsStagePath = "$clientStageRoot\DrakiaXYZ-Waypoints"
$mixerStageConfig = 'BepInEx\config\com.chazut.sainpersonalitymixer.cfg'
$pathingStageConfig = 'BepInEx\config\com.fums.pathingfixes.cfg'
$stageTargets = @(
    $clientStagePackages.Keys | Where-Object { $_ -ne 'sptushonka' } | ForEach-Object { "$clientStageRoot\$_" }
    $serverStagePackages.Keys | Where-Object { $_ -ne 'Astar.DatabaseBypass' } | ForEach-Object { "$serverStageRoot\$_" }
    $mixerStageConfig
    $pathingStageConfig
)

function Get-SafeStageItem([string]$Path) {
    $absolute = [IO.Path]::GetFullPath($Path)
    $item = $null
    for ($cursor = $absolute; $cursor; $cursor = [IO.Path]::GetDirectoryName($cursor)) {
        $current = Get-Item -LiteralPath $cursor -Force -ErrorAction SilentlyContinue
        if ($current.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected link at $cursor" }
        if ($cursor -eq $absolute) { $item = $current }
    }
    $item
}

function Get-SafeStageTree([IO.FileSystemInfo]$Item) {
    if (!$Item) { return }
    if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected link at $($Item.FullName)" }
    $Item
    if ($Item.PSIsContainer) {
        $children = @(Get-ChildItem -LiteralPath $Item.FullName -Recurse -Force)
        $link = $children | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint } | Select-Object -First 1
        if ($link) { throw "Unexpected link at $($link.FullName)" }
        $children
    }
}

function Test-GeneratedOrbitItem([string]$Target, [string]$Relative, [bool]$Directory) {
    if ($Target -eq "$clientStageRoot\NavTest.Orbit") {
        if ($Directory) { return $Relative -in 'Config','Config\Maps','Config\Maps\Zones' }
        return $Relative -eq 'Config\Maps\Geometry.json' -or $Relative -match '^Config\\Maps\\Zones\\[a-zA-Z0-9_]+\.json$'
    }
    if ($Target -eq "$serverStageRoot\NavTest.Orbit") {
        if ($Directory) { return $Relative -in 'addon','debug-cache','presets','zones' }
        return $Relative -in 'config.json','presets\library.json','zones\native-floors.json' -or $Relative -match '^zones\\[a-zA-Z0-9_]+\.json$'
    }
    return $false
}

function Get-StageFingerprint([string]$Path, [string]$GeneratedTarget) {
    $item = Get-SafeStageItem $Path
    if (!$item) { return $null }
    $lines = @(Get-SafeStageTree $item | Sort-Object FullName | ForEach-Object {
        $relative = [IO.Path]::GetRelativePath($item.FullName, $_.FullName)
        if (!$GeneratedTarget -or !(Test-GeneratedOrbitItem $GeneratedTarget $relative $_.PSIsContainer)) {
            if ($_.PSIsContainer) { "dir $relative" }
            else { "$((Get-FileHash -LiteralPath $_.FullName).Hash) $relative" }
        }
    })
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($lines -join "`n")))
}

function Test-ExpectedStageCandidate($Entry, [string]$Path) {
    if (!$Entry.candidate -and $Entry.target -eq $pathingStageConfig) {
        return !(Get-SafeStageItem $Path).PSIsContainer
    }
    return (Get-StageFingerprint $Path $Entry.target) -ceq $Entry.candidate
}

function Assert-ActiveNavigationStage([string]$Runtime) {
    $item = Get-SafeStageItem "$Runtime\NavTest\stage-active\journal.json"
    if (!$item -or $item.PSIsContainer) { throw 'Private staging journal is missing' }
    $journal = Get-Content -LiteralPath $item.FullName -Raw | ConvertFrom-Json -AsHashtable
    if ($journal.runtime -cne $Runtime -or !$journal.entries.Count) { throw 'Invalid private staging journal' }
    foreach ($entry in $journal.entries) {
        if ($entry.target -notin $stageTargets -or !(Test-ExpectedStageCandidate $entry (Join-Path $Runtime $entry.target))) {
            throw "Unexpected change to staged private input $($entry.target)"
        }
    }
}

function Get-WaypointsStageBundle([string]$MapId, [string]$Folder) {
    $alias = switch ($MapId.ToLowerInvariant()) {
        { $_ -in 'factory4_day','factory4_night' } { 'factory4' }
        { $_ -in 'sandbox','sandbox_high' } { 'sandbox' }
        default { $_ }
    }
    if (!$waypointsBundles.ContainsKey($alias)) { throw "No pinned Waypoints bundle alias for $MapId" }
    if (!$Folder) { throw 'Set WAYPOINTS_NAVMESH or provide -WaypointsNavmesh with the extracted navmesh folder' }
    $directory = Get-SafeStageItem ($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Folder))
    if (!$directory.PSIsContainer) { throw 'Missing Waypoints bundle directory' }
    if ($MapId -eq 'sandbox_high' -and (Get-SafeStageItem (Join-Path $directory.FullName 'sandbox_high-navmesh.bundle'))) {
        $alias = 'sandbox_high'
    }
    $filename = "$alias-navmesh.bundle"
    $source = Get-SafeStageItem (Join-Path $directory.FullName $filename)
    if (!$source -or $source.PSIsContainer) { throw "Missing matching Waypoints bundle $filename for $MapId" }
    $hash = (Get-FileHash -LiteralPath $source.FullName).Hash
    $manifestHash = switch ("$($MapId.ToLowerInvariant())/$hash") {
        'bigmap/BF1F07535573F558043B0219D6114EE3E631192338AEC763E672E01041A74968' { '8B6EE48E3192E98839ADF28AA660D04A83D2445EF3A586E6BC4F7E20BD3CBC14' }
        'sandbox/4475D8B9D1033799B17E8109FCADAC9E529CB2A5623D2C891D5E5C3E81CB2FDD' { '583B23B606A92E6D28E21EE474329048439E902C1B76C6DCD443BA8E26EC4D80' }
        'sandbox_high/F1FD6A1FFE9D59C91EA616BFB924E65F7681D8F88AC62D54907716FF3D619F85' { '23807E3922DECEA08D94CED8B80B95599890704C170D3AE384C30BF04853BC03' }
    }
    if ($manifestHash -and $alias -eq $MapId) {
        $recipe = Get-SafeStageItem (Join-Path $directory.FullName "$alias-navmesh.json")
        if (!$recipe -or $recipe.PSIsContainer -or (Get-FileHash -LiteralPath $recipe.FullName).Hash -cne $manifestHash) {
            throw "Missing or mismatched $alias conversion manifest"
        }
    } elseif ($hash -cne $waypointsBundles[$alias]) { throw "Waypoints bundle hash mismatch for $MapId ($filename)" }
    [ordered]@{
        source = $source.FullName
        manifest = [ordered]@{ file = "$waypointsStagePath\navmesh\$filename".Replace('\','/'); sha256 = $hash; alias = $alias }
    }
}

function Get-NavigationStack([string]$Navigation, [bool]$Sain, [bool]$Orbit, [bool]$Mixer, [bool]$Waypoints, [bool]$ExplicitBundle) {
    $current = $Navigation -eq 'Current'
    [ordered]@{
        orbit = $current -and $Orbit
        sain = $current -and $Sain
        mixer = $current -and $Mixer
        pathing = $Navigation -in 'Current','Pathing','Combined'
        waypoints = ($current -and $Waypoints) -or $Navigation -in 'Waypoints','Combined','WaypointsOnly'
        bundle = ($current -and $ExplicitBundle) -or $Navigation -in 'Waypoints','Combined'
    }
}

function Get-PrivateStageFiles([string]$Runtime) {
    $patchers = @(Get-SafeStageTree (Get-SafeStageItem "$Runtime\BepInEx\patchers"))
    if ($patchers.Count -ne 2 -or !$patchers[0].PSIsContainer -or $patchers[1].PSIsContainer -or
        $patchers[1].Name -ne 'sptushonka-prepatch.dll') { throw 'Unexpected private patcher set' }
    foreach ($root in $clientStageRoot, $serverStageRoot) {
        $known = if ($root -eq $clientStageRoot) { $clientStagePackages } else { $serverStagePackages }
        $directory = Get-SafeStageItem (Join-Path $Runtime $root)
        if (!$directory.PSIsContainer) { throw "Missing private plugin directory $root" }
        foreach ($package in Get-ChildItem -LiteralPath $directory.FullName -Force) {
            if (!$known.Contains($package.Name)) { throw "Unexpected private plugin input $($package.Name) in $root" }
            foreach ($item in Get-SafeStageTree $package | Where-Object { !$_.PSIsContainer }) {
                $relative = if ($package.PSIsContainer) { [IO.Path]::GetRelativePath($package.FullName, $item.FullName) } else { '' }
                if ($item.Extension -in '.dll','.exe' -and $relative -notin $known[$package.Name]) {
                    throw "Unexpected private plugin binary $($item.FullName)"
                }
                $item
            }
        }
    }
}

function Assert-NavigationStage([IO.FileInfo[]]$Files, $Stack, [bool]$Scanner, $Bundle) {
    $required = [ordered]@{
        'NavRaidDriver.dll' = $true; 'RaidObserver.dll' = $true; 'NavScanner.dll' = $Scanner
        'PathingFixes.dll' = $Stack.pathing; 'DrakiaXYZ-Waypoints.dll' = $Stack.waypoints
        'DrakiaXYZ-BigBrain.dll' = $Stack.sain; 'SAIN.dll' = $Stack.sain; 'SAINServerMod.dll' = $Stack.sain
        'ORBIT.dll' = $Stack.orbit; 'Orbit.Server.dll' = $Stack.orbit; 'OrbitObserver.dll' = $Stack.orbit
        'SAINPersonalityMixer.dll' = $Stack.mixer
    }
    foreach ($name in $required.Keys) {
        if (@($Files | Where-Object Name -eq $name).Count -ne [int]$required[$name]) {
            throw "Unexpected count of $name in the private runtime"
        }
    }
    $bundles = @($Files | Where-Object { $_.DirectoryName -like '*\DrakiaXYZ-Waypoints\navmesh*' })
    if ($bundles.Count -ne [int]$Stack.bundle -or ($Stack.bundle -and
        ($bundles[0].Name -cne "$($Bundle.alias)-navmesh.bundle" -or (Get-FileHash -LiteralPath $bundles[0].FullName).Hash -cne $Bundle.sha256))) {
        throw 'Unexpected Waypoints bundles in the private runtime'
    }
}

function Move-StageItem([string]$Source, [string]$Target) {
    $item = Get-SafeStageItem $Source
    if (!$item -or (Get-SafeStageItem $Target)) { throw "Invalid private stage move $Source to $Target" }
    if ($item.PSIsContainer) { [IO.Directory]::Move($Source, $Target) }
    else { [IO.File]::Move($Source, $Target) }
}

function Remove-StageTree([string]$Parent, [string]$Path) {
    $item = Get-SafeStageItem $Path
    if (!$item -or !$item.PSIsContainer -or $item.Parent.FullName -ne $Parent -or
        $item.Name -cnotmatch '^stage-[0-9a-f]{32}$') { throw 'Unexpected private staging scratch directory' }
    $null = Get-SafeStageTree $item
    Remove-Item -LiteralPath $item.FullName -Recurse -Force
}

function Restore-NavigationStage([string]$Runtime) {
    $root = Join-Path $Runtime 'NavTest'
    $active = Join-Path $root 'stage-active'
    if (!(Get-SafeStageItem $active)) { return }
    $null = Get-SafeStageTree (Get-SafeStageItem $active)
    $journal = Get-Content -LiteralPath "$active\journal.json" -Raw | ConvertFrom-Json -AsHashtable
    if ($journal.runtime -cne $Runtime -or $journal.entries.Count -eq 0) { throw 'Invalid private staging journal' }
    $seen = @{}
    foreach ($entry in $journal.entries) {
        if ($entry.target -notin $stageTargets -or $seen.ContainsKey($entry.target) -or !$entry.Contains('candidate') -or
            ($null -ne $entry.original -and $entry.original -cnotmatch '^[0-9A-F]{64}$') -or
            ($null -ne $entry.candidate -and $entry.candidate -cnotmatch '^[0-9A-F]{64}$')) { throw 'Invalid private staging entry' }
        $seen[$entry.target] = $true
    }
    for ($i = $journal.entries.Count - 1; $i -ge 0; $i--) {
        $entry = $journal.entries[$i]
        $target = Join-Path $Runtime $entry.target
        $saved = "$active\saved\$i"
        $ready = "$active\ready\$i"
        $retired = "$active\retired\$i"
        $liveItem = Get-SafeStageItem $target
        if ($null -ne $entry.original -and !(Get-SafeStageItem $saved)) {
            if ((Get-StageFingerprint $target) -cne $entry.original) { throw "Unverified original private input $($entry.target)" }
            continue
        }
        if ($null -ne $entry.original -and (Get-StageFingerprint $saved) -cne $entry.original) {
            throw "Unverified private backup $($entry.target)"
        }
        if ($liveItem) {
            $generatedConfig = $entry.target -eq $pathingStageConfig -and !$entry.original -and !$liveItem.PSIsContainer
            if ((!$entry.candidate -and !$generatedConfig) -or (Get-SafeStageItem $ready) -or (Get-SafeStageItem $retired)) {
                throw "Unexpected input at private staging target $($entry.target)"
            }
            $null = Get-SafeStageTree $liveItem
            Move-StageItem $target $retired
        }
        if ($null -ne $entry.original) {
            Move-StageItem $saved $target
            if ((Get-StageFingerprint $target) -cne $entry.original) { throw "Private input did not restore $($entry.target)" }
        }
    }
    $changed = $false
    $contaminated = $false
    for ($i = 0; $i -lt $journal.entries.Count; $i++) {
        $retiredPath = "$active\retired\$i"
        $retired = Get-StageFingerprint $retiredPath
        $ready = Get-StageFingerprint "$active\ready\$i"
        if ($retired -and $retired -cne $journal.entries[$i].candidate) {
            $changed = $true
            if (!(Test-ExpectedStageCandidate $journal.entries[$i] $retiredPath)) { $contaminated = $true }
        }
        if ($ready -and $ready -cne $journal.entries[$i].candidate) { $changed = $contaminated = $true }
    }
    $prefix = if ($changed) { 'stage-quarantine-' } else { 'stage-' }
    $done = Join-Path $root ($prefix + [guid]::NewGuid().ToString('N'))
    Move-StageItem $active $done
    if ($contaminated) { throw "Unexpected changes to staged files preserved in $done" }
    if ($changed) { Write-Warning "Generated settings preserved in $done" }
    else { Remove-StageTree $root $done }
}

function Set-NavigationStage([string]$Runtime, [System.Collections.IDictionary]$Deploy, $Bundle = $null, [scriptblock]$BeforeMove, $Trial) {
    $root = Join-Path $Runtime 'NavTest'
    $active = Join-Path $root 'stage-active'
    if (!(Get-SafeStageItem $root).PSIsContainer -or (Get-SafeStageItem $active) -or !$Deploy.Count) {
        throw 'Private staging directory is unavailable or still active'
    }
    $null = Get-PrivateStageFiles $Runtime
    $scratch = Join-Path $root ('stage-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $scratch, "$scratch\saved", "$scratch\ready", "$scratch\retired"
    $entries = [collections.generic.list[object]]::new()
    try {
        foreach ($target in $Deploy.Keys) {
            if ($target -notin $stageTargets) { throw "Unexpected private staging target $target" }
            $sources = $Deploy[$target]
            $ready = "$scratch\ready\$($entries.Count)"
            $entry = [ordered]@{ target = $target; candidate = $null; original = Get-StageFingerprint (Join-Path $Runtime $target) }
            $entries.Add($entry)
            if (!$sources.Count) { continue }
            $single = $target -in $mixerStageConfig,$pathingStageConfig
            if (!$single) { $null = New-Item -ItemType Directory -Path $ready }
            foreach ($source in $sources) {
                $item = Get-SafeStageItem $source
                if (!$item) { throw "Missing build input $source" }
                $fingerprint = Get-StageFingerprint $source
                Copy-Item -LiteralPath $source -Destination $ready -Recurse
                $copy = if ($single) { $ready } else { Join-Path $ready $item.Name }
                if ((Get-StageFingerprint $copy) -cne $fingerprint) { throw "Mismatched staged input $source" }
            }
            if ($target -eq $waypointsStagePath -and $Bundle) {
                $navmesh = New-Item -ItemType Directory -Path "$ready\navmesh"
                Copy-Item -LiteralPath $Bundle.source -Destination $navmesh.FullName
                $copy = Join-Path $navmesh.FullName "$($Bundle.manifest.alias)-navmesh.bundle"
                if ((Get-FileHash -LiteralPath $copy).Hash -cne $Bundle.manifest.sha256) { throw 'Mismatched staged Waypoints bundle' }
            }
            if ($Trial -and $target -eq "$clientStageRoot\NavTest.PathingFixes") {
                foreach ($ext in 'bundle','json') {
                    $relative = "fills\interchange-navmesh.$ext"
                    $source = Get-SafeStageItem (Join-Path $Trial.directory $relative)
                    $copy = Get-SafeStageItem (Join-Path $ready $relative)
                    if (!$source -or $source.PSIsContainer -or !$copy -or $copy.PSIsContainer) { throw 'Missing trial or original fill' }
                    Copy-Item -LiteralPath $source.FullName -Destination $copy.FullName -Force
                    $key = if ($ext -eq 'bundle') { 'bundle' } else { 'manifest' }
                    if ((Get-FileHash -LiteralPath $copy.FullName).Hash -cne $Trial.identity[$key]) { throw 'Mismatched Interchange trial' }
                }
            }
            $entry.candidate = Get-StageFingerprint $ready
        }
        [IO.File]::WriteAllText("$scratch\journal.json", ([ordered]@{ runtime = $Runtime; entries = $entries } | ConvertTo-Json -Depth 5 -Compress))
        Move-StageItem $scratch $active
        for ($i = 0; $i -lt $entries.Count; $i++) {
            $entry = $entries[$i]
            $target = Join-Path $Runtime $entry.target
            if ($null -ne $entry.original) { Move-StageItem $target "$active\saved\$i" }
            if ($BeforeMove) { & $BeforeMove $entry.target }
            if ($entry.candidate) { Move-StageItem "$active\ready\$i" $target }
        }
    } catch {
        Restore-NavigationStage $Runtime
        throw
    } finally {
        if (Get-SafeStageItem $scratch) { Remove-StageTree $root $scratch }
    }
}

function Get-OverridePath([string]$Runtime, [string]$Target) {
    if ($Target -ne 'SPT_Runtime\SPT_Data\database\templates\locationServices.json' -and
        $Target -notmatch '^SPT_Runtime\\SPT_Data\\database\\locations\\[a-zA-Z0-9_]+\\base\.json$') {
        throw "Unexpected private override target $Target"
    }
    $item = Get-SafeStageItem (Join-Path $Runtime $Target)
    if (!$item -or $item.PSIsContainer) { throw "Missing private override target $Target" }
    $item.FullName
}

function Restore-PrivateOverrides([string]$Runtime) {
    $root = Join-Path $Runtime 'NavTest'
    $active = Join-Path $root 'overrides-active'
    if (!(Get-SafeStageItem $active)) { return }
    $null = Get-SafeStageTree (Get-SafeStageItem $active)
    $journal = Get-Content -LiteralPath "$active\journal.json" -Raw | ConvertFrom-Json -AsHashtable
    if ($journal.runtime -cne $Runtime -or $journal.entries.Count -notin 1,2) { throw 'Invalid private override journal' }
    $seen = @{}
    foreach ($entry in $journal.entries) {
        if ($seen.ContainsKey($entry.target) -or $entry.original -cnotmatch '^[0-9A-F]{64}$' -or
            $entry.candidate -cnotmatch '^[0-9A-F]{64}$') { throw 'Invalid private override journal entry' }
        $seen[$entry.target] = $true
        $null = Get-OverridePath $Runtime $entry.target
    }
    for ($i = 0; $i -lt $journal.entries.Count; $i++) {
        $entry = $journal.entries[$i]
        $target = Get-OverridePath $Runtime $entry.target
        $live = (Get-FileHash -LiteralPath $target).Hash
        if ($live -ceq $entry.original) { continue }
        $saved = "$active\$i.original"
        if ($live -cne $entry.candidate -or (Get-FileHash -LiteralPath $saved).Hash -cne $entry.original) {
            throw "Unverified private override state $($entry.target)"
        }
        [IO.File]::Move($saved, $target, $true)
        if ((Get-FileHash -LiteralPath $target).Hash -cne $entry.original) { throw "Private override did not restore $($entry.target)" }
    }
    $done = Join-Path $root ('stage-' + [guid]::NewGuid().ToString('N'))
    Move-StageItem $active $done
    Remove-StageTree $root $done
}

function Set-PrivateOverrides([string]$Runtime, [System.Collections.IDictionary]$Overrides, [scriptblock]$AfterApply) {
    if (!$Overrides.Count) { return }
    $root = Join-Path $Runtime 'NavTest'
    $active = Join-Path $root 'overrides-active'
    if (!(Get-SafeStageItem $root).PSIsContainer -or (Get-SafeStageItem $active) -or $Overrides.Count -gt 2) {
        throw 'Private override directory is unavailable or still active'
    }
    $scratch = Join-Path $root ('stage-' + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $scratch
    $entries = [collections.generic.list[object]]::new()
    try {
        foreach ($target in $Overrides.Keys) {
            $path = Get-OverridePath $Runtime $target
            $i = $entries.Count
            $saved = "$scratch\$i.original"
            $ready = "$scratch\$i.override"
            [IO.File]::Copy($path, $saved)
            [IO.File]::WriteAllText($ready, $Overrides[$target])
            $entries.Add([ordered]@{
                target = $target; original = (Get-FileHash -LiteralPath $saved).Hash; candidate = (Get-FileHash -LiteralPath $ready).Hash
            })
        }
        [IO.File]::WriteAllText("$scratch\journal.json", ([ordered]@{ runtime = $Runtime; entries = $entries } | ConvertTo-Json -Depth 5 -Compress))
        Move-StageItem $scratch $active
        for ($i = 0; $i -lt $entries.Count; $i++) {
            $entry = $entries[$i]
            $target = Get-OverridePath $Runtime $entry.target
            $ready = "$active\$i.override"
            if ((Get-FileHash -LiteralPath $target).Hash -cne $entry.original -or
                (Get-FileHash -LiteralPath $ready).Hash -cne $entry.candidate) { throw "Private override inputs changed $($entry.target)" }
            [IO.File]::Move($ready, $target, $true)
            if ((Get-FileHash -LiteralPath $target).Hash -cne $entry.candidate) { throw "Private override did not apply $($entry.target)" }
            if ($AfterApply) { & $AfterApply $entry.target }
        }
    } catch {
        Restore-PrivateOverrides $Runtime
        throw
    } finally {
        if (Get-SafeStageItem $scratch) { Remove-StageTree $root $scratch }
    }
}
