[← README](../README.md)

# Credits & licenses

KanjiLens code: MIT (see [`LICENSE`](../LICENSE)). Downloaded at setup time, not redistributed:

- **JMdict**: © Electronic Dictionary Research and Development Group, [CC BY-SA 4.0](https://www.edrdg.org/edrdg/licence.html)
- **JLPT lists**: [open-anki-jlpt-decks](https://github.com/jamsinclair/open-anki-jlpt-decks) (MIT), based on Jonathan Waller's lists at [tanos.co.uk](http://www.tanos.co.uk/jlpt/) (CC BY)
- **manga-ocr**: Maciej Budyś (Apache-2.0). The text reader in this repo's `reader-1` release is its model in ONNX: the image encoder exported by [onnx-community](https://huggingface.co/onnx-community/manga-ocr-base-ONNX), the decoder by `scripts/export_reader.py`
- **RapidOCR / PP-OCRv3 text detector**: Apache-2.0
- **UniDic-lite**: BSD
- **fugashi**: MIT
- **Argos Translate**: MIT; its ja→en model is run directly with CTranslate2
- **CAT-Translate** (CyberAgent AI Lab, based on Sarashina2.2 by SB Intuitions): MIT. The one exception: copies converted to CTranslate2 are in this repo's `cat-translate-1` release, with their license
- **PySide6/Qt**: LGPLv3
- **genanki**: MIT; its dependency **frozendict**: LGPLv3
- **SoundCard**: BSD; **soundfile** (libsndfile, Opus): BSD / LGPL-2.1
- **py-fsrs**: MIT; **PyWinRT**: MIT

The screenshot in the README is an original scene made for this README.
