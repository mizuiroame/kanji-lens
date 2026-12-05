# KanjiLens

Read Japanese in PC games: **point the mouse at any word in the game** and get its reading, meaning, JLPT level, the whole sentence with furigana, and a translation, all in place and offline.

<img src="docs/hover.png" alt="Hovering 出会った in a game's dialogue box: the word is underlined and a card shows its reading, meanings, JLPT level, the sentence with furigana and a translation" width="100%">

- **Reads text where it is.** It finds every line in the game window on busy backgrounds and handles horizontal and vertical text. Where the game writes its own furigana, KanjiLens reads it and uses the game's reading (海上 as うなかみ, not the dictionary's かいじょう), also the next times the word comes back without it.
- **Furigana only where you need it.** Mark words or single kanji as known and their furigana disappears, in every conjugation.
- **Offline dictionary** (JMdict, 200k+ entries) with grammar of the inflected form (〜ている, 〜られる, 〜てくれ…).
- **Grammar notes** for each line, offline: particles, conjugations and set phrases (〜なければならない, 〜てから, 〜のに…), each rule tested against the dictionary the app ships.
- **Game panel**: a card for every line of the game, beside the game window or sharing the screen with it.
- **JLPT level** (N5–N1) of every word.
- **Sentence translation**, offline and approximate: Argos Translate, or **CAT-Translate**, much better with dialogue (a download from the Sentence tab, 1.4 GB, or 3.4 GB if your NVIDIA card has 10 GB or more).
- Never takes clicks or focus from the game.

Windows 10/11 is the tested platform. Linux (X11) should work but hasn't been tested on real hardware yet.

## Install (Windows)

**Without Python:** download `KanjiLens-<version>-windows.zip` from the [latest release](https://github.com/mizuiroame/kanji-lens/releases/latest), unzip it and open `KanjiLens.exe` (keep the `_internal` folder next to it). The first start downloads about 600 MB. It reads text on any graphics card (DirectML), or on the CPU. The file isn't signed yet, so Windows may show a warning; see [Code signing](#code-signing).

**From the code, or CAT-Translate on an NVIDIA card** (requires Python 3.10+):

```powershell
git clone https://github.com/mizuiroame/kanji-lens; cd kanji-lens
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

What the script sets up, and how to run from source or on Linux: [Installing KanjiLens](docs/INSTALL.md).

## Quick start

1. Press **Hover**, or **Ctrl+Alt+H** from anywhere, and pick the game's window.
2. Play normally.
3. **Point at a Japanese word** to see its reading, meaning, grammar, sentence and translation.

| Hotkey | What it does |
|---|---|
| **Ctrl+Alt+H** | Hover mode |
| **Ctrl+Alt+K** / **Ctrl+Alt+U** | Mark the word under the mouse as known / bring its furigana back |
| **Ctrl+Alt+S** | Add the word under the mouse to Study |
| **Ctrl+Alt+R** | Report a wrong reading or translation |
| **Ctrl+G** | Game panel |
| **Ctrl+Alt+T** | Translate everything on screen into the game panel |
| **Ctrl+Alt+L** | Live panel |
| **Ctrl+Alt+J** | Capture a box of the screen |
| **Ctrl+,** / **F1** | Settings / Help |

## Documentation

| Page | What's in it |
|---|---|
| [Installing](docs/INSTALL.md) | Windows, from source, Linux |
| [Hover mode](docs/HOVER.md) | The hover card, names, reporting mistakes, how it copes with real games |
| [Study and known words](docs/STUDY.md) | Known words and kanji, reviews, practice, voice, progress, Anki |
| [Game panel](docs/GAME-PANEL.md) | A card for every line, beside the game |
| [Other ways to read](docs/OTHER-WAYS.md) | Live panel, capture, the reader, command line |
| [Settings and first start](docs/SETTINGS.md) | Hotkeys, graphics card, updates, texthookers |
| [How it works](docs/HOW-IT-WORKS.md) | The pipeline, your data, the models |
| [Credits & licenses](docs/CREDITS.md) | Dictionary, models and libraries |
| [Code signing](docs/SIGNING.md) · [Security](SECURITY.md) | Signing policy, privacy, reporting vulnerabilities |

## Limitations

- **Translation is machine translation of modest quality.** Small offline models struggle with literary Japanese. Use the word meanings and the sentence breakdown to really understand a line.
- **Readings come from the dictionary**, so a name with a special reading in a story shows the common reading until you mark it.
- **Grammar notes cover the common patterns**, not every one; where the dictionary can't tell two meanings apart, the note says so instead of guessing.
- **JLPT levels are approximate.** There have been no official vocabulary lists since 2010, so these come from the community lists (Jonathan Waller / tanos.co.uk).
- **The first read of a screen takes a few seconds** while the OCR model loads. A small notice over the game says so.

## Code signing

KanjiLens has applied to the [SignPath Foundation](https://signpath.org) for code signing. Once accepted: free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org). Only `KanjiLens.exe` built by GitHub Actions from a release of this repository is signed. See the [code signing policy and privacy statement](docs/SIGNING.md#code-signing-policy).

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

KanjiLens code: MIT (see [`LICENSE`](LICENSE)). The dictionary **JMdict** is © Electronic Dictionary Research and Development Group, [CC BY-SA 4.0](https://www.edrdg.org/edrdg/licence.html). All the rest: [Credits & licenses](docs/CREDITS.md).
