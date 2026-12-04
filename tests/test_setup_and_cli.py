import gzip
import shutil

import pytest

from kanjilens import paths
from kanjilens.cli import main
from kanjilens.setup_data import JMDICT_URL, http_download, run_setup

from .conftest import FIXTURES


def fake_download(calls):
    def download(url, dest):
        calls.append(url)
        if url == JMDICT_URL:
            dest.write_bytes(gzip.compress((FIXTURES / "jmdict_sample.xml").read_bytes()))
        else:
            level = url.rsplit("/n", 1)[1][0]
            src = FIXTURES / f"n{level}.csv"
            if src.exists():
                shutil.copy(src, dest)
            else:
                dest.write_text("expression,reading,meaning,tags,guid\n", encoding="utf-8")

    return download


def test_run_setup_builds_database_and_caches_downloads():
    calls = []
    stats = run_setup(download=fake_download(calls), report=lambda _: None)
    assert stats["entries"] == 10  # the sample JMdict (its German-only entry is left out)
    assert paths.dictionary_db().exists()
    assert len(calls) == 6
    run_setup(download=fake_download(calls), report=lambda _: None)
    assert len(calls) == 6  # cached


def test_http_download_rejects_plain_http(tmp_path):
    with pytest.raises(ValueError):
        http_download("http://example.com/x", tmp_path / "x")


def test_cli_read_prints_furigana_levels_and_definitions(capsys):
    run_setup(download=fake_download([]), report=lambda _: None)
    assert main(["read", "日本に行きたい"]) == 0
    out = capsys.readouterr().out
    assert "日本[にほん]に行[い]きたい" in out
    assert "N5  行きたい" in out
    assert "to go" in out and "want to (-tai)" in out


def test_cli_known_add_then_read_hides_furigana(capsys):
    assert main(["known", "add", "行く", "日"]) == 0
    main(["read", "日本に行く"])
    first_line = capsys.readouterr().out.splitlines()[0]
    assert first_line == "日本[にほん]に行く"
    main(["known", "list"])
    out = capsys.readouterr().out
    assert "行く" in out and "kanji: 日" in out


def test_redirects_to_http_are_refused():
    import urllib.error
    import urllib.request

    from kanjilens.setup_data import _HttpsOnlyRedirects

    req = urllib.request.Request("https://example.com/a")
    with pytest.raises(urllib.error.URLError):
        _HttpsOnlyRedirects().redirect_request(req, None, 302, "Found", {}, "http://evil.example/a")


def test_setup_downloads_the_text_reader_once(monkeypatch, capsys):
    import types

    from kanjilens import cli, ocr

    monkeypatch.setattr("kanjilens.setup_data.run_setup", lambda **kwargs: None)
    monkeypatch.setattr(ocr, "is_available", lambda: True)  # CI installs no onnxruntime
    downloads = []

    def install(report):
        report(ocr.READER.size // 2, ocr.READER.size)
        report(ocr.READER.size, ocr.READER.size)
        downloads.append(1)

    monkeypatch.setattr(ocr, "install", install)
    args = types.SimpleNamespace(force=False, jmdict=None, translation=False, cat=False)
    monkeypatch.setattr(ocr.OcrEngine, "is_cached", lambda self: False)
    assert cli._cmd_setup(args) == 0 and downloads == [1]
    assert "100%" in capsys.readouterr().out
    monkeypatch.setattr(ocr.OcrEngine, "is_cached", lambda self: True)
    assert cli._cmd_setup(args) == 0 and downloads == [1]


def test_a_download_that_fails_is_told(monkeypatch, capsys):
    from kanjilens import cli

    def broken(report):
        raise OSError("no internet")

    assert cli._download("The text reader", 10, broken) == 1
    assert "no internet" in capsys.readouterr().err
