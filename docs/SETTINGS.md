[← README](../README.md)

# Settings and first start

**Settings** (**Ctrl+,**) changes the hotkeys (they work at once, no restart), the graphics card, preloading the text reader, the screenshot folders, how the game panel sits beside the game, and Study (new words a day, known words, retention, sending new words to Anki, keeping the game's voice, and which Windows voice says the words, with **Listen** to hear it first). The first start shows a short tour of Hover, the panel and the hotkeys; it is always under **Help** (**F1**).

## Hotkeys

Hotkeys are changed in **Settings**; `settings.json` still holds them (`hover_hotkey`, `known_hotkey`, `unknown_hotkey`, `study_hotkey`, `translate_hotkey`, `hotkey`, `live_hotkey`).

## Graphics card

The status bar, and the bottom of the game panel, say where text is read and translated: on which graphics card (by name) or on the CPU; the tooltip tells finding text, reading it and translating apart. On a laptop with two graphics cards, KanjiLens picks the one with its own video memory (the RTX or Radeon, not the one built into the processor).

## Updates

Once a day KanjiLens asks GitHub whether there is a new version and shows a **New** button if so (while that version isn't installed, it asks again at each start, so the button stays); nothing else is sent, and it can be turned off in Settings. In the exe, **New** offers to install it: the release's zip is downloaded from GitHub, checked against the SHA-256 GitHub publishes for it, and put in place of the installed folder once KanjiLens closes; then it opens again. If anything fails, the old version stays. In a folder Windows protects, such as `Program Files`, it can't replace itself: **New** says so, and moving the KanjiLens folder once to a folder of yours (such as `%LOCALAPPDATA%\Programs\KanjiLens`) fixes it. Words, settings and models are kept (they live in `%APPDATA%\kanjilens`).

## Sending lines to other apps

**Other apps** can get the lines read in the game, as with Textractor or owocr: turn on **Send the lines read to other apps** in Settings, and connect a texthooker page (or Yomitan's search page through one) to `ws://localhost:6677`. Each line is sent once it is typed out, as plain text. Only this computer can connect, but that includes any web page open in your browser, so leave it off when you don't use it.
