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

**Without Python:** download `KanjiLens-<version>-windows.zip` from the [latest release](https://github.com/mizuiroame/kanji-lens/releases/latest), unzip it and open `KanjiLens.exe` (keep the `_internal` folder next to it). The first start downloads about 600 MB. It reads text on any graphics card (DirectML), or on the CPU. The file isn't signed yet, so Windows may show a warning; see **Code signing** below.

**From the code, or CAT-Translate on an NVIDIA card** (requires Python 3.10+):

```powershell
git clone https://github.com/mizuiroame/kanji-lens; cd kanji-lens
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

This sets up a private Python environment in `%LOCALAPPDATA%\KanjiLens` with ONNX Runtime for any graphics card (DirectML; `-Cpu` leaves it on the CPU), and with an NVIDIA card the cuBLAS libraries CAT-Translate needs on it (~600 MB). It downloads the dictionary, the JLPT lists, the text reader (~450 MB) and the translation model, then adds **KanjiLens** to the Start menu. After that, everything runs offline. No PyTorch is needed.

<details>
<summary>From source / Linux (experimental)</summary>

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[ocr,translate,dev]"
kanjilens setup --translation
kanjilens
```

On Linux, `scripts/install-linux.sh` does the same into `~/.local`. Window tracking needs X11 and `xdotool`.

</details>


## Code signing

KanjiLens has applied to the [SignPath Foundation](https://signpath.org) for code signing. Once accepted: free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org). Only `KanjiLens.exe` built by GitHub Actions from a release of this repository is signed. See the [code signing policy and privacy statement](docs/SIGNING.md#code-signing-policy).

## Hover mode

1. Press **Hover**, or **Ctrl+Alt+H** from anywhere, and pick the game's window. You can also select a screen area instead.
2. Play normally. About twice a second KanjiLens finds the text lines in the window and reads the ones that are new or changed.
3. **Point at a Japanese word.** It's underlined in place and a card shows:
   - the word with its **reading**, **JLPT level** and short **meanings**,
   - the **grammar** of the inflected form,
   - the **whole sentence with furigana**, even across line breaks, with the word highlighted,
   - a machine **translation** of the sentence, with the English word the hovered word became underlined when it can be told (名前 → *name*).

   The card stays put beside the word while the mouse is on it, and keeps clear of the game panel.
4. **Ctrl+Alt+K** marks the word under the mouse as known, so its furigana disappears; press it again to unmark it. **Ctrl+Alt+U** always brings the furigana back. The card confirms each one, and the **Known words** tab of the main window lists them.

**Ctrl+Alt+S** adds the word under the mouse to **Study**, with its sentence, translation and a picture of the game (in the reader: right-click, or S). The Study tab asks for each word just before you would forget it, scheduled with [FSRS](https://github.com/open-spaced-repetition/py-fsrs): Japanese first, then the reading and the meaning; click the picture to enlarge it. It can include the words you already know.

**Ctrl+Alt+R** reports a word or line read or translated wrong (also **Report** on each card of the game panel). A window shows exactly what goes in the report: the line as read, the translation, the word, where the lines were found, the graphics card and the version, with a picture of the game. Say what it should be, then **Open on GitHub**: your browser opens the issue already written, and the picture is on the clipboard, so **Ctrl+V** in the issue attaches it. KanjiLens sends nothing itself; a copy stays in `%APPDATA%\kanjilens\reports`. Old low-resolution games are the hardest to read, and these reports are what helps most.

**Practice** goes through words again whenever you want, as Anki's Custom Study: the words you forgot lately, the reviews of the coming week, or all your words mixed. Practice answers never change when a word comes back, so the schedule stays right.

With the answer, **▶ Voice** (V) plays **the game saying that line**: while hover is on, the last seconds of sound stay in memory, and only the line of a word you add is kept with it (a few KB; it can be turned off in Settings). **Say** (S) has Windows read the word aloud; it needs Windows' free Japanese voice, and the first time it is missing KanjiLens opens Speech settings so you can add it.

**Progress** (a tab of the main window and of the game panel) shows what you did today (lines read, how many of their words you knew, words looked up, words added, reviews), the lines you read each of the last two weeks, how much of each JLPT level you know, and the words you keep looking up (three times or more in a month), each ready to add to Study with the sentence you last saw it in. A word counts as looked up once its hover card has stayed on it a moment, or when you open it in the panel or the Word tab. A line counts once it is typed out; buttons and labels are not lines. All of it stays on your computer, and history older than about a year is dropped.

**Anki**: the **Anki** button of Study sends every word to Anki through the [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on while Anki is open, or saves them as a deck file (`.apkg`) to import. Each note has the word, its reading and meanings, the sentence with the word in bold, its translation, the picture and the voice of the game, in the deck *KanjiLens*. With Anki open, each word you add goes there too (Settings → Study); sending again updates a word instead of making it twice.

**Names** of people are shown as names, not as the word they sound like (あゆみ is Ayumi, not "walking"), and CAT-Translate gets them the way they are read. When the tokenizer misses one or the story reads it its own way (空木 = Utsugi), right-click it in the reader and choose **It's a name…**; the reading can be typed in kana or in our alphabet, and from then on it is used everywhere.

While hover mode is on, the main window becomes a companion for a second monitor: the top panel keeps **everything read from the game** (click a line you missed), and the reader and the Word tab follow the mouse. It only minimises itself when it covers the game. **Furigana** and **JLPT colors** also change the hover card.

How it copes with real games:

- **Busy backgrounds and the game's own furigana.** A text detector (PP-OCRv3) finds the line boxes and keeps the small furigana lines above them apart. Each furigana is read twice, as it is and twice as large, and only kept if both agree and it sits over one run of kanji; a reading that differs from the dictionary's only by its dakuten (おとす for おとず) is taken for a misread. The card says when a reading is the game's. Long lines are cut at the gaps between characters before OCR, which manga-ocr needs to stay accurate: on a real game frame, accuracy went from 3/8 lines correct to 7/8.
- **A lone character wrapped onto its own line**, like the last う of 〜とい／う, is recovered so sentences stay whole.
- **No random resets.** Lines are cached by position and content, so background animation doesn't trigger new reads.
- **Covered windows.** The window's own content is captured, so it works even with other windows on top. Cards only appear when the mouse is really over the game.
- **Emulators.** Only the part of the window the game is drawn in is read (in Eden, yuzu and the like, not the menu bar or the status bar with the game's title). Menus and Latin-only text are ignored.

## Game panel

<img src="docs/panel.png" alt="The game panel: cards with a line of the game in large type with furigana, its translation, grammar notes and buttons to study its words" width="40%" align="right">

Press **Game panel** (**Ctrl+G**) and pick the game's window. A column of cards sticks to the side of the game and follows it; the main window gets out of the way.

- **A card for each line** the game shows: the Japanese with furigana and JLPT colours, its translation, up to three grammar notes, and **+ word** buttons for its hardest words you don't know yet (they go to Study with the sentence and a picture of the game). Text typed letter by letter stays one card.
- **Translate** (**Ctrl+Alt+T** from anywhere, even with the game in front) makes cards for everything on screen now, also lines that have been there a while. Untick **Follow the game** to get cards only this way.
- **It follows the mouse.** Point at a word in the game and the panel shows the card of that line, with the word and its English meaning marked.
- Click a word for its meaning (a click elsewhere closes it), right-click it for its menu. **Edit** corrects a misread line, **Reader** opens it in the main window, **✕** removes it.
- **Layout**: *Beside the game* (on the next screen when there is no room; with only one screen, a game window that fills it is made smaller to make room, as with *Arrange the screen*; a borderless fullscreen game gets the panel over its edge), or *Arrange the screen*: the game as big as it fits, keeping its shape, with the panel at its side; the game goes back where it was when the panel closes. A game in exclusive fullscreen can't have anything over it: set it to borderless or windowed.
- The cards are **kept between sessions**: the panel opens with the last ones, so you can go on where you left. **Clear** removes them all (the words in Study stay).
- Clicking the cards leaves the keyboard to the game. The panel has its own **Study** tab.

<br clear="right">

## Settings and first start

**Other apps** can get the lines read in the game, as with Textractor or owocr: turn on **Send the lines read to other apps** in Settings, and connect a texthooker page (or Yomitan's search page through one) to `ws://localhost:6677`. Each line is sent once it is typed out, as plain text. Only this computer can connect, but that includes any web page open in your browser, so leave it off when you don't use it.

**Settings** (**Ctrl+,**) changes the hotkeys (they work at once, no restart), the graphics card, preloading the text reader, the screenshot folders, how the game panel sits beside the game, and Study (new words a day, known words, retention, sending new words to Anki, keeping the game's voice, and which Windows voice says the words, with **Listen** to hear it first). The first start shows a short tour of Hover, the panel and the hotkeys; it is always under **Help** (**F1**).

Once a day KanjiLens asks GitHub whether there is a new version and shows a **New** button if so; nothing else is sent, and it can be turned off in Settings. In the exe, **New** offers to install it: the release's zip is downloaded from GitHub, checked against the SHA-256 GitHub publishes for it, and put in place of the installed folder once KanjiLens closes; then it opens again. If anything fails, the old version stays. Words, settings and models are kept (they live in `%APPDATA%\kanjilens`).

The status bar, and the bottom of the game panel, say where text is read and translated: on which graphics card (by name) or on the CPU; the tooltip tells finding text, reading it and translating apart. On a laptop with two graphics cards, KanjiLens picks the one with its own video memory (the RTX or Radeon, not the one built into the processor).

## Other ways to read

- **Live panel** (**Ctrl+Alt+L**). Draw a box around a fixed dialogue box once, and a floating panel re-renders every new line with furigana and JLPT colours.
- **Capture** (**Ctrl+Alt+J**). Freeze the screen, drag a box, and read that text in the full reader.
- **The reader window** shows the text with furigana and has a dictionary panel and a word-by-word sentence breakdown. Click a word to look it up, press **K** to mark it known, and edit OCR mistakes then press **Ctrl+Enter**.

**Known words** are stored by dictionary form, so marking 食べる also hides furigana on 食べなかった and 食べられる. **Known kanji** hide furigana wherever *every* kanji in a reading is known. Import an Anki export or any word list (one per line, or CSV/TSV, first column) with **Import list…** in the **Known words** tab or:

```bash
kanjilens known import my_anki_words.txt
kanjilens known add 食べる 日 本
```

### Command line

```bash
kanjilens read "今日はいい天気ですね"     # furigana + levels + definitions in the terminal
kanjilens ocr screenshot.png              # OCR an image file
kanjilens hover | panel | live | capture  # control the running app (e.g. from a shortcut)
```

## How it works

```
game window ─► PP-OCRv3 text detector ─► drop furigana, merge fragments, recover lone characters
            ─► per-line cache (position + content) ─► manga-ocr on ONNX Runtime, new lines only (chunked at glyph gaps)
            ─► paragraphs & sentences across line breaks ─► fugashi + UniDic (tokens, readings, lemmas)
            ─► word under the cursor ─► JMdict + JLPT (SQLite) ─► hover card + in-place underline
```

Your data lives in `%APPDATA%\kanjilens`, or `~/.local/share/kanjilens` on Linux:
- `dictionary.sqlite`
- `user.sqlite` (your known words, study cards and names)
- `settings.json`
- `kanjilens.log`

The text reader is [manga-ocr](https://github.com/kha-white/manga-ocr) on ONNX Runtime, without PyTorch, and gives the same text: its image encoder runs on any graphics card through DirectML, its small text decoder on the CPU. On 105 real game lines it took 3.7 s with an RTX 4070 and 8 s on the CPU alone (PyTorch: 10 s on the CPU). The text detector (which finds where the lines are) runs on the graphics card too: about 50 ms a frame instead of 120 ms on the CPU, with the same result. If the graphics card fails, KanjiLens continues on the CPU. Untick the graphics card in **Settings** to always use the CPU. `scripts/export_reader.py` makes the decoder files from the original model. Versions before 0.5 kept manga-ocr in `%USERPROFILE%\.cache\huggingface\hub\models--kha-white--manga-ocr-base` (about 450 MB): it isn't used any more and can be deleted.

The text reader loads in the background when KanjiLens opens, so Hover starts right away; it doesn't need internet once it is downloaded. Untick preloading in **Settings** to load it only when it is first needed (it then takes a few seconds). CAT-Translate loads when Hover starts.

**CAT-Translate** takes 4.4 GB of video memory (3.3B) or 1.8 GB (1.4B). If the game leaves too little, or without an NVIDIA card, it runs on the CPU, in about a second a sentence. The portable build always runs it on the CPU; the install script adds what it needs for NVIDIA cards. Translations are kept between sessions (in `user.sqlite`, up to 20,000), so a line seen before is shown at once; a different translator, or a name read another way, translates it again. To go back to Argos, delete `models` from the data folder. `kanjilens setup --cat` downloads it too.

Hotkeys are changed in **Settings**; `settings.json` still holds them (`hover_hotkey`, `known_hotkey`, `unknown_hotkey`, `study_hotkey`, `translate_hotkey`, `hotkey`, `live_hotkey`).

## Limitations

- **Translation is machine translation of modest quality.** Small offline models struggle with literary Japanese. Use the word meanings and the sentence breakdown to really understand a line.
- **Readings come from the dictionary**, so a name with a special reading in a story shows the common reading until you mark it.
- **Grammar notes cover the common patterns**, not every one; where the dictionary can't tell two meanings apart, the note says so instead of guessing.
- **JLPT levels are approximate.** There have been no official vocabulary lists since 2010, so these come from the community lists (Jonathan Waller / tanos.co.uk).
- **The first read of a screen takes a few seconds** while the OCR model loads. A small notice over the game says so.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Credits & licenses

KanjiLens code: MIT (see `LICENSE`). Downloaded at setup time, not redistributed:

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

The screenshot above is an original scene made for this README.
