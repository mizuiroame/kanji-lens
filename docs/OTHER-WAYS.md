[← README](../README.md)

# Other ways to read

## Panels and the reader

- **Live panel** (**Ctrl+Alt+L**). Draw a box around a fixed dialogue box once, and a floating panel re-renders every new line with furigana and JLPT colours.
- **Capture** (**Ctrl+Alt+J**). Freeze the screen, drag a box, and read that text in the full reader.
- **The reader window** shows the text with furigana and has a dictionary panel and a word-by-word sentence breakdown. Click a word to look it up, press **K** to mark it known, and edit OCR mistakes then press **Ctrl+Enter**.

## Command line

```bash
kanjilens read "今日はいい天気ですね"     # furigana + levels + definitions in the terminal
kanjilens ocr screenshot.png              # OCR an image file
kanjilens hover | panel | live | capture  # control the running app (e.g. from a shortcut)
```
