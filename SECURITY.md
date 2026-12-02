# Security policy

## Supported versions

Only the [latest release](https://github.com/mizuiroame/kanji-lens/releases/latest)
and the `main` branch get security fixes. Please check that a problem still
happens with them before reporting.

## Reporting a vulnerability

Please don't open a public issue for a security problem. Report it privately
instead: on this repository's **Security** tab, choose **Report a
vulnerability**. Say which version and Windows (or Linux) you used, what you
did and what happened, and, if you can, attach what shows it (a word list, a
settings file, a screenshot).

KanjiLens is a hobby project kept by one person. Reports are read and answered
as time allows; once a fix is released, the report can be made public, and
you're credited in the release notes unless you'd rather not be.

## Scope

In scope: KanjiLens' own code (the `kanjilens` package and the install
scripts) and how it uses its libraries. For instance, a file it reads that can
make it run code or write outside its data folder, a download it could be
tricked into taking from the wrong place, or another program or user on the PC
driving it.

Out of scope: the games themselves, Windows, Python, and bugs that belong to a
library alone (ONNX Runtime, RapidOCR, CTranslate2, SentencePiece, Qt). Please
report those upstream.

## How KanjiLens handles your data

- **It reads your screen.** In Hover mode it captures the window you picked
  (or the area you drew) about twice a second, and Capture freezes the whole
  screen once. Captures stay in memory: they're never written to disk or sent
  anywhere. It doesn't capture until you start Hover, the live panel or a
  Capture.
- **Offline after setup.** Reading, the dictionary and translation run on
  your PC. The network is used only to install and set up:
  - `scripts/install-windows.ps1` (and `install-linux.sh`) installs Python
    packages with pip, from PyPI (with an NVIDIA card, also NVIDIA's cuBLAS).
  - `kanjilens setup` downloads JMdict from EDRDG and the JLPT lists from a
    fixed commit of their GitHub repository, only over `https://` (a redirect
    to anything else is refused), at most 200 MB each.
  - The text reader (manga-ocr in ONNX, about 440 MB) is downloaded from this
    repository's `reader-1` GitHub release, and CAT-Translate from its
    `cat-translate-1` release; every file's SHA-256 is fixed in the code and
    checked. Argos Translate's ja→en model comes from argos-net.com as one
    archive whose SHA-256 is fixed too; KanjiLens unpacks it itself and skips
    any entry that would land outside its folder.
- **What's kept**, in `%APPDATA%\kanjilens` (`~/.local/share/kanjilens` on
  Linux): the dictionary (`dictionary.sqlite`), your known words and kanji
  (`user.sqlite`), `settings.json` and `kanjilens.log`. The log records what
  KanjiLens did and its errors, not the text it read. Nothing is encrypted;
  it's ordinary data in your user profile.
- **Only you can drive it.** `kanjilens capture` reaches the running window
  through a local socket that's open only to your own Windows user.

## Untrusted input

- **Known-word lists** you import (a list, CSV/TSV or an Anki export) are read
  as text, one word per line or the first column; nothing in them runs.
- **settings.json** is read as JSON, and an unreadable one is ignored.
- **Pictures** are read by Qt and the OCR libraries. The models are PyTorch
  and ONNX files from the sources above; a model file is code-like (PyTorch
  files can run code when loaded), so KanjiLens only loads the ones its
  libraries download from their official sources, never one from elsewhere.

The main risk is in what setup downloads: the Python packages and models come
from PyPI, PyTorch, Hugging Face and Argos Translate as their libraries fetch
them. Run setup on a network you trust.
