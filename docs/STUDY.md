[← README](../README.md)

# Study and known words

## Known words

**Known words** are stored by dictionary form, so marking 食べる also hides furigana on 食べなかった and 食べられる. **Known kanji** hide furigana wherever *every* kanji in a reading is known. Import an Anki export or any word list (one per line, or CSV/TSV, first column) with **Import list…** in the **Known words** tab or:

```bash
kanjilens known import my_anki_words.txt
kanjilens known add 食べる 日 本
```

## Study

**Ctrl+Alt+S** adds the word under the mouse to **Study**, with its sentence, translation and a picture of the game (in the reader: right-click, or S). The Study tab asks for each word just before you would forget it, scheduled with [FSRS](https://github.com/open-spaced-repetition/py-fsrs): Japanese first, then the reading and the meaning; click the picture to enlarge it. It can include the words you already know.

## Practice

**Practice** goes through words again whenever you want, as Anki's Custom Study: the words you forgot lately, the reviews of the coming week, or all your words mixed. Practice answers never change when a word comes back, so the schedule stays right.

## Voice

With the answer, **▶ Voice** (V) plays **the game saying that line**: while hover is on, the last seconds of sound stay in memory, and only the line of a word you add is kept with it (a few KB; it can be turned off in Settings). **Say** (S) has Windows read the word aloud; it needs Windows' free Japanese voice, and the first time it is missing KanjiLens opens Speech settings so you can add it.

## Progress

**Progress** (a tab of the main window and of the game panel) shows what you did today (lines read, how many of their words you knew, words looked up, words added, reviews), the lines you read each of the last two weeks, how much of each JLPT level you know, and the words you keep looking up (three times or more in a month), each ready to add to Study with the sentence you last saw it in. A word counts as looked up once its hover card has stayed on it a moment, or when you open it in the panel or the Word tab. A line counts once it is typed out; buttons and labels are not lines. All of it stays on your computer, and history older than about a year is dropped.

## Anki

**Anki**: the **Anki** button of Study sends every word to Anki through the [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on while Anki is open, or saves them as a deck file (`.apkg`) to import. Each note has the word, its reading and meanings, the sentence with the word in bold, its translation, the picture and the voice of the game, in the deck *KanjiLens*. With Anki open, each word you add goes there too (Settings → Study); sending again updates a word instead of making it twice.
