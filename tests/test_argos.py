"""Argos Translate's ja->en model, run directly with CTranslate2 (the argostranslate package needs PyTorch)."""

import hashlib
import io
import sys
import types
import zipfile

import pytest

from kanjilens import argos
from kanjilens.cat_download import RemoteFile


def _package() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("ja_en/metadata.json", '{"from_code": "ja", "to_code": "en"}')
        z.writestr("ja_en/sentencepiece.model", b"spm")
        z.writestr("ja_en/model/model.bin", b"weights")
        z.writestr("ja_en/model/shared_vocabulary.txt", "a\nb")
        z.writestr("ja_en/stanza/ja/tokenize/gsd.pt", b"torch only")
        z.writestr("../evil.txt", b"outside")
    return buffer.getvalue()


class Response:
    def __init__(self, data):
        self.data, self.status = io.BytesIO(data), 200

    def read(self, n=-1):
        return self.data.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def server(monkeypatch, tmp_path):
    data = _package()
    monkeypatch.setattr(argos, "PACKAGE", RemoteFile("ja_en.argosmodel", "", len(data), hashlib.sha256(data).hexdigest()))
    monkeypatch.setattr(argos.cat_download, "opener", types.SimpleNamespace(open=lambda request, timeout: Response(data)))
    monkeypatch.setattr(argos, "LEGACY", tmp_path / "old-argos" / "ja_en")
    return data


def test_installs_the_model_without_what_only_pytorch_reads(server):
    assert argos.installed_folder() is None
    argos.install()
    folder = argos.installed_folder()
    assert folder == argos.cat_download.models_dir() / argos.FOLDER
    assert (folder / "model" / "model.bin").read_bytes() == b"weights" and (folder / "sentencepiece.model").exists()
    assert not (folder / "stanza").exists() and not (folder.parent / "evil.txt").exists()
    assert not any(argos.cat_download.models_dir().glob("*.part"))


def test_a_model_installed_by_argostranslate_is_used_as_it_is(server):
    old = argos.LEGACY
    (old / "model").mkdir(parents=True)
    (old / "model" / "model.bin").write_bytes(b"w")
    (old / "sentencepiece.model").write_bytes(b"s")
    assert argos.installed_folder() == old


def test_translates_as_argostranslate_did(monkeypatch, tmp_path):
    calls = {}

    class Translator:
        def __init__(self, path, **kwargs):
            calls["init"] = (path, kwargs)

        def translate_batch(self, batch, **kwargs):
            calls["batch"], calls["options"] = batch, kwargs
            return [types.SimpleNamespace(hypotheses=[["▁I", "▁like", "▁cats", "."]], scores=[-1.0])]

    class Processor:
        def __init__(self, model_file):
            calls["spm"] = model_file

        def encode(self, text, out_type):
            return ["▁猫", "が", "好き"]

        def decode_pieces(self, pieces):
            return "".join(pieces)

    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(Translator=Translator))
    monkeypatch.setitem(sys.modules, "sentencepiece", types.SimpleNamespace(SentencePieceProcessor=Processor))
    translator = argos.ArgosTranslator(tmp_path)
    assert translator.translate("猫が好き。") == "I like cats."
    assert calls["batch"] == [["▁猫", "が", "好き"]] and calls["init"][0] == str(tmp_path / "model")
    assert calls["options"]["beam_size"] == 4 and calls["options"]["length_penalty"] == 0.2
    assert calls["options"]["replace_unknowns"] is True


def _fake_models(monkeypatch, answers):
    """A model that answers ``answers[0]``, and ``answers[1]`` when asked not to give unknown words."""
    asked = []

    class Translator:
        def __init__(self, path, **kwargs):
            pass

        def translate_batch(self, batch, **kwargs):
            asked.append(kwargs)
            answer = answers[1] if kwargs.get("disable_unk") else answers[0]
            return [types.SimpleNamespace(hypotheses=[[answer]], scores=[-1.0])]

    class Processor:
        def __init__(self, model_file):
            pass

        def encode(self, text, out_type):
            return list(text)

        def decode_pieces(self, pieces):
            return "".join(pieces)

    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(Translator=Translator))
    monkeypatch.setitem(sys.modules, "sentencepiece", types.SimpleNamespace(SentencePieceProcessor=Processor))
    return asked


@pytest.mark.parametrize("leaked", [
    "▁When▁the▁world▁is▁sしたpted▁in▁time",  # issue #1
    "▁When▁the▁world▁isこed▁only▁in▁darkness",
    "▁When▁the▁world▁was▁s。pted▁in▁time.",
    "▁Hey,▁we're」ry.",
])
def test_japanese_copied_into_the_english_is_translated_again_without_unknown_words(monkeypatch, tmp_path, leaked):
    asked = _fake_models(monkeypatch, (leaked, "▁When▁the▁world▁is▁swelling"))
    assert argos.ArgosTranslator(tmp_path).translate("世界が") == "When the world is swelling"
    assert [bool(options.get("disable_unk")) for options in asked] == [False, True]


@pytest.mark.parametrize("english", ["▁Price▁is▁300▁yen★", "▁\"ΩΔ\"▁said", "▁Mr.▁𠮷▁・▁left♪"])
def test_symbols_and_rare_kanji_copied_from_the_game_are_kept(monkeypatch, tmp_path, english):
    asked = _fake_models(monkeypatch, (english, "unused"))
    assert argos.ArgosTranslator(tmp_path).translate("価格") == english.replace("▁", " ").removeprefix(" ")
    assert len(asked) == 1


def _ranked_models(monkeypatch, ranked, unk_free=None):
    """A model whose hypotheses for a sentence are ``ranked[sentence]``, best first, or ``unk_free[sentence]``
    when asked not to give unknown words."""
    asked = []

    class Translator:
        def __init__(self, path, **kwargs):
            pass

        def translate_batch(self, batch, **kwargs):
            sentence = "".join(batch[0])
            asked.append((sentence, kwargs["num_hypotheses"]))
            answers = unk_free if kwargs.get("disable_unk") else ranked
            hypotheses = [[h] for h in answers[sentence][:kwargs["num_hypotheses"]]]
            return [types.SimpleNamespace(hypotheses=hypotheses, scores=[-1.0] * len(hypotheses))]

    class Processor:
        def __init__(self, model_file):
            pass

        def encode(self, text, out_type):
            return list(text)

        def decode_pieces(self, pieces):
            return "".join(pieces)

    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(Translator=Translator))
    monkeypatch.setitem(sys.modules, "sentencepiece", types.SimpleNamespace(SentencePieceProcessor=Processor))
    return asked


def test_a_sentence_the_model_ranks_nothing_for_gets_its_next_answer(monkeypatch, tmp_path):
    asked = _ranked_models(monkeypatch, {  # issue #2, as the real model ranks them
        "平気よ！": ["▁", "▁!", "▁It's▁ok!", "▁I'm▁so▁happy!"],
        "どこ？": ["▁Where?"],
    })
    assert argos.ArgosTranslator(tmp_path).translate("平気よ！どこ？") == "It's ok! Where?"
    assert asked == [("平気よ！", 1), ("平気よ！", argos.BEAM_SIZE), ("どこ？", 1)]


def test_a_sentence_with_no_answer_at_all_leaves_no_gap(monkeypatch, tmp_path):
    _ranked_models(monkeypatch, {"平気！": ["", "▁!", "▁叽叽", ""], "どこ？": ["▁Where?"]})
    assert argos.ArgosTranslator(tmp_path).translate("平気！どこ？") == "Where?"


def test_nothing_to_say_is_not_made_into_words(monkeypatch, tmp_path):
    asked = _ranked_models(monkeypatch, {"……": [""]})
    assert argos.ArgosTranslator(tmp_path).translate("……") == ""
    assert len(asked) == 1


@pytest.mark.parametrize("sentence, ranked, expected", [
    ("えっ？", ["", "▁Comment", "▁What?", ""], "What?"),
    ("ッ", ["", "▁Home", "▁Close", "▁Contact▁Us"], ""),
])
def test_the_web_page_words_the_model_falls_back_on_are_not_the_next_answer(monkeypatch, tmp_path, sentence, ranked,
                                                                            expected):
    _ranked_models(monkeypatch, {sentence: ranked})
    assert argos.ArgosTranslator(tmp_path).translate(sentence) == expected


@pytest.mark.parametrize("ranked, unk_free, expected", [
    (["", "▁We're▁sしたry"], ["▁We're▁sorry"], "We're sorry"),  # the next answer has Japanese left in it
    (["▁We're▁sしたry"], ["", "▁We're▁sorry"], "We're sorry"),  # without unknown words, nothing comes first
])
def test_both_second_tries_work_together(monkeypatch, tmp_path, ranked, unk_free, expected):
    _ranked_models(monkeypatch, {"ごめん": ranked}, unk_free={"ごめん": unk_free})
    assert argos.ArgosTranslator(tmp_path).translate("ごめん") == expected
