"""0.7: the words of Study as Anki notes: a deck file (.apkg), or straight to Anki through AnkiConnect."""

import base64
import json
import sqlite3
import zipfile

import pytest

from kanjilens import anki


def _note(**changes):
    values = dict(lemma="名前", reading="なまえ", meanings=("name", "given name"), sentence="君の名前は？",
                  word=(2, 4), translation="What's your name?", picture=b"\xff\xd8jpeg", audio=b"OggS-voice")
    values.update(changes)
    return anki.make_note(**values)


def test_a_note_has_the_word_its_sentence_and_its_media():
    note = _note()
    fields = dict(zip(anki.FIELDS, note.fields))
    assert fields["Word"] == "名前" and fields["Reading"] == "なまえ"
    assert fields["Meaning"] == "name; given name"
    assert fields["Sentence"] == "君の<b>名前</b>は？"
    assert fields["Translation"] == "What's your name?"
    picture, audio = note.media
    assert fields["Picture"] == f'<img src="{picture.name}">' and picture.data == b"\xff\xd8jpeg"
    assert fields["Audio"] == f"[sound:{audio.name}]" and audio.name.endswith(".ogg")


def test_without_picture_or_audio_those_fields_are_empty():
    fields = dict(zip(anki.FIELDS, _note(picture=None, audio=None).fields))
    assert fields["Picture"] == "" and fields["Audio"] == "" and _note(picture=None, audio=None).media == ()


def test_text_from_the_game_is_escaped():
    fields = dict(zip(anki.FIELDS, _note(sentence="<script>名前", word=(8, 10), translation="a <b> & c").fields))
    assert fields["Sentence"] == "&lt;script&gt;<b>名前</b>"
    assert fields["Translation"] == "a &lt;b&gt; &amp; c"


def test_a_word_outside_its_sentence_is_not_marked():
    fields = dict(zip(anki.FIELDS, _note(word=(40, 42)).fields))
    assert fields["Sentence"] == "君の名前は？"


def test_the_same_word_is_the_same_note_again():
    assert _note().guid == _note(translation="other").guid != _note(lemma="時間").guid


def test_a_deck_file_holds_the_notes_and_their_media(tmp_path):
    path = tmp_path / "kanjilens.apkg"
    anki.write_apkg([_note(), _note(lemma="時間", picture=None, audio=None)], path)
    with zipfile.ZipFile(path) as package:
        media = json.loads(package.read("media"))
        assert sorted(media.values()) == sorted(m.name for m in _note().media)
        package.extract("collection.anki2", tmp_path)
    with sqlite3.connect(tmp_path / "collection.anki2") as db:
        rows = [r[0] for r in db.execute("SELECT flds FROM notes")]
    assert len(rows) == 2 and any(r.startswith("名前\x1fなまえ") for r in rows)


class FakeAnki:
    """AnkiConnect as it answers, recording what it was asked."""

    def __init__(self, models=(), duplicate=False):
        self.models, self.duplicate, self.calls = list(models), duplicate, []

    def __call__(self, request, timeout):
        assert request.full_url == anki.ANKICONNECT_URL
        body = json.loads(request.data)
        assert body["version"] == anki.ANKICONNECT_VERSION
        self.calls.append(body)
        action, params = body["action"], body.get("params", {})
        result, error = {"version": 6, "deckNames": ["Default"], "createDeck": 1, "modelNames": self.models,
                         "createModel": {}, "storeMediaFile": params.get("filename")}.get(action), None
        if action == "addNote":
            result, error = (None, "cannot create note because it is a duplicate") if self.duplicate else (1, None)
        return _Response({"result": result, "error": error})


class _Response:
    def __init__(self, answer):
        self._data = json.dumps(answer).encode()

    def read(self, limit=-1):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_ankiconnect_makes_the_deck_and_note_type_once_then_adds_with_media():
    fake = FakeAnki()
    connect = anki.AnkiConnect(opener=fake)
    assert connect.available()
    assert connect.add(_note()) is True
    actions = [c["action"] for c in fake.calls]
    assert actions[:4] == ["version", "createDeck", "modelNames", "createModel"]
    stored = [c["params"] for c in fake.calls if c["action"] == "storeMediaFile"]
    assert base64.b64decode(stored[0]["data"]) == b"\xff\xd8jpeg"
    added = next(c["params"]["note"] for c in fake.calls if c["action"] == "addNote")
    assert added["deckName"] == anki.DECK_NAME and added["modelName"] == anki.MODEL_NAME
    assert added["fields"]["Word"] == "名前" and added["options"]["allowDuplicate"] is False
    fake.calls.clear()
    connect.add(_note(lemma="時間"))
    assert "createModel" not in [c["action"] for c in fake.calls]  # prepared once


def test_a_word_already_in_anki_is_not_an_error():
    assert anki.AnkiConnect(opener=FakeAnki(models=[anki.MODEL_NAME], duplicate=True)).add(_note()) is False


def test_without_anki_open_it_is_not_available():
    def closed(request, timeout):
        raise OSError("connection refused")

    assert not anki.AnkiConnect(opener=closed).available()


def test_an_error_from_ankiconnect_is_raised():
    def refuses(request, timeout):
        return _Response({"result": None, "error": "collection is not available"})

    with pytest.raises(anki.AnkiError, match="collection"):
        anki.AnkiConnect(opener=refuses).add(_note())


def test_a_word_already_in_anki_is_brought_up_to_date():
    fake = FakeAnki(models=[anki.MODEL_NAME], duplicate=True)
    fake.found = [77]
    original = fake.__call__

    def answer(request, timeout):
        body = json.loads(request.data)
        if body["action"] == "findNotes":
            fake.calls.append(body)
            return _Response({"result": fake.found, "error": None})
        if body["action"] == "updateNoteFields":
            fake.calls.append(body)
            return _Response({"result": None, "error": None})
        return original(request, timeout)

    assert anki.AnkiConnect(opener=answer).add(_note()) is False
    query = next(c["params"]["query"] for c in fake.calls if c["action"] == "findNotes")
    assert 'deck:"KanjiLens"' in query and "Word:名前" in query
    update = next(c["params"]["note"] for c in fake.calls if c["action"] == "updateNoteFields")
    assert update["id"] == 77 and update["fields"]["Translation"] == "What's your name?"


def test_text_from_the_game_cannot_play_sounds_and_keeps_its_lines():
    fields = dict(zip(anki.FIELDS, _note(translation="one\ntwo [sound:x.mp3]").fields))
    assert fields["Translation"] == "one<br>two &#91;sound:x.mp3]"


def test_a_broken_answer_is_not_available():
    import http.client

    def broken(request, timeout):
        raise http.client.BadStatusLine("x")

    assert not anki.AnkiConnect(opener=broken).available()
