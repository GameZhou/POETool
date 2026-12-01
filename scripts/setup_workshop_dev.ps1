# SPDX-License-Identifier: GPL-3.0-only
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$cache = Join-Path $env:LOCALAPPDATA 'ExileWorkshop/build'
$tools = Join-Path $env:LOCALAPPDATA 'ExileWorkshop/tools'
$workspaceRuntime = Join-Path $repo '.workshop-dev'
$seed = Join-Path $cache 'runtime-base.zip'
$digest = '562f73b8c5f13dffe4e6db4bfbdb140740bf13e2a1e98599b047ee8eb23c417f'
$url = 'https://github.com/GameZhou/POETool/releases/download/workshop-20261201170212/workshop-dev-runtime-0.5.5-windows-x64.zip'
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (-not [Environment]::Is64BitOperatingSystem) { throw '64-bit Windows is required.' }
foreach ($dir in @($cache,$tools)) { [IO.Directory]::CreateDirectory($dir) | Out-Null }

function Get-VerifiedArchive([string]$Address, [string]$Path, [string]$Hash) {
    if ([IO.File]::Exists($Path) -and (Get-FileHash -LiteralPath $Path).Hash -eq $Hash) { return }
    $temp = "$Path.$([guid]::NewGuid().ToString('N')).download"
    try {
        Write-Host "Downloading $([IO.Path]::GetFileName($Path))..."
        & curl.exe --fail --location --silent --show-error --retry 3 --output $temp $Address
        if ($LASTEXITCODE -ne 0) { throw "Download failed: $Address" }
        if ((Get-FileHash -LiteralPath $temp).Hash -ne $Hash) { throw "SHA-256 mismatch: $Address" }
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temp,$Path,$null) }
        else { [IO.File]::Move($temp,$Path) }
    } finally {
        if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}

function Install-Tool([string]$Address, [string]$Hash, [string]$Name) {
    $exe = Join-Path $tools $Name
    if ([IO.File]::Exists($exe)) { return }
    $archive = Join-Path $cache ($Address.Split('/')[-1])
    Get-VerifiedArchive $Address $archive $Hash
    $zip = [IO.Compression.ZipFile]::OpenRead($archive)
    $temp = "$exe.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        $entries = @($zip.Entries | Where-Object { $_.Name -eq $Name })
        if ($entries.Count -ne 1) { throw "Expected one $Name in $archive" }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entries[0],$temp)
        [IO.File]::Move($temp,$exe)
    } finally {
        $zip.Dispose()
        if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}

Get-VerifiedArchive $url $seed $digest
if (-not [IO.Directory]::Exists($workspaceRuntime)) {
    $staging = Join-Path $repo ('.workshop-dev-' + [guid]::NewGuid().ToString('N'))
    Write-Host 'Extracting the development runtime...'
    [IO.Compression.ZipFile]::ExtractToDirectory($seed,$staging)
    [IO.File]::WriteAllText((Join-Path $staging '.seed-sha256'),$digest)
    [IO.Directory]::Move($staging,$workspaceRuntime)
}
$runtime = Join-Path $workspaceRuntime 'ExileWorkshop/runtime'
$python = Join-Path $runtime 'python/python.exe'
$marker = Join-Path $workspaceRuntime '.seed-sha256'
if (-not [IO.File]::Exists($marker) -or [IO.File]::ReadAllText($marker).Trim() -ne $digest -or
    -not [IO.File]::Exists($python) -or -not [IO.File]::Exists((Join-Path $runtime 'pob2/PathOfBuilding-PoE2/src/Launch.lua'))) {
    throw 'The existing .workshop-dev is incomplete or from another runtime. Rename it and run setup again.'
}
Install-Tool 'https://github.com/astral-sh/uv/releases/download/0.13.10/uv-x86_64-pc-windows-msvc.zip' '297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683' 'uv.exe'
Install-Tool 'https://github.com/cli/cli/releases/download/v2.106.0/gh_2.106.0_windows_amd64.zip' 'd406f442ca0baa3d3e9c695e9cded1aa48e67dad3294b8947e5ab84f980b4844' 'gh.exe'
$userCache = if ($env:POE2BRAIN_CACHE_DIR) { $env:POE2BRAIN_CACHE_DIR } else { Join-Path $env:USERPROFILE '.cache/poe2brain' }
$locale = Join-Path $userCache 'locale'
[IO.Directory]::CreateDirectory($locale) | Out-Null
foreach ($file in Get-ChildItem -LiteralPath (Join-Path $workspaceRuntime 'ExileWorkshop/data/locale') -Filter '*.json' -File) {
    $target = Join-Path $locale $file.Name
    if (-not [IO.File]::Exists($target)) { [IO.File]::Copy($file.FullName,$target) }
}
Push-Location -LiteralPath $repo
try {
    & (Join-Path $tools 'uv.exe') sync --locked --python $python --group dev
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed ($LASTEXITCODE)" }
} finally { Pop-Location }
Write-Host 'Ready. Run the VS Code development or test task.'
