<#
.SYNOPSIS
  Build AppTracker.exe and the AppTracker-Setup.exe installer (unsigned by default).

.DESCRIPTION
  Prerequisites: frontend built (cd frontend; npm run build), Python deps plus
  pyinstaller installed, and Inno Setup 6 (ISCC.exe) for the installer step.

  Signing is optional and driven only by environment variables, so no
  certificate is needed to build and nothing secret is ever committed:
    APPTRACKER_SIGN_CERT_PATH      path to a .pfx file
    APPTRACKER_SIGN_CERT_PASSWORD  its password
    APPTRACKER_SIGN_TIMESTAMP_URL  optional, default http://timestamp.digicert.com
  When both of the first two are set, signtool signs AppTracker.exe (before it
  is packaged) and AppTracker-Setup.exe. Otherwise the build stays unsigned.

  Outputs in dist\: AppTracker.exe, AppTracker.exe.sha256,
  AppTracker-Setup.exe, AppTracker-Setup.exe.sha256. The updater downloads
  AppTracker.exe and REQUIRES AppTracker.exe.sha256 beside it, so publish both.

.PARAMETER SkipInstaller
  Build only AppTracker.exe and its checksum.
#>
param([switch]$SkipInstaller)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Get-Python {
    $venv = Join-Path $root 'backend\.venv\Scripts\python.exe'
    if (Test-Path $venv) { return $venv }
    return 'python'
}
$python = Get-Python

function Write-Checksum([string]$path) {
    $hash = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
    $name = Split-Path -Leaf $path
    # "<hex>  <name>" is the format the in-app updater parses.
    "$hash  $name" | Out-File -FilePath "$path.sha256" -Encoding ascii
    Write-Host "SHA256 $name = $hash"
}

function Find-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $kits = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
    if (Test-Path $kits) {
        $found = Get-ChildItem $kits -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match '\\x64\\' } |
            Sort-Object FullName -Descending | Select-Object -First 1
        if ($found) { return $found.FullName }
    }
    throw 'Signing was requested but signtool.exe was not found (install the Windows SDK).'
}

$signing = $env:APPTRACKER_SIGN_CERT_PATH -and $env:APPTRACKER_SIGN_CERT_PASSWORD
if ($signing -and -not (Test-Path -LiteralPath $env:APPTRACKER_SIGN_CERT_PATH)) {
    throw "APPTRACKER_SIGN_CERT_PATH does not exist: $($env:APPTRACKER_SIGN_CERT_PATH)"
}
if ($signing) { Write-Host 'Code signing: enabled' } else { Write-Host 'Code signing: skipped (unsigned build)' }

function Invoke-Sign([string]$file) {
    if (-not $signing) { return }
    $stamp = if ($env:APPTRACKER_SIGN_TIMESTAMP_URL) { $env:APPTRACKER_SIGN_TIMESTAMP_URL } else { 'http://timestamp.digicert.com' }
    & (Find-SignTool) sign /fd SHA256 /tr $stamp /td SHA256 `
        /f $env:APPTRACKER_SIGN_CERT_PATH /p $env:APPTRACKER_SIGN_CERT_PASSWORD $file
    if ($LASTEXITCODE -ne 0) { throw "signtool failed for $file" }
}

if (-not (Test-Path 'frontend\dist\index.html')) {
    throw 'frontend\dist is missing - run `npm run build` in frontend\ first.'
}

& $python backend\scripts\make_icon.py
& $python -m PyInstaller --noconfirm backend\apptracker.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

Invoke-Sign 'dist\AppTracker.exe'
# Hash after signing: signing rewrites the file, and the updater checks what it downloads.
Write-Checksum 'dist\AppTracker.exe'

if ($SkipInstaller) { return }

$version = (& $python -c "import sys; sys.path.insert(0, 'backend'); from app.version import __version__; print(__version__)").Trim()
$iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    foreach ($dir in @("${env:ProgramFiles(x86)}\Inno Setup 6", "$env:ProgramFiles\Inno Setup 6", "$env:LOCALAPPDATA\Programs\Inno Setup 6")) {
        if (Test-Path "$dir\ISCC.exe") { $iscc = "$dir\ISCC.exe"; break }
    }
}
if (-not $iscc) { throw 'Inno Setup 6 not found. Install it (winget install JRSoftware.InnoSetup) or pass -SkipInstaller.' }

& $iscc "/DAppVersion=$version" installer\AppTracker.iss
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed' }

Invoke-Sign 'dist\AppTracker-Setup.exe'
Write-Checksum 'dist\AppTracker-Setup.exe'
Write-Host "Done: dist\AppTracker-Setup.exe ($version)"
