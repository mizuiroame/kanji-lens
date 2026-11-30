# Install KanjiLens for the current user on Windows.
# Usage (from the repo folder):  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
param([switch]$NoTranslation)
$ErrorActionPreference = "Stop"

$Repo = Split-Path -Parent $PSScriptRoot
$AppDir = Join-Path $env:LOCALAPPDATA "KanjiLens"
$Venv = Join-Path $AppDir "venv"
$Py = Join-Path $Venv "Scripts\python.exe"

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.10+ is required. Install it from https://www.python.org/downloads/ (tick 'Add to PATH')."
}

New-Item -ItemType Directory -Force $AppDir | Out-Null
Write-Host ">> Creating virtual environment in $Venv"
python -m venv $Venv
& $Py -m pip install --upgrade pip | Out-Null

Write-Host ">> Installing CPU-only PyTorch"
& $Py -m pip install torch --index-url https://download.pytorch.org/whl/cpu

$Extras = if ($NoTranslation) { "ocr" } else { "ocr,translate" }
Write-Host ">> Installing KanjiLens [$Extras]"
& $Py -m pip install "$Repo[$Extras]"
if ($LASTEXITCODE -ne 0) { throw "KanjiLens could not be installed." }

$Exe = Join-Path $Venv "Scripts\kanjilens.exe"
Write-Host ">> Building dictionary"
if ($NoTranslation) { & $Exe setup } else { & $Exe setup --translation }

Write-Host ">> Pre-downloading the OCR model (~450 MB, one time)"
& $Py -c "from kanjilens.ocr import OcrEngine; OcrEngine().warm_up()"

Write-Host ">> Creating Start menu shortcuts"
$Programs = [Environment]::GetFolderPath("Programs")
$Shell = New-Object -ComObject WScript.Shell
$Pythonw = Join-Path $Venv "Scripts\pythonw.exe"
$Icon = Join-Path $AppDir "kanjilens.ico"
Copy-Item (Join-Path $Repo "src\kanjilens\assets\kanjilens.ico") $Icon -Force
foreach ($item in @(@("KanjiLens", "-m kanjilens"), @("KanjiLens Capture", "-m kanjilens capture"))) {
    $Link = $Shell.CreateShortcut((Join-Path $Programs "$($item[0]).lnk"))
    $Link.TargetPath = $Pythonw
    $Link.Arguments = $item[1]
    $Link.WorkingDirectory = $AppDir
    $Link.IconLocation = $Icon
    $Link.Save()
}

Write-Host ""
Write-Host "Done. Open 'KanjiLens' from the Start menu. Global capture hotkey: Ctrl+Alt+J"
