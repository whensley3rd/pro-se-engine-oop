<#
  Copy Ghostscript and Tesseract OCR into the app folder so the installer needs nothing else
  except Google Chrome (the app drives the user's own Chrome; it is not bundled).

  Called by build.ps1 after PyInstaller. Sources are the copies installed on the BUILD machine:
    winget install ArtifexSoftware.GhostScript
    winget install UB-Mannheim.TesseractOCR

  Result:  dist\ProSeEngine\vendor\gs\{bin,lib,Resource,iccprofiles}
           dist\ProSeEngine\vendor\tesseract\{tesseract.exe,*.dll,tessdata\...}
           dist\ProSeEngine\vendor\THIRD-PARTY-NOTICES.txt  (+ license texts)
  app/paths.py:vendor_bin_dirs() puts vendor\gs\bin and vendor\tesseract on PATH when frozen.
#>
param([string]$AppDir = "dist\ProSeEngine")

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$app = Join-Path $root $AppDir
$vendor = Join-Path $app "vendor"

# ── Locate the build machine's installs ───────────────────────────────────────────────
$gsExe = (Get-Command gswin64c -ErrorAction SilentlyContinue).Source
if (-not $gsExe) {
    $gsExe = Get-ChildItem "C:\Program Files\gs\gs*\bin\gswin64c.exe" -ErrorAction SilentlyContinue |
             Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $gsExe) { throw "Ghostscript not found on this machine. Install it:  winget install ArtifexSoftware.GhostScript" }
$gsRoot = Split-Path (Split-Path $gsExe -Parent) -Parent

$tessExe = (Get-Command tesseract -ErrorAction SilentlyContinue).Source
if (-not $tessExe) {
    $tessExe = @("C:\Program Files\Tesseract-OCR\tesseract.exe", "C:\Program Files (x86)\Tesseract-OCR\tesseract.exe") |
               Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $tessExe) { throw "Tesseract not found on this machine. Install it:  winget install UB-Mannheim.TesseractOCR" }
$tessRoot = Split-Path $tessExe -Parent

$gsVersion = (& $gsExe --version).Trim()
$tessVersion = ((& $tessExe --version 2>&1) | Select-Object -First 1).ToString().Trim()
Write-Host "Bundling Ghostscript $gsVersion from $gsRoot"
Write-Host "Bundling $tessVersion from $tessRoot"

# ── Ghostscript: runtime pieces only (no docs, examples or uninstaller) ─────────────────
$gsDest = Join-Path $vendor "gs"
if (Test-Path $vendor) { Remove-Item $vendor -Recurse -Force }
New-Item -ItemType Directory -Force $gsDest | Out-Null
foreach ($d in "bin", "lib", "Resource", "iccprofiles") {
    $src = Join-Path $gsRoot $d
    if (Test-Path $src) { Copy-Item $src (Join-Path $gsDest $d) -Recurse -Force }
}
Copy-Item (Join-Path $gsRoot "doc\COPYING") (Join-Path $gsDest "COPYING-AGPL-3.0.txt") -Force

# ── Tesseract: the executable, its DLLs, English + orientation data (no training tools) ─
$tessDest = Join-Path $vendor "tesseract"
New-Item -ItemType Directory -Force (Join-Path $tessDest "tessdata") | Out-Null
Copy-Item (Join-Path $tessRoot "tesseract.exe") $tessDest -Force
Copy-Item (Join-Path $tessRoot "*.dll") $tessDest -Force
$td = Join-Path $tessRoot "tessdata"
foreach ($f in "eng.traineddata", "osd.traineddata", "pdf.ttf") {
    if (Test-Path (Join-Path $td $f)) { Copy-Item (Join-Path $td $f) (Join-Path $tessDest "tessdata") -Force }
}
foreach ($d in "configs", "tessconfigs") {
    if (Test-Path (Join-Path $td $d)) { Copy-Item (Join-Path $td $d) (Join-Path $tessDest "tessdata\$d") -Recurse -Force }
}
Copy-Item (Join-Path $PSScriptRoot "licenses\Tesseract-LICENSE-Apache-2.0.txt") $tessDest -Force

# ── Notices (AGPL source offer for Ghostscript) ──────────────────────────────────────────
$notices = Get-Content (Join-Path $PSScriptRoot "THIRD-PARTY-NOTICES.txt") -Raw
$notices = $notices.Replace("{{GS_VERSION}}", $gsVersion).Replace("{{TESSERACT_VERSION}}", $tessVersion)
Set-Content -Path (Join-Path $vendor "THIRD-PARTY-NOTICES.txt") -Value $notices -Encoding UTF8

# ── Prove the bundled copies run on their own (clean PATH, no system install) ───────────
$savedPath = $env:PATH
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $gsOut = & (Join-Path $gsDest "bin\gswin64c.exe") --version
    if ($LASTEXITCODE -ne 0) { throw "bundled Ghostscript did not run" }
    $tOut = (& (Join-Path $tessDest "tesseract.exe") --list-langs 2>&1 | ForEach-Object { "$_" }) -join " "
    $tessExit = $LASTEXITCODE
    if ($tessExit -ne 0 -or $tOut -notmatch "\beng\b") { throw "bundled Tesseract did not run or has no English data (exit $tessExit): $tOut" }
} finally { $env:PATH = $savedPath }
$mb = [math]::Round((Get-ChildItem $vendor -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "Vendor tools staged and verified ($mb MB): Ghostscript $gsOut, Tesseract with English data." -ForegroundColor Green
