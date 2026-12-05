[← README](../README.md)

# Hover mode

## Using it

1. Press **Hover**, or **Ctrl+Alt+H** from anywhere, and pick the game's window. You can also select a screen area instead.
2. Play normally. About twice a second KanjiLens finds the text lines in the window and reads the ones that are new or changed.
3. **Point at a Japanese word.** It's underlined in place and a card shows:
   - the word with its **reading**, **JLPT level** and short **meanings**,
   - the **grammar** of the inflected form,
   - the **whole sentence with furigana**, even across line breaks, with the word highlighted,
   - a machine **translation** of the sentence, with the English word the hovered word became underlined when it can be told (名前 → *name*).

   The card stays put beside the word while the mouse is on it, and keeps clear of the game panel.
4. **Ctrl+Alt+K** marks the word under the mouse as known, so its furigana disappears; press it again to unmark it. **Ctrl+Alt+U** always brings the furigana back. The card confirms each one, and the **Known words** tab of the main window lists them.

## Names

**Names** of people are shown as names, not as the word they sound like (あゆみ is Ayumi, not "walking"), and CAT-Translate gets them the way they are read. When the tokenizer misses one or the story reads it its own way (空木 = Utsugi), right-click it in the reader and choose **It's a name…**; the reading can be typed in kana or in our alphabet, and from then on it is used everywhere.

## With a second monitor

While hover mode is on, the main window becomes a companion for a second monitor: the top panel keeps **everything read from the game** (click a line you missed), and the reader and the Word tab follow the mouse. It only minimises itself when it covers the game. **Furigana** and **JLPT colors** also change the hover card.

## Reporting a wrong reading or translation

**Ctrl+Alt+R** reports a word or line read or translated wrong (also **Report** on each card of the game panel). A window shows exactly what goes in the report: the line as read, the translation, the word, where the lines were found, the graphics card and the version, with a picture of the game. Say what it should be, then **Open on GitHub**: your browser opens the issue already written, and the picture is on the clipboard, so **Ctrl+V** in the issue attaches it. KanjiLens sends nothing itself; a copy stays in `%APPDATA%\kanjilens\reports`. Old low-resolution games are the hardest to read, and these reports are what helps most.

## How it copes with real games

- **Busy backgrounds and the game's own furigana.** A text detector (PP-OCRv3) finds the line boxes and keeps the small furigana lines above them apart. Each furigana is read twice, as it is and twice as large, and only kept if both agree and it sits over one run of kanji; a reading that differs from the dictionary's only by its dakuten (おとす for おとず) is taken for a misread. The card says when a reading is the game's. Long lines are cut at the gaps between characters before OCR, which manga-ocr needs to stay accurate: on a real game frame, accuracy went from 3/8 lines correct to 7/8.
- **A lone character wrapped onto its own line**, like the last う of 〜とい／う, is recovered so sentences stay whole.
- **No random resets.** Lines are cached by position and content, so background animation doesn't trigger new reads.
- **Covered windows.** The window's own content is captured, so it works even with other windows on top. Cards only appear when the mouse is really over the game.
- **Emulators.** Only the part of the window the game is drawn in is read (in Eden, yuzu and the like, not the menu bar or the status bar with the game's title). Menus and Latin-only text are ignored.
