<#
  Build the Windows installer.

    packaging\build.ps1                 # app folder + Setup.exe
    packaging\build.ps1 -SkipInstaller  # app folder only (dist\ProSeEngine)

  Needs: Python 3.11+ on PATH, plus on THIS machine (their files are copied into the build):
      winget install ArtifexSoftware.GhostScript
      winget install UB-Mannheim.TesseractOCR
  For Setup.exe also Inno Setup 6:  winget install JRSoftware.InnoSetup
  Builds in a fresh venv so nothing from your own machine's site-packages leaks in.
#>
param([switch]$SkipInstaller)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

# Version comes from pyproject.toml
$version = (Select-String -Path "pyproject.toml" -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "Building ProSeEngine $version"

$venv = Join-Path $root "build\venv"
if (-not (Test-Path $venv)) { python -m venv $venv }
$py = Join-Path $venv "Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

& $py -m PyInstaller packaging\pro_se_engine.spec --noconfirm --distpath dist --workpath build\work
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# ── Bundle Ghostscript and Tesseract (copied from this machine's installs) ───────────────
& (Join-Path $PSScriptRoot "stage-vendor.ps1")
if ($LASTEXITCODE -ne 0 -and $null -ne $LASTEXITCODE) { throw "stage-vendor.ps1 failed" }

# ── Leak check: personal data must never ship ────────────────────────────────
$badNames = @("records.db", "gmail_token.json", "credentials.json", "token.json", ".env", "debug.log")
$leaks = Get-ChildItem "dist\ProSeEngine" -Recurse -File -Force | Where-Object {
    ($badNames -contains $_.Name) -or
    ($_.FullName -match "\\cases\\") -or
    ($_.FullName -match "\\\.claude\\") -or
    ($_.Name -like ".env.*")
}
if ($leaks) {
    $leaks | ForEach-Object { Write-Host "LEAK: $($_.FullName)" -ForegroundColor Red }
    throw "Personal/sensitive files found in dist\ProSeEngine - refusing to continue."
}
Write-Host "Leak check passed." -ForegroundColor Green

if ($SkipInstaller) { Write-Host "App folder: dist\ProSeEngine"; return }

$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("C:\Program Files (x86)\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") |
            Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup not found. Install it:  winget install JRSoftware.InnoSetup" }

& $iscc "/DAppVersion=$version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Installer: dist\ProSeEngine-Setup-$version.exe" -ForegroundColor Green
