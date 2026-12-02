# Install KanjiLens for the current user on Windows.
# Usage (from the repo folder):  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
#   -NoTranslation  skip the offline translation
#   -Cpu            don't use the graphics card
param([switch]$NoTranslation, [switch]$Cpu)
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

$Extras = if ($NoTranslation) { "ocr" } else { "ocr,translate" }
Write-Host ">> Installing KanjiLens [$Extras]"
& $Py -m pip install "$Repo[$Extras]"
if ($LASTEXITCODE -ne 0) { throw "KanjiLens could not be installed." }

if (-not $Cpu) {
    # DirectML reads text on any graphics card. It is the same module as onnxruntime, so it replaces it.
    Write-Host ">> Installing ONNX Runtime for the graphics card (DirectML)"
    & $Py -m pip uninstall -y onnxruntime | Out-Null
    & $Py -m pip install --force-reinstall --no-deps "onnxruntime-directml>=1.20"
    if ($LASTEXITCODE -ne 0) { throw "ONNX Runtime (DirectML) could not be installed." }
    $Nvidia = (Get-Command nvidia-smi -ErrorAction SilentlyContinue) -and -not $NoTranslation
    if ($Nvidia) {
        Write-Host ">> NVIDIA card: installing cuBLAS for CAT-Translate on the graphics card (~600 MB)"
        & $Py -m pip install "nvidia-cublas-cu12>=12.4"
        if ($LASTEXITCODE -ne 0) { Write-Host ">> cuBLAS could not be installed; CAT-Translate will use the CPU." }
    }
}

$Exe = Join-Path $Venv "Scripts\kanjilens.exe"
Write-Host ">> Building the dictionary and downloading the text reader (~450 MB, once)"
if ($NoTranslation) { & $Exe setup } else { & $Exe setup --translation }
if ($LASTEXITCODE -ne 0) { throw "The setup did not finish; run the script again to go on from there." }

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
