"""Offscreen smoke tests for the Qt widgets (no display needed)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from kanjilens import ocr
from kanjilens.config import Region, Settings
from kanjilens.reader import Reader
from kanjilens.ui.detail_html import sentence_html, word_html
from kanjilens.ui.image_canvas import ImageCanvas, crop
from kanjilens.ui.main_window import AppContext, MainWindow
from kanjilens.ui.ruby_view import RubyView


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeOcr(ocr.OcrEngine):
    def __init__(self, text="映画を見た"):
        super().__init__()
        self._model = object()  # counts as loaded: hover must not load the real one
        self.text = text
        self.calls = []

    def read(self, image):
        self.calls.append(image.size)
        return self.text


@pytest.fixture
def window(qapp, tokenizer, known, dictionary):
    ctx = AppContext(Reader(tokenizer, known, dictionary), known, FakeOcr(), Settings(watch_screenshots=False))
    win = MainWindow(ctx)
    win.resize(1000, 700)
    yield win
    win._bg.wait()
    win.close()


def test_ruby_view_lays_out_and_hit_tests(qapp, tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    view = RubyView()
    view.resize(500, 200)
    view.set_words(reader.annotate("日本に行きたい"))
    rect = view.word_rect(0)
    assert rect is not None and rect.width() > 0
    assert view.index_at(rect.center()) == 0
    assert view.selected_index() == 0
    view.grab()  # exercises paintEvent


def test_ruby_view_keyboard_skips_particles(qapp, tokenizer, known):
    view = RubyView()
    view.set_words(Reader(tokenizer, known, None).annotate("映画を見る"))
    activated = []
    view.wordActivated.connect(activated.append)
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent

    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert activated == [2]  # 映画(0) -> を(1, particle) skipped -> 見る(2)


def test_analyze_fills_panels_and_toggle_known(window):
    window.analyze("日本に行きたい")
    assert "日本" in window.word_view.toPlainText()
    assert "SENTENCE LEVEL" in window.sentence_view.toPlainText()
    assert "WORD BY WORD" in window.sentence_view.toPlainText() and "to go" in window.sentence_view.toPlainText()
    index = next(i for i, aw in enumerate(window._analysis.words) if aw.word.lemma == "行く")
    window.toggle_known(index)
    assert window.ctx.known.is_word_known("行く")
    assert window._analysis.words[index].known
    window.toggle_known(index)
    assert not window.ctx.known.is_word_known("行く")


def test_region_selection_runs_ocr_and_remembers_region(window, monkeypatch):
    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    window.canvas.set_image(Image.new("RGB", (800, 600), "white"))
    window._on_canvas_region(Region(100, 100, 200, 50))
    window._bg.wait()
    QApplication.processEvents()
    assert window.ctx.ocr.calls == [(200, 50)]
    assert window.source.toPlainText() == "映画を見た"
    assert window.ctx.settings.fixed_region == Region(100, 100, 200, 50)


def test_fixed_region_applies_to_loaded_screenshot(window, tmp_path, monkeypatch):
    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    window.ctx.settings = window.ctx.settings.with_changes(use_fixed_region=True, fixed_region=Region(0, 0, 40, 30))
    shot = tmp_path / "shot.png"
    Image.new("RGB", (320, 240), "white").save(shot)
    assert window.load_image(shot)
    window._bg.wait()
    QApplication.processEvents()
    assert window.ctx.ocr.calls == [(40, 30)]


def test_canvas_drag_maps_to_image_coordinates(qapp):
    canvas = ImageCanvas()
    canvas.resize(400, 300)
    canvas.set_image(Image.new("RGB", (800, 600)))
    regions = []
    canvas.regionSelected.connect(regions.append)
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent

    def mouse(kind, x, y):
        return QMouseEvent(kind, QPointF(x, y), QPointF(x, y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

    canvas.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, 50, 50))
    canvas.mouseMoveEvent(mouse(QEvent.Type.MouseMove, 150, 100))
    canvas.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, 150, 100))
    assert regions == [Region(100, 100, 200, 100)]  # canvas is half-scale


def test_crop_clamps_to_image():
    img = Image.new("RGB", (100, 100))
    assert crop(img, Region(90, 90, 50, 50)).size == (10, 10)


def test_html_is_escaped(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    analysis = reader.analyze("<b>日本</b>")
    html = sentence_html(analysis)
    detail = reader.detail(next(aw.word for aw in analysis.words if aw.word.lemma == "日本"))
    assert "<b>日本" not in word_html(detail, False, set()) + html


def test_stale_ocr_result_is_discarded(window, monkeypatch):
    jobs = []
    monkeypatch.setattr(window._bg, "run", lambda fn, done, failed: jobs.append(done))
    img = Image.new("RGB", (50, 50))
    window.run_ocr(img)
    window.run_ocr(img)
    jobs[1]("新しい")
    jobs[0]("古い")  # older job finishes last
    assert window.source.toPlainText() == "新しい"


def test_stale_ocr_still_releases_custom_callers(window, monkeypatch):
    jobs, seen = [], []
    monkeypatch.setattr(window._bg, "run", lambda fn, done, failed: jobs.append(done))
    img = Image.new("RGB", (50, 50))
    window.run_ocr(img, on_text=seen.append)
    window.run_ocr(img, on_text=seen.append)
    jobs[0]("古い")
    jobs[1]("新しい")
    assert seen == ["", "新しい"]


def test_ipc_roundtrip_from_another_process(qapp, monkeypatch):
    import subprocess
    import sys
    import time

    from kanjilens import ipc

    monkeypatch.setenv(ipc.NAME_OVERRIDE, f"kanjilens-test-{os.getpid()}")
    server = ipc.CommandServer()
    assert server.listen()
    received = []
    server.command.connect(received.append)
    assert not ipc.CommandServer().listen()  # never steals a live instance's name

    client = subprocess.Popen(
        [sys.executable, "-c", "from PySide6.QtCore import QCoreApplication; from kanjilens import ipc; "
         "app = QCoreApplication([]); raise SystemExit(0 if ipc.send('capture') else 1)"],
    )
    deadline = time.time() + 20
    while client.poll() is None and time.time() < deadline:
        QApplication.processEvents()
    for _ in range(20):
        QApplication.processEvents()
    assert client.returncode == 0
    assert received == ["capture"]
    with pytest.raises(ValueError):
        ipc.send("rm -rf")


def test_short_pos_labels():
    from kanjilens.ui.detail_html import short_pos

    assert short_pos(("noun (common) (futsuumeishi)", "noun or participle which takes the aux. verb suru")) == ["noun", "suru verb"]
    assert short_pos(("Godan verb with 'su' ending", "transitive verb")) == ["godan verb", "transitive"]
    assert short_pos(("something exotic (rare)",)) == ["something exotic"]


def test_the_word_as_found_comes_first_and_its_dictionary_form_after(tokenizer, known, dictionary):
    from kanjilens.ui.detail_html import hover_html

    reader = Reader(tokenizer, known, dictionary)
    word = next(aw.word for aw in reader.annotate("行きました") if aw.word.is_content)
    detail = reader.detail(word)
    for html in (hover_html(detail, False), word_html(detail, False, set())):
        assert html.index("行きました") < html.index("dictionary form") < html.index("行く")


def test_a_particle_has_a_card_but_no_study(window):
    window.analyze("行くのか？")
    index = next(i for i, aw in enumerate(window.current_analysis().words) if aw.word.surface == "のか")
    assert window.word_detail(index) is not None and window._render_word(index)
    window.study_word(index)
    assert window.ctx.study.lemmas() == []


def test_a_particle_clicked_is_no_word_looked_up(window, monkeypatch):
    looked = []
    monkeypatch.setattr(window.progress, "looked_up", lambda *args: looked.append(args))
    window.analyze("行くのか？")
    looked.clear()  # the first word is shown on its own
    words = window.current_analysis().words
    window.show_word(next(i for i, aw in enumerate(words) if aw.word.surface == "のか"))
    assert looked == []
    window.show_word(next(i for i, aw in enumerate(words) if aw.word.surface == "行く"))
    assert len(looked) == 1


def test_a_word_usually_written_in_kana_gets_no_kanji_dictionary_form(tokenizer, known, dictionary):
    from kanjilens.ui.detail_html import hover_html

    reader = Reader(tokenizer, known, dictionary)
    word = next(aw.word for aw in reader.annotate("あそこに行く") if aw.word.surface == "あそこ")
    assert "dictionary form" not in hover_html(reader.detail(word), False)
