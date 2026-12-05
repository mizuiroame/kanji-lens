[← README](../README.md)

# Installing KanjiLens

## Windows

**Without Python:** download `KanjiLens-<version>-windows.zip` from the [latest release](https://github.com/mizuiroame/kanji-lens/releases/latest), unzip it and open `KanjiLens.exe` (keep the `_internal` folder next to it). Put the folder somewhere of yours, not in `Program Files`, so KanjiLens can update itself. The first start downloads about 600 MB. It reads text on any graphics card (DirectML), or on the CPU. The file isn't signed yet, so Windows may show a warning; see [Code signing](../README.md#code-signing).

**From the code, or CAT-Translate on an NVIDIA card** (requires Python 3.10+):

```powershell
git clone https://github.com/mizuiroame/kanji-lens; cd kanji-lens
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

This sets up a private Python environment in `%LOCALAPPDATA%\KanjiLens` with ONNX Runtime for any graphics card (DirectML; `-Cpu` leaves it on the CPU), and with an NVIDIA card the cuBLAS libraries CAT-Translate needs on it (~600 MB). It downloads the dictionary, the JLPT lists, the text reader (~450 MB) and the translation model, then adds **KanjiLens** to the Start menu. After that, everything runs offline. No PyTorch is needed.

## From source and Linux (experimental)

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[ocr,translate,dev]"
kanjilens setup --translation
kanjilens
```

On Linux, `scripts/install-linux.sh` does the same into `~/.local`. Window tracking needs X11 and `xdotool`.
