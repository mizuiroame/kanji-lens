[← README](../README.md)

# How it works

```
game window ─► PP-OCRv3 text detector ─► drop furigana, merge fragments, recover lone characters
            ─► per-line cache (position + content) ─► manga-ocr on ONNX Runtime, new lines only (chunked at glyph gaps; doubtful ones read again, cut other ways)
            ─► paragraphs & sentences across line breaks ─► fugashi + UniDic (tokens, readings, lemmas)
            ─► word under the cursor ─► JMdict + JLPT (SQLite) ─► hover card + in-place underline
```

The detector can leave out a character that stands alone before a space (今 in 「今 スミス…」). When there is ink the size of a character just left of a line, the line is read again with it. Only the characters in front are taken from that reading, and only if the rest is the same line and they are Japanese, so a frame or a cursor isn't taken for text. Lines of fewer than four characters are left alone. An icon that looks like a character can still get through.

## Your data

Your data lives in `%APPDATA%\kanjilens`, or `~/.local/share/kanjilens` on Linux:
- `dictionary.sqlite`
- `user.sqlite` (your known words, study cards and names)
- `settings.json`
- `kanjilens.log`

## Text reader and detector

The text reader is [manga-ocr](https://github.com/kha-white/manga-ocr) on ONNX Runtime, without PyTorch, and gives the same text: its image encoder runs on any graphics card through DirectML, its small text decoder on the CPU. On 105 real game lines it took 3.7 s with an RTX 4070 and 8 s on the CPU alone (PyTorch: 10 s on the CPU). The text detector (which finds where the lines are) runs on the graphics card too: about 50 ms a frame instead of 120 ms on the CPU, with the same result. If the graphics card fails, KanjiLens continues on the CPU. Untick the graphics card in **Settings** to always use the CPU. Since then, in the game window, a line of Japanese the reader isn't sure of is read up to three more times, cut differently and with more white around, and the surest reading is kept: fewer wrong characters, but such a line takes up to four times as long (those figures are from before). A reading it is far from sure of, as when a sprite is taken for text, is dropped. `scripts/export_reader.py` makes the decoder files from the original model. Versions before 0.5 kept manga-ocr in `%USERPROFILE%\.cache\huggingface\hub\models--kha-white--manga-ocr-base` (about 450 MB): it isn't used any more and can be deleted.

The text reader loads in the background when KanjiLens opens, so Hover starts right away; it doesn't need internet once it is downloaded. Untick preloading in **Settings** to load it only when it is first needed (it then takes a few seconds). CAT-Translate loads when Hover starts.

## CAT-Translate

**CAT-Translate** takes 4.4 GB of video memory (3.3B) or 1.8 GB (1.4B). If the game leaves too little, or without an NVIDIA card, it runs on the CPU, in about a second a sentence. The portable build always runs it on the CPU; the install script adds what it needs for NVIDIA cards. Translations are kept between sessions (in `user.sqlite`, up to 20,000), so a line seen before is shown at once; a different translator, or a name read another way, translates it again. To go back to Argos, delete `models` from the data folder. `kanjilens setup --cat` downloads it too.
