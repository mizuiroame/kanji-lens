# KanjiLens

Read Japanese in games on **PC (Windows/Linux)** and **Steam Deck**. Grab the screen, and KanjiLens:

- **OCRs** the text (horizontal or vertical, light-on-dark game boxes included)
- adds **furigana only where you need it**: kanji you already know, and words you've marked as known, stay clean
- gives an **offline dictionary** per word (JMdict, 200k+ entries) and a **word-by-word sentence breakdown** with grammar notes (〜ている, 〜られる, 〜てくれ…)
- tags every word with its **JLPT level** (N5–N1) and shows the level mix of the sentence
- optional **offline sentence translation** (Argos Translate; approximate)

Everything runs locally. After the one-time setup no internet is needed.

```
勇者[ゆうしゃ]よ、よくぞ来[き]た。この剣[けん]で魔王[まおう]を倒[たお]してくれ。

  N5  来た       [来る / くる]   to come  <past / completed (-ta)>
  N3  倒してくれ [倒す / たおす] to throw down; to bring down  <te-form, do for me (-te kureru)>
```

## Install

### Steam Deck / Linux

In Desktop Mode, open Konsole:

```bash
git clone <this repo> ~/kanji-lens && cd ~/kanji-lens
bash scripts/install-linux.sh          # WITH_TRANSLATION=0 to skip the translation model
```

No root needed, and SteamOS's read-only system isn't touched. The script installs a private Python (via `uv`), CPU-only PyTorch, the dictionary, and the OCR model (~450 MB) into `~/.local`. It also adds **KanjiLens** to the app menu.

### Windows

Requires Python 3.10+.

```powershell
git clone <this repo>; cd kanji-lens
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

### From source (any OS)

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -e ".[ocr,translate,dev]"
kanjilens setup --translation
kanjilens
```

## Using it with games

| Where | How to capture |
|---|---|
| **Windows / Linux X11** | **Ctrl+Alt+J** (global hotkey) or the **Capture** button. The screen freezes and you drag a box around the text. |
| **Linux Wayland / Deck Desktop Mode** | Bind a system shortcut (KDE: *System Settings → Shortcuts → Add command*) to `kanjilens capture`. Uses `spectacle`/`grim` under the hood. |
| **Steam Deck Game Mode** | Take a Steam screenshot (**STEAM + R1**), then switch to KanjiLens (add it as a *Non-Steam Game*). **Watch screenshots** loads the new shot automatically, and you drag a box with the touchscreen. |

**Fixed region** is the killer feature for games: draw the box around the dialogue window once, turn on *Fixed region*, and every new screenshot is OCR'd immediately with no dragging.

### In the reader

| Action | Mouse / touch | Keyboard / Steam Input |
|---|---|---|
| Look up a word | click it | ← → (skips particles) |
| Mark word known / unknown | right-click → *I know …* | **K** |
| Mark a single kanji known | right-click → *I know kanji 食* | — |
| Toggle furigana / JLPT colours | toolbar | **F** / **J** |
| Text size | A− / A+ | Ctrl− / Ctrl= |
| Fix OCR mistakes | edit the text box, **Ctrl+Enter** | |

**Known words** are stored by dictionary form, so marking 食べる also hides furigana on 食べなかった and 食べられる. **Known kanji** hide furigana wherever *every* kanji in a reading is known (know 日 and 曜 → 日曜日 shows clean).

Import an existing list (e.g. exported from Anki, one word per line or CSV/TSV, first column used) via **Known words → Import list…**, or:

```bash
kanjilens known import my_anki_words.txt
kanjilens known add 食べる 日 本
```

### Command line

```bash
kanjilens read "今日はいい天気ですね"     # furigana + levels + definitions in the terminal
kanjilens ocr screenshot.png              # OCR an image file
kanjilens capture                         # trigger capture in the running app
```

## How it works

```
screenshot ─► region ─► ocr_prep (invert dark boxes, strip frame lines, split lines/columns)
          ─► manga-ocr ─► fugashi + UniDic (tokens, readings, lemmas)
          ─► word grouping (食べ+られ+なかっ+た → 食べられなかった, grammar notes)
          ─► furigana alignment (only over kanji: 食[た]べる)  ─► known-word/kanji filter
          ─► JMdict lookup + JLPT level (SQLite) ─► Qt reader
```

Data lives in `%APPDATA%\kanjilens` (Windows) or `~/.local/share/kanjilens` (Linux): `dictionary.sqlite`, `user.sqlite` (your known words) and `settings.json`. Set `KANJILENS_HOME` to relocate it.

Settings not in the UI (`settings.json`): `hotkey` (pynput syntax, default `<ctrl>+<alt>+j`) and `screenshot_dirs` (extra folders to watch; Steam's folders are auto-detected).

## Limitations

- **JLPT levels are approximate.** There have been no official vocabulary lists since 2010, so these are the community lists (Jonathan Waller / tanos.co.uk).
- Offline translation is machine translation of modest quality. Use the word-by-word breakdown to really understand a sentence.
- Global hotkeys don't work on Wayland (by design). Use the `kanjilens capture` command with a system shortcut.
- In Steam Deck Game Mode, third-party windows can't capture or overlay the game, so use the screenshot workflow.

## Development

```bash
pip install -e ".[dev]"
pytest --cov=kanjilens
```

## Credits & licenses

KanjiLens code: MIT (see `LICENSE`). Downloaded at setup time, not redistributed:

- **JMdict**: © Electronic Dictionary Research and Development Group, [CC BY-SA 4.0](https://www.edrdg.org/edrdg/licence.html)
- **JLPT lists**: [open-anki-jlpt-decks](https://github.com/jamsinclair/open-anki-jlpt-decks) (MIT), based on Jonathan Waller's lists at [tanos.co.uk](http://www.tanos.co.uk/jlpt/) (CC BY)
- **manga-ocr**: Maciej Budyś (Apache-2.0); **UniDic-lite** (BSD); **fugashi** (MIT); **Argos Translate** (MIT); **PySide6/Qt** (LGPLv3)
