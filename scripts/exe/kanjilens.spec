# PyInstaller recipe for the portable Windows build (ONNX Runtime with DirectML). Run it through scripts/build-exe.ps1.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parents[1]  # noqa: F821 - given by PyInstaller
SRC = ROOT / "src"

datas = [(str(SRC / "kanjilens" / "assets"), "kanjilens/assets"), (str(ROOT / "LICENSE"), ".")]
for package in ("rapidocr_onnxruntime", "unidic_lite", "soundcard", "_soundfile_data", "genanki"):
    datas += collect_data_files(package)

hidden = [
    "fugashi", "unidic_lite", "pynput.keyboard._win32", "pynput.mouse._win32",
    *collect_submodules("rapidocr_onnxruntime"),
    "winrt.windows.media.speechsynthesis", "winrt.windows.storage.streams", "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
]
binaries = collect_dynamic_libs("onnxruntime")  # DirectML.dll with it

a = Analysis(  # noqa: F821
    [str(ROOT / "scripts" / "exe" / "launcher.py")],
    pathex=[str(SRC)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "torch", "torchvision", "tensorflow", "transformers",
              "argostranslate", "stanza", "spacy", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="KanjiLens",
    console=False,
    upx=False,
    icon=str(SRC / "kanjilens" / "assets" / "kanjilens.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="KanjiLens")  # noqa: F821
