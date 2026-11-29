# KanjiLens

Read Japanese in games on **PC (Windows/Linux)** and **Steam Deck**. Point KanjiLens at the game's dialogue box once and it reads every new line by itself, showing it with furigana in a floating overlay. It also:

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

### Hover mode: point at text in the game (recommended)

1. Press **Hover** (or **Ctrl+Alt+H** from anywhere) and pick the game's window from the list (or "Select a screen area instead").
2. Play normally. About twice a second KanjiLens finds every text line in the window and reads new or changed lines.
3. **Point the mouse at any Japanese word.** It's underlined in place and a card shows:
   - the word with its reading, JLPT level and short meanings,
   - grammar of the inflected form (〜ている, 〜られる…),
   - the **whole sentence with furigana** (the word highlighted), even across line breaks,
   - an offline machine **translation** of the sentence.
4. **Ctrl+Alt+K** marks the word under the mouse as known (or unknown again).

The card and underline never take clicks or focus, so the game keeps every input. How it copes with real games:

- **Busy backgrounds and the game's own furigana**: a text detector (PP-OCRv3 DB) finds the line boxes and small furigana lines above them are discarded. Long lines are cut into chunks at the gaps between characters before OCR, which manga-ocr needs to stay accurate (measured: 3/8 lines correct uncut, 7/8 cut, on a real game frame).
- **No random resets**: lines are cached by position and content. Background animation doesn't trigger new reads, and the card only changes when the text does.
- **Covered windows (Windows)**: the window's own content is captured (PrintWindow), so it works even with other windows overlapping. Cards only appear when the mouse is really over the game.
- Menus and Latin-only text (emulator menu bars, HUD numbers) are ignored.

### Live panel

An alternative for games with a fixed dialogue box: a floating panel that re-renders the box's text with furigana.

1. Press **Live panel** (or **Ctrl+Alt+L** from inside the game).
2. The first time, the screen freezes: drag a box around the game's **dialogue box** (just inside its frame).
3. A translucent panel appears above the box. Every time the text changes and finishes typing out, it's OCR'd and shown with furigana and JLPT colours. Nothing to press.

How it decides when to read: the watched area is checked ~3 times a second. KanjiLens waits until the text has **stopped changing** (so typewriter effects don't cause half-read lines), ignores small blinking "next" arrows, skips empty or faded boxes, and never re-reads the same line.

The panel never steals keyboard focus from the game. Click a word to get a dictionary card, right-click to mark it known. Drag the panel by its header, resize it from the corner, and use ⌖ to pick a new area, Ⅱ to pause, and ⧉ to open the full reader with the sentence breakdown.

| Platform | Live mode |
|---|---|
| **Windows** | ✅ The overlay is excluded from screen capture, so you can even place it over the text. |
| **Linux X11 / Steam Deck Desktop Mode** | ✅ The overlay keeps itself clear of the watched area. Run the game windowed or borderless. |
| **Linux Wayland** | ❌ The compositor blocks continuous capture. Use the screenshot workflow. |
| **Steam Deck Game Mode** | ❌ gamescope doesn't let other apps capture or draw over the game. Use Desktop Mode for live reading, or the screenshot workflow below. |

### One-off captures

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
| Hover mode on/off | **Hover** button | **Ctrl+H** (window) / **Ctrl+Alt+H** (global) |
| Mark word under mouse known | — | **Ctrl+Alt+K** (global, hover mode) |
| Live panel on/off | **Live panel** button | **Ctrl+L** (window) / **Ctrl+Alt+L** (global) |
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
kanjilens hover                           # toggle hover mode (bind to a Steam Input / KDE shortcut)
kanjilens live                            # toggle the live panel
```

## How it works

```
live region ─► change detector (settled? new? has text?) ─┐
screenshot ─► region ──────────────────────────────────────┴► ocr_prep (invert dark boxes, strip frames,
                                                               split lines/columns, upscale small text)
          ─► manga-ocr ─► fugashi + UniDic (tokens, readings, lemmas)
          ─► word grouping (食べ+られ+なかっ+た → 食べられなかった, grammar notes)
          ─► furigana alignment (only over kanji: 食[た]べる)  ─► known-word/kanji filter
          ─► JMdict lookup + JLPT level (SQLite) ─► Qt reader
```

Data lives in `%APPDATA%\kanjilens` (Windows) or `~/.local/share/kanjilens` (Linux): `dictionary.sqlite`, `user.sqlite` (your known words) and `settings.json`. Set `KANJILENS_HOME` to relocate it.

Settings not in the UI (`settings.json`): `hotkey` / `live_hotkey` (pynput syntax, defaults `<ctrl>+<alt>+j` / `<ctrl>+<alt>+l`), `live_interval_ms` (default 350), `overlay_font_size`, and `screenshot_dirs` (extra folders to watch; Steam's folders are auto-detected).

## Limitations

- **JLPT levels are approximate.** There have been no official vocabulary lists since 2010, so these are the community lists (Jonathan Waller / tanos.co.uk).
- Offline translation is machine translation of modest quality. Use the word-by-word breakdown to really understand a sentence.
- Global hotkeys don't work on Wayland (by design). Use the `kanjilens capture` command with a system shortcut.
- In Steam Deck Game Mode, third-party windows can't capture or overlay the game. Live mode works in Desktop Mode; in Game Mode use the screenshot workflow.
- Hover mode: a line made of a single character can be missed by the detector. Readings come from the dictionary, so names with special readings (e.g. 海上 read うなかみ in a story) show the common reading (かいじょう). Window tracking on Linux needs X11 + `xdotool`.
- Live panel needs the text box to stay in the same place. Games that move dialogue around (speech bubbles) work better with one-off captures.

## Development

```bash
pip install -e ".[dev]"
pytest --cov=kanjilens
```

## Credits & licenses

KanjiLens code: MIT (see `LICENSE`). Downloaded at setup time, not redistributed:

- **JMdict**: © Electronic Dictionary Research and Development Group, [CC BY-SA 4.0](https://www.edrdg.org/edrdg/licence.html)
- **JLPT lists**: [open-anki-jlpt-decks](https://github.com/jamsinclair/open-anki-jlpt-decks) (MIT), based on Jonathan Waller's lists at [tanos.co.uk](http://www.tanos.co.uk/jlpt/) (CC BY)
- **manga-ocr**: Maciej Budyś (Apache-2.0); **RapidOCR / PP-OCRv3 text detector** (Apache-2.0); **UniDic-lite** (BSD); **fugashi** (MIT); **Argos Translate** (MIT); **PySide6/Qt** (LGPLv3)
