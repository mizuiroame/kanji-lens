# Build the portable Windows version (CPU): dist\KanjiLens-<version>-windows.zip
# Usage (from the repo folder):  powershell -ExecutionPolicy Bypass -File scripts\build-exe.ps1
#   -Venv     build environment; created if it doesn't exist. Needs Python 3.10-3.13.
#   -NoZip    stop after dist\KanjiLens (the release workflow signs KanjiLens.exe there, then zips)
#   -ZipOnly  only compress dist\KanjiLens
param([string]$Venv = (Join-Path $env:LOCALAPPDATA "KanjiLens-build"), [switch]$NoZip, [switch]$ZipOnly)
$ErrorActionPreference = "Stop"

$Repo = Split-Path -Parent $PSScriptRoot
$Dist = Join-Path $Repo "dist"
$Py = Join-Path $Venv "Scripts\python.exe"
$Ready = Join-Path $Venv "kanjilens-build-ready"  # written once everything is installed
$Pins = Join-Path $PSScriptRoot "exe\constraints.txt"
$MaxBytes = 2GB  # GitHub's limit for a release file

if (-not $ZipOnly -and -not (Test-Path $Ready)) {
    Write-Host ">> Creating the build environment in $Venv"
    python -m venv $Venv
    & $Py -m pip install "$Repo[ocr,translate]" pyinstaller -c $Pins
    if ($LASTEXITCODE -ne 0) { throw "The dependencies could not be installed." }
    # DirectML: text read on any graphics card. Same module as onnxruntime, which it replaces.
    & $Py -m pip uninstall -y onnxruntime
    & $Py -m pip install --force-reinstall --no-deps onnxruntime-directml -c $Pins
    if ($LASTEXITCODE -ne 0) { throw "ONNX Runtime (DirectML) could not be installed." }
    # The recipe takes the app from src, never from an installed copy.
    & $Py -m pip uninstall -y kanjilens
    New-Item -ItemType File -Force $Ready | Out-Null
}

$Match = Select-String -Path (Join-Path $Repo "pyproject.toml") -Pattern '^version = "(.+)"'
$Version = $Match.Matches[0].Groups[1].Value

if (-not $ZipOnly) {
    Write-Host ">> Building KanjiLens $Version"
    $Work = Join-Path $env:TEMP "kanjilens-pyinstaller"
    & $Py -m PyInstaller (Join-Path $PSScriptRoot "exe\kanjilens.spec") --noconfirm --distpath $Dist --workpath $Work
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
}
if ($NoZip) { Write-Host "Done: $(Join-Path $Dist 'KanjiLens')"; exit 0 }

$Zip = Join-Path $Dist "KanjiLens-$Version-windows.zip"
Write-Host ">> Compressing"
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path $Zip) { Remove-Item $Zip }
[IO.Compression.ZipFile]::CreateFromDirectory((Join-Path $Dist "KanjiLens"), $Zip, "Optimal", $true)
$Size = (Get-Item $Zip).Length
if ($Size -ge $MaxBytes) { throw "$Zip is too big for a GitHub release." }
Write-Host ("Done: {0} ({1:N0} MB)" -f $Zip, ($Size / 1MB))
Write-Host ("SHA256: {0}" -f (Get-FileHash $Zip -Algorithm SHA256).Hash)
