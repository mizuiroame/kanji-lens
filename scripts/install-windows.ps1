# Install KanjiLens for the current user on Windows.
# Usage (from the repo folder):  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
#   -NoTranslation  skip the offline translation
#   -Cpu            don't use the NVIDIA graphics card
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

function Get-TorchVariant {
    # cu126 covers GTX 900 to RTX 40; the RTX 50 family needs cu128.
    if ($Cpu -or -not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) { return "cpu" }
    $Gpu = @(nvidia-smi --query-gpu=name --format=csv,noheader)[0]
    if ($LASTEXITCODE -ne 0 -or -not $Gpu) { return "cpu" }
    Write-Host ">> Graphics card: $Gpu"
    if ($Gpu -match "RTX 50\d\d|Blackwell") { return "cu128" }
    return "cu126"
}

function Install-Torch([string]$Variant) {
    Write-Host ">> Installing PyTorch ($Variant)"
    # An update may switch between CPU and GPU builds; pip alone would keep the old one.
    $Current = (& $Py -c "import importlib.util as u; print(__import__('torch').__version__ if u.find_spec('torch') else 'none')")
    if ($Current -ne "none" -and $Current -notlike "*+$Variant") { & $Py -m pip uninstall -y torch | Out-Null }
    & $Py -m pip install torch --index-url "https://download.pytorch.org/whl/$Variant"
    if ($LASTEXITCODE -ne 0) { throw "PyTorch ($Variant) could not be installed." }
}

$Variant = Get-TorchVariant
if ($Variant -ne "cpu") { Write-Host ">> The GPU build of PyTorch is a ~2.5 GB download. Use -Cpu to skip it." }
Install-Torch $Variant
if ($Variant -ne "cpu") {
    & $Py -W ignore -c "import torch; assert torch.cuda.is_available(); torch.ones(8, device='cuda').sum().item()"
    if ($LASTEXITCODE -ne 0) {
        Write-Host ">> PyTorch can't use this graphics card; using the CPU instead. A newer NVIDIA driver may fix it."
        Install-Torch "cpu"
    }
}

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
