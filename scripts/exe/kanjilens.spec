# PyInstaller recipe for the portable Windows build (CPU). Run it through scripts/build-exe.ps1.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parents[1]  # noqa: F821 - given by PyInstaller
SRC = ROOT / "src"

datas = [(str(SRC / "kanjilens" / "assets"), "kanjilens/assets"), (str(ROOT / "LICENSE"), ".")]
for package in ("manga_ocr", "rapidocr_onnxruntime", "unidic_lite", "sacremoses", "minisbd"):
    datas += collect_data_files(package)
for package in ("transformers", "tokenizers", "huggingface_hub", "safetensors", "torch", "manga-ocr"):
    datas += copy_metadata(package)

hidden = [
    "fugashi", "unidic_lite", "pynput.keyboard._win32", "pynput.mouse._win32",
    "argostranslate.package", "argostranslate.translate",
    *collect_submodules("rapidocr_onnxruntime"),
]
for family in ("vit", "bert", "bert_japanese", "vision_encoder_decoder", "encoder_decoder", "auto"):
    hidden += collect_submodules(f"transformers.models.{family}")

a = Analysis(  # noqa: F821
    [str(ROOT / "scripts" / "exe" / "launcher.py")],
    pathex=[str(SRC)],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "torchvision", "tensorflow",
              "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick"],
    module_collection_mode={"transformers": "pyz+py"},  # it reads its own sources to find its models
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
