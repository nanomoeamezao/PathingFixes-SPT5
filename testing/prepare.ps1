param(
    [string]$SPTPath = $env:SPT_ROOT,
    [string]$SainStage = $env:SAIN_STAGE,
    [switch]$WithoutSain
)

$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot 'runtime'
if (!$SPTPath) { throw 'Provide -SPTPath or set SPT_ROOT for this shell' }
$source = (Resolve-Path -LiteralPath $SPTPath).ProviderPath
if ($root.StartsWith([IO.Path]::TrimEndingDirectorySeparator($source) + '\', [StringComparison]::OrdinalIgnoreCase) -or
    ((Get-Item -LiteralPath $PSScriptRoot).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Keep the private runtime separate from the source installation'
}
if (!$WithoutSain) {
    if (!$SainStage) { throw 'Provide -SainStage or use -WithoutSain' }
    $stage = (Resolve-Path -LiteralPath $SainStage).ProviderPath
    if (!(Test-Path -LiteralPath "$stage\BepInEx\plugins\SAIN\SAIN.dll") -or
        !(Test-Path -LiteralPath "$stage\SPT_Runtime\user\mods\Solarint-SAIN-ServerMod\SAINServerMod.dll") -or
        (Test-Path -LiteralPath "$stage\EscapeFromTarkov.exe") -or
        (Test-Path -LiteralPath "$stage\SPT_Runtime\user\profiles") -or
        $root.StartsWith([IO.Path]::TrimEndingDirectorySeparator($stage) + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'SainStage must be an extracted SAIN package, separate from the game and runtime'
    }
}
if ((Get-Item "$source\EscapeFromTarkov.exe").VersionInfo.FilePrivatePart -ne 48982) { throw 'EFT version changed' }
if ([Reflection.AssemblyName]::GetAssemblyName("$source\SPT_Runtime\SPTarkov.Server.Core.dll").Version -ne [version]'5.0.0.0') { throw 'SPT version changed' }
if (Test-Path -LiteralPath $root) { throw 'Runtime already exists. Reuse it for further tests.' }
if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 17698) {
    throw 'Private port 17698 is already in use'
}
if ((Get-Item -LiteralPath $PSScriptRoot).PSDrive.Free -lt 90GB) { throw 'Insufficient space for test installation' }
$profiles = @(Get-ChildItem "$source\SPT_Runtime\user\profiles" -Filter '*.json' -File | Where-Object {
    $data = Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json -AsHashtable -DateKind String
    $data.info.username -ceq 'SAINTest' -and $data.characters.pmc.Info.Nickname -ceq 'SAINTest' -and
    $data.info.wipe -eq $false -and $data.characters.pmc._id -ceq $_.BaseName -and
    $data.characters.pmc.UnlockedLocations -contains 'factory4_day'
})
if ($profiles.Count -ne 1) { throw 'Expected one unlocked SAINTest copy' }
function Copy-TestRuntimeTree([string]$relativePath) {
    $from = Join-Path $source $relativePath
    $to = Join-Path $root $relativePath
    if (!(Test-Path -LiteralPath $from -PathType Container)) { throw "Missing $relativePath" }
    Write-Output "Copying $relativePath"
    & robocopy.exe $from $to /E /XJ /R:2 /W:2 /MT:4 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { throw "Copy failed for $relativePath" }
}
$user = "$root\SPT_Runtime\user"
New-Item -ItemType Directory -Path "$user\profiles","$root\BepInEx\RaidObserver","$root\NavTest" | Out-Null
$firstRun = Get-Content -LiteralPath "$source\SPT_Runtime\user\sptRegistry\registry.json" -Raw | ConvertFrom-Json -AsHashtable
$id = $profiles[0].BaseName
$settings = @{}
foreach ($key in 'seasons_intro_shown','EEventType/Christmas',"pve_first_time_$id","tue_login_first_time_$id") {
    if ($firstRun.Contains($key) -and $firstRun[$key] -is [long]) { $settings[$key] = $firstRun[$key] }
}
New-Item -ItemType Directory -Force -Path "$user\sptRegistry" | Out-Null
$settings | ConvertTo-Json | Set-Content -LiteralPath "$user\sptRegistry\registry.json" -Encoding utf8NoBOM
foreach ($path in @('dotnet','D3D12','BepInEx\core','BepInEx\interop','BepInEx\unity-libs','BepInEx\patchers','BepInEx\plugins\sptushonka',
    'SPT_Runtime\SPT_Data','SPT_Runtime\user\sptSettings','SPT_Runtime\user\mods\Astar.DatabaseBypass')) { Copy-TestRuntimeTree $path }
foreach ($name in @('.doorstop_version','baselib.dll','doorstop_config.ini','dstorage.dll','dstoragecore.dll','EscapeFromTarkov.exe',
    'GameAssembly.dll','LICENSE-BEPINEX.txt','Logging.config','UnityPlayer.dll','version.dll','winhttp.dll')) {
    Copy-Item -LiteralPath "$source\$name" -Destination $root
}
Get-ChildItem "$source\SPT_Runtime" -File | Where-Object { $_.Extension -in '.dll','.json' -or $_.Name -eq 'SPT.Server.exe' } |
    Copy-Item -Destination "$root\SPT_Runtime"
New-Item -ItemType Directory -Path "$root\BepInEx\config" | Out-Null
foreach ($name in @('BepInEx.cfg','com.bepis.bepinex.configurationmanager.cfg','me.sol.sain.cfg','xyz.drakia.waypoints.cfg')) {
    Copy-Item -LiteralPath "$source\BepInEx\config\$name" -Destination "$root\BepInEx\config"
}
if (!$WithoutSain) { Get-ChildItem -LiteralPath $stage | Copy-Item -Destination $root -Recurse -Force }
$httpFile = "$root\SPT_Runtime\SPT_Data\configs\http.json"
$http = Get-Content -Raw -LiteralPath $httpFile | ConvertFrom-Json -AsHashtable
$http.ip = $http.backendIp = '127.0.0.1'
$http.port = $http.backendPort = 17698
$http | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $httpFile -Encoding utf8NoBOM

$regular = @('factory4_day','factory4_night','Interchange','Shoreline','Lighthouse','Woods','TarkovStreets','bigmap',
    'RezervBase','Sandbox','Sandbox_high','laboratory','laboratory_dark','Labyrinth')
$profile = Get-Content -Raw -LiteralPath $profiles[0].FullName | ConvertFrom-Json -AsHashtable -DateKind String
$pmc = $profile.characters.pmc
$locations = @(Get-ChildItem "$root\SPT_Runtime\SPT_Data\database\locations" -Directory | ForEach-Object {
    $file = Join-Path $_.FullName 'base.json'
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { return }
    $loc = Get-Content -Raw -LiteralPath $file | ConvertFrom-Json -AsHashtable
    $map = $loc.Id
    if ($map -notmatch '^[a-zA-Z0-9_]+$') { $map = $_.Name }
    $status = 'ready'
    $reason = ''
    if ($map -in 'Icebreaker','Terminal','Terminal_ui','Sandbox_start') { $status = 'scripted'; $reason = 'scripted-map-exclusion' }
    elseif ($map -notin $regular) {
        $status = if ($loc.Enabled) { 'excluded' } else { 'disabled' }
        $reason = 'outside-regular-map-list'
    }
    elseif ($map -eq 'Labyrinth') { $status = 'transition-only'; $reason = 'requires-entry-via-Shoreline' }
    elseif ($map -eq 'laboratory_dark' -and $loc.IsSecret) { $status = 'unavailable'; $reason = 'secret-variant-has-no-direct-map-entry' }

    $entry = [ordered]@{
        enabled = $loc.Enabled; locked = $loc.Locked; quest = $loc.LockedByQuest; onlinePve = $loc.ForceOnlineRaidInPVE
        minLevel = $loc.RequiredPlayerLevelMin; maxLevel = $loc.RequiredPlayerLevelMax; accessKeys = @($loc.AccessKeys).Count
    }
    if ($status -eq 'ready') {
        $loc.Enabled = $true
        $loc.Locked = $false
        $loc.ForceOnlineRaidInPVE = $false
        $loc.ForceOfflineRaidInPVE = $true
        $loc.RequiredPlayerLevelMin = 0
        if ($map -ne 'Sandbox') { $loc.RequiredPlayerLevelMax = 100 }
        $loc.AccessKeys = @()
        if ($loc.Contains('AccessKeysPvE')) { $loc.AccessKeysPvE = @() }
        if ($map -eq 'laboratory' -and $loc.access) {
            $loc.access.menu_PVE = @{}
            $loc.access.menu_PVP = @{}
        }
        if ($pmc.UnlockedLocations -notcontains $map) { $pmc.UnlockedLocations += $map }
        $loc | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $file -Encoding utf8NoBOM
    }
    [ordered]@{ map = $map; directory = $_.Name; status = $status; reason = $reason; entry = $entry }
})
$locations = @($regular | ForEach-Object {
    $mapId = $_
    $match = $locations | Where-Object map -eq $mapId
    if ($match) { $match }
    else { [ordered]@{ map = $mapId; directory = $mapId.ToLowerInvariant(); status = 'unavailable'; reason = 'missing-from-database' } }
}) + @($locations | Where-Object { $_.map -notin $regular })
ConvertTo-Json -InputObject $locations -Depth 8 | Set-Content -LiteralPath "$root\NavTest\locations.json" -Encoding utf8NoBOM
$seed = "$root\NavTest\$id.json"
$profile | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $seed -Encoding utf8NoBOM
Copy-Item -LiteralPath $seed -Destination "$user\profiles"
Copy-TestRuntimeTree 'EscapeFromTarkov_Data'
if ((Get-FileHash "$root\GameAssembly.dll").Hash -ne (Get-FileHash "$source\GameAssembly.dll").Hash) { throw 'Game assembly mismatch' }
@{ sain = !$WithoutSain } | ConvertTo-Json -Compress | Set-Content -LiteralPath "$root\NavTest\stack.json" -Encoding utf8NoBOM
[IO.File]::WriteAllText("$root\NavTest\ready", 'SPT 5.0.0 EFT 48982')
Write-Output 'Isolated test copy ready'
exit 0
