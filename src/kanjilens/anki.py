"""The words of Study as Anki notes: a deck file to import (.apkg), or straight into a running Anki
through the AnkiConnect add-on (it listens only on this computer, 127.0.0.1:8765).

A note is keyed by the word's dictionary form, so sending or exporting a word again doesn't make a copy.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import tempfile
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from html import escape as _escape
from pathlib import Path

DECK_NAME = "KanjiLens"
MODEL_NAME = "KanjiLens word"
DECK_ID = 1_733_090_011  # fixed: the same deck and note type at every export
MODEL_ID = 1_733_090_012
FIELDS = ("Word", "Reading", "Meaning", "Sentence", "Translation", "Picture", "Audio")
MEANINGS = 3
ANKICONNECT_URL = "http://127.0.0.1:8765"
ANKICONNECT_VERSION = 6
ANKICONNECT_ADDON = "https://ankiweb.net/shared/info/2055492159"
TIMEOUT_S = 5
MAX_ANSWER_BYTES = 1_000_000
DUPLICATE = "duplicate"

FRONT = '<div class="word">{{Word}}</div>\n<div class="sentence">{{Sentence}}</div>'
BACK = ('{{FrontSide}}\n<hr id="answer">\n<div class="reading">{{Reading}}</div>\n'
        '<div class="meaning">{{Meaning}}</div>\n<div class="translation">{{Translation}}</div>\n'
        '<div class="picture">{{Picture}}</div>\n{{Audio}}')
CSS = """.card { font-family: "Yu Gothic UI", "Meiryo", sans-serif; text-align: center; color: #222; background: #fff; }
.word { font-size: 44px; margin: 12px 0; }
.sentence { font-size: 24px; }
.sentence b { color: #c0392b; }
.reading { font-size: 28px; color: #555; }
.meaning { font-size: 20px; margin: 8px 0; }
.translation { font-size: 16px; color: #666; font-style: italic; }
.picture img { max-width: 100%; margin-top: 12px; border-radius: 6px; }
.nightMode .card, .card.nightMode { color: #eee; background: #222; }
"""


def escape(text: str) -> str:
    """Text from the game or the translator, shown as text in Anki: quotes as they are, its lines kept, and
    no [sound:…] of its own."""
    return _escape(text, quote=False).replace("[", "&#91;").replace("\n", "<br>")


def _search_text(text: str) -> str:
    """A value inside an Anki search, as it is written."""
    for special in ("\\", '"', "*", "_", ":"):
        text = text.replace(special, "\\" + special)
    return text


def _direct_open(request, timeout):
    """Straight to this computer: never through a proxy set for the Internet."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout)


class AnkiError(RuntimeError):
    """AnkiConnect answered, with an error."""


@dataclass(frozen=True)
class Media:
    name: str
    data: bytes


@dataclass(frozen=True)
class AnkiNote:
    lemma: str
    fields: tuple[str, ...]  # in the order of FIELDS, as HTML
    media: tuple[Media, ...] = ()

    @property
    def guid(self) -> str:
        """The same for the same word: Anki updates the note instead of adding another."""
        return "kanjilens-" + hashlib.sha1(self.lemma.encode("utf-8")).hexdigest()[:20]


def _media(data: bytes | None, suffix: str) -> Media | None:
    if not data:
        return None
    return Media(f"kanjilens-{hashlib.sha1(data).hexdigest()[:20]}{suffix}", data)


def _sentence_html(sentence: str, word: tuple[int, int]) -> str:
    start, end = word
    if not 0 <= start < end <= len(sentence):
        return escape(sentence)
    return escape(sentence[:start]) + "<b>" + escape(sentence[start:end]) + "</b>" + escape(sentence[end:])


def make_note(lemma: str, reading: str, meanings: Sequence[str], sentence: str, word: tuple[int, int],
              translation: str, picture: bytes | None = None, audio: bytes | None = None) -> AnkiNote:
    """``word``: where the word is in the sentence, [start, end). ``picture`` JPEG, ``audio`` Ogg."""
    image, sound = _media(picture, ".jpg"), _media(audio, ".ogg")
    fields = (
        escape(lemma),
        escape(reading),
        escape("; ".join(meanings[:MEANINGS])),
        _sentence_html(sentence, word),
        escape(translation),
        f'<img src="{image.name}">' if image else "",
        f"[sound:{sound.name}]" if sound else "",
    )
    return AnkiNote(lemma, fields, tuple(m for m in (image, sound) if m is not None))


# --- a deck file ---------------------------------------------------------------------------------
def write_apkg(notes: Iterable[AnkiNote], path: Path | str) -> int:
    """A deck file Anki imports (File → Import); importing it again updates the notes. Gives how many."""
    import genanki

    model = genanki.Model(MODEL_ID, MODEL_NAME, fields=[{"name": name} for name in FIELDS],
                          templates=[{"name": "Word", "qfmt": FRONT, "afmt": BACK}], css=CSS)
    deck = genanki.Deck(DECK_ID, DECK_NAME)
    count = 0
    with tempfile.TemporaryDirectory(prefix="kanjilens-anki-") as folder:
        files: dict[str, str] = {}
        for note in notes:
            deck.add_note(genanki.Note(model=model, fields=list(note.fields), guid=note.guid, tags=["kanjilens"]))
            count += 1
            for media in note.media:
                if media.name not in files:
                    file = Path(folder) / media.name
                    file.write_bytes(media.data)
                    files[media.name] = str(file)
        package = genanki.Package(deck)
        package.media_files = list(files.values())
        package.write_to_file(str(path))
    return count


# --- AnkiConnect ---------------------------------------------------------------------------------
Opener = Callable[..., object]


class AnkiConnect:
    def __init__(self, url: str = ANKICONNECT_URL, opener: Opener = _direct_open) -> None:
        self._url, self._open = url, opener
        self._prepared = False

    def _call(self, action: str, **params: object) -> object:
        body = json.dumps({"action": action, "version": ANKICONNECT_VERSION, "params": params}).encode("utf-8")
        request = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json"})
        with self._open(request, timeout=TIMEOUT_S) as response:
            answer = json.loads(response.read(MAX_ANSWER_BYTES))
        if not isinstance(answer, dict) or set(answer) != {"result", "error"}:
            raise AnkiError("not an AnkiConnect answer")
        if answer["error"]:
            raise AnkiError(str(answer["error"]))
        return answer["result"]

    def available(self) -> bool:
        """Anki is open with AnkiConnect."""
        try:
            version = self._call("version")
        except (OSError, ValueError, AnkiError, http.client.HTTPException):
            return False
        return isinstance(version, int) and version >= ANKICONNECT_VERSION

    def _prepare(self) -> None:
        if self._prepared:
            return
        self._call("createDeck", deck=DECK_NAME)  # nothing happens if it is there
        if MODEL_NAME not in (self._call("modelNames") or []):
            self._call("createModel", modelName=MODEL_NAME, inOrderFields=list(FIELDS), css=CSS,
                       cardTemplates=[{"Name": "Word", "Front": FRONT, "Back": BACK}])
        self._prepared = True

    def add(self, note: AnkiNote) -> bool:
        """True when added; False when the word was in the deck already (its note is brought up to date).
        Raises OSError when Anki is closed."""
        try:
            return self._add(note)
        except AnkiError:
            self._prepared = False  # the deck or the note type may have been deleted in Anki meanwhile
            raise

    def _add(self, note: AnkiNote) -> bool:
        self._prepare()
        for media in note.media:
            self._call("storeMediaFile", filename=media.name, data=base64.b64encode(media.data).decode("ascii"))
        try:
            self._call("addNote", note={
                "deckName": DECK_NAME, "modelName": MODEL_NAME, "fields": dict(zip(FIELDS, note.fields)),
                "tags": ["kanjilens"], "options": {"allowDuplicate": False, "duplicateScope": "deck"},
            })
        except AnkiError as error:
            if DUPLICATE not in str(error).lower():
                raise
            self._update(note)
            return False
        return True

    def _update(self, note: AnkiNote) -> None:
        query = f'deck:"{DECK_NAME}" note:"{MODEL_NAME}" "Word:{_search_text(note.lemma)}"'
        for note_id in self._call("findNotes", query=query) or []:
            self._call("updateNoteFields", note={"id": note_id, "fields": dict(zip(FIELDS, note.fields))})
