from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from kanjilens.dictionary.build import build
from kanjilens.dictionary.lookup import Dictionary
from kanjilens.known import KnownStore

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("KANJILENS_HOME", str(tmp_path / "home"))


class _Deaf:
    """Tests never listen to this computer's sound."""

    def __init__(self, ring):
        self.ring = ring

    def start(self):
        pass

    def stop(self, wait_s=0):
        pass


@pytest.fixture(autouse=True)
def no_real_graphics_cards(monkeypatch):
    """Tests never depend on this computer's cards (tests that need some give their own)."""
    monkeypatch.setattr("kanjilens.gpu.adapters", lambda: ())


@pytest.fixture(autouse=True)
def no_real_sound(monkeypatch):
    monkeypatch.setattr("kanjilens.ui.game_voice.LoopbackRecorder", _Deaf)


@pytest.fixture
def known(tmp_path) -> KnownStore:
    store = KnownStore(tmp_path / "user.sqlite")
    yield store
    store.close()


@pytest.fixture
def dict_db(tmp_path) -> Path:
    gz = tmp_path / "JMdict_e.gz"
    gz.write_bytes(gzip.compress((FIXTURES / "jmdict_sample.xml").read_bytes()))
    db = tmp_path / "dictionary.sqlite"
    build(db, gz, [FIXTURES / "n5.csv", FIXTURES / "n3.csv"])
    return db


@pytest.fixture
def dictionary(dict_db) -> Dictionary:
    d = Dictionary(dict_db)
    yield d
    d.close()


@pytest.fixture(scope="session")
def tokenizer():
    from kanjilens.text.tokenizer import FugashiTokenizer

    return FugashiTokenizer()
