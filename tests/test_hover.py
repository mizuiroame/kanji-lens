import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from kanjilens.config import Settings
from kanjilens.reader import Reader
from kanjilens.scene.detect import Box
from kanjilens.translate import Translated
from kanjilens.ui.main_window import AppContext, MainWindow
from kanjilens.ui.targets import physical_to_logical
from kanjilens.capture.windows import Rect, parse_geometry

from .test_ui import FakeOcr

LINE = Box(100, 100, 700, 150)
TEXT = "日本に行きたい。"


class FakeDetector:
    def __init__(self, boxes):
        self.boxes = boxes

    def detect(self, image):
        return list(self.boxes)


class FakeTarget:
    label = "Fake game"

    def __init__(self, rect=QRect(200, 100, 800, 400)):
        self._rect = rect
        self.covered = False

    def rect(self):
        return self._rect

    def grab(self, rect):
        return Image.new("RGB", (rect.width(), rect.height()), "white")

    def under_cursor(self):
        return not self.covered


class LineOcr(FakeOcr):
    def read_line(self, crop, vertical=False):
        self.calls.append(crop.size)
        return TEXT

    def read_lines(self, crops):
        return [self.read_line(crop, vertical) for crop, vertical in crops]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tokenizer, known, dictionary, monkeypatch):
    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    monkeypatch.setattr("kanjilens.translate.translate_with_engine",
                        lambda text, spelled_out="": Translated("I want to go to Japan.", "", text))
    monkeypatch.setattr("kanjilens.translate.warm_up", lambda: None)
    win = MainWindow(AppContext(Reader(tokenizer, known, dictionary), known, LineOcr(), Settings(watch_screenshots=False)))
    win.hover.tracker._detector = FakeDetector([LINE])
    yield win
    win.hover.stop()
    win.background.wait()
    win.close()


def settle(win, scans=2):
    for _ in range(scans):
        win.hover.scan()
        win.background.wait()
        for _ in range(5):
            QApplication.processEvents()


def point_at(monkeypatch, win, char_index, text=TEXT):
    target = win.hover.target.rect()
    step = LINE.width / len(text)
    pos = QPoint(target.x() + LINE.x0 + int(step * (char_index + 0.5)), target.y() + 125)
    monkeypatch.setattr("kanjilens.ui.hover_session.QCursor.pos", staticmethod(lambda: pos))
    win.hover.track_cursor()
    win.background.wait()
    QApplication.processEvents()


def test_hovering_a_word_shows_card_with_reading_meaning_sentence_translation(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    card = window.hover.card
    assert card.isVisible() and window.hover.highlight.isVisible()
    header = card.header.text()
    assert "行く" in header and "いく" in header and "to go" in header and "JLPT N5" in header
    assert "".join(aw.word.surface for aw in card.sentence.words()) == TEXT
    assert card.sentence.words()[card.sentence.selected_index()].word.lemma == "行く"
    assert card.translation.text().startswith("I want to ") and "go</span> to Japan." in card.translation.text()


def test_particles_and_empty_space_hide_the_card(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    point_at(monkeypatch, window, TEXT.index("に"))  # particle
    window.hover._hide.timeout.emit()
    assert not window.hover.card.isVisible()


def test_unchanged_text_is_not_reread(window):
    window.hover.start(FakeTarget())
    settle(window, scans=5)
    assert window.ctx.ocr.calls == [(LINE.width + 12, LINE.height + 12)]  # one OCR for one line (crop padded)


def test_known_hotkey_toggles_hovered_word(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover.toggle_known_hovered()
    assert window.ctx.known.is_word_known("行く")
    assert "✓ KNOWN" in window.hover.card.header.text()
    assert "marked as known" in window.hover.card.header.text()  # big confirmation at the top
    window.hover.toggle_known_hovered()
    assert not window.ctx.known.is_word_known("行く")


def test_card_follows_moved_window(window, monkeypatch):
    target = FakeTarget()
    window.hover.start(target)
    settle(window)
    target._rect = QRect(500, 300, 800, 400)  # user dragged the game window
    settle(window, scans=1)
    point_at(monkeypatch, window, TEXT.index("日"))
    assert window.hover.card.isVisible()
    assert "日本" in window.hover.card.header.text()


def test_stop_hides_everything(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, 0)
    window.hover.stop()
    assert not window.hover.active and not window.hover.card.isVisible()


def test_minimised_window_is_skipped(window):
    class Gone(FakeTarget):
        def rect(self):
            return None

    window.hover.start(Gone())
    window.hover.scan()
    assert window.ctx.ocr.calls == []


def test_geometry_helpers(qapp):
    assert parse_geometry("WINDOW=1\nX=10\nY=20\nWIDTH=640\nHEIGHT=480\nSCREEN=0") == Rect(10, 20, 640, 480)
    assert parse_geometry("garbage") is None
    logical = physical_to_logical(Rect(100, 100, 640, 480))
    assert logical.width() > 0 and logical.height() > 0


def test_no_card_when_another_window_covers_the_game(window, monkeypatch):
    target = FakeTarget()
    window.hover.start(target)
    settle(window)
    target.covered = True  # e.g. VS Code in front of the emulator
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover._hide.timeout.emit()
    assert not window.hover.card.isVisible()


def test_non_japanese_lines_are_dropped(window):
    class Mixed(FakeDetector):
        pass

    window.hover.tracker._detector = Mixed([Box(0, 0, 300, 20), LINE])
    texts = iter(["Archivo Emulación Ver", TEXT])
    window.hover.tracker._read_line = lambda crop, vertical=False: next(texts)
    window.hover.tracker._read_lines = None
    window.hover.start(FakeTarget())
    settle(window)
    assert window.hover._frame.scene.text_signature == (TEXT,)


def _pending_jobs(window, monkeypatch):
    jobs = []
    monkeypatch.setattr(window.background, "run", lambda fn, done, failed: jobs.append((fn, done, failed)))
    return jobs


def test_late_translation_does_not_land_on_another_sentence(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    jobs = _pending_jobs(window, monkeypatch)
    window.hover.card.show()
    assert window.hover._translation_text("文一。") == "translating…"
    assert window.hover._translation_text("文二。") == "translating…"  # mouse moved on
    jobs[0][1](Translated("Sentence one.", "", ""))  # first result arrives late
    assert window.hover.card.translation.text() != "Sentence one."
    jobs[1][1](Translated("Sentence two.", "", ""))
    assert window.hover.card.translation.text() == "Sentence two."
    assert window.hover._translation_text("文一。") == "Sentence one."  # cached for later


def test_same_sentence_is_translated_once(window, monkeypatch):
    window.hover.start(FakeTarget())
    jobs = _pending_jobs(window, monkeypatch)
    for _ in range(5):
        window.hover._translation_text("同じ文。")
    assert len(jobs) == 1


def test_transient_failure_does_not_disable_translation(window, monkeypatch):
    window.hover.start(FakeTarget())
    jobs = _pending_jobs(window, monkeypatch)
    window.hover._translation_text("文。")
    jobs[0][2]("CUDA hiccup")
    assert not window.translations._missing
    window.hover._translation_text("文。")
    assert len(jobs) == 2  # retried


def test_missing_model_is_reported_once(window, monkeypatch):
    window.hover.start(FakeTarget())
    jobs = _pending_jobs(window, monkeypatch)
    window.hover._translation_text("文。")
    jobs[0][2]("ja->en model missing. Run: kanjilens setup --translation")
    assert "not installed" in window.hover._translation_text("別の文。")
    assert len(jobs) == 1


def test_card_is_wide_not_tall(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    card = window.hover.card
    assert card.width() > card.height()
    assert card.sentence._ruby_font.pointSizeF() >= 13


def test_known_hotkey_works_right_after_card_hides(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover.card.hide()  # e.g. the game's menu bar grabbed Alt for a moment
    window.hover.toggle_known_hovered()
    assert window.ctx.known.is_word_known("行く")


def test_known_hotkey_ignored_when_nothing_was_hovered_recently(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover.card.hide()
    window.hover._hovered_at -= 10
    window.hover.toggle_known_hovered()
    assert not window.ctx.known.is_word_known("行く")


def test_hover_follows_text_that_moved_without_changing(window, monkeypatch):
    det = window.hover.tracker._detector
    window.hover.start(FakeTarget())
    settle(window)
    det.boxes = [Box(LINE.x0, LINE.y0 + 60, LINE.x1, LINE.y1 + 60)]  # whole text shifted down
    settle(window)
    target = window.hover.target.rect()
    step = LINE.width / len(TEXT)
    pos = QPoint(target.x() + LINE.x0 + int(step * (TEXT.index("行") + 0.5)), target.y() + 125 + 60)
    monkeypatch.setattr("kanjilens.ui.hover_session.QCursor.pos", staticmethod(lambda: pos))
    window.hover.track_cursor()
    assert window.hover.card.isVisible() and "行く" in window.hover.card.header.text()


def test_known_toggle_redraws_even_if_mouse_cannot_be_resolved(window, monkeypatch):
    target = FakeTarget()
    window.hover.start(target)
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    target.covered = True  # at the instant of the keypress the mouse check fails
    window.hover.toggle_known_hovered()
    header = window.hover.card.header.text()
    assert window.hover.card.isVisible()
    assert "marked as known" in header and "✓ KNOWN" in header


def test_known_toggle_reshows_a_card_that_just_hid(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover._hide_card()  # hid a moment before the keypress
    window.hover.toggle_known_hovered()
    assert window.hover.card.isVisible() and "marked as known" in window.hover.card.header.text()


def test_known_toggle_from_hover_updates_main_reader(window, monkeypatch):
    window.show_text(TEXT)  # the main reader shows the same sentence
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover.toggle_known_hovered()
    main_word = next(aw for aw in window.current_analysis().words if aw.word.lemma == "行く")
    assert main_word.known
    assert all(seg.ruby is None for seg in main_word.segments)


def test_known_toggle_in_main_reader_updates_hover_card(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.ctx.known.add_word("行く")
    window.known_changed()  # e.g. from the Known words dialog
    assert "✓ KNOWN" in window.hover.card.header.text()


def test_repeated_known_presses_are_idempotent(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    for _ in range(7):  # the user mashing Ctrl+Alt+K
        window.hover.mark_hovered(True)
    assert window.ctx.known.is_word_known("行く")
    header = window.hover.card.header.text()
    assert "marked as known" in header and "furigana back on" not in header
    window.hover.mark_hovered(False)
    window.hover.mark_hovered(False)
    assert not window.ctx.known.is_word_known("行く")
    assert "furigana back on" in window.hover.card.header.text()


def test_confirmation_banner_only_on_the_marked_word(window, monkeypatch):
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover.mark_hovered(True)
    point_at(monkeypatch, window, TEXT.index("日"))  # another word, within the banner time
    header = window.hover.card.header.text()
    assert "日本" in header and "marked as known" not in header and "行く" not in header


TWO_LINES = ("電話を手掛かりにここを", "訪れた人の名前を思い出す")


def _two_line_scene(window):
    """Two lines of one paragraph, 電話 and 名前 already known before hovering."""
    boxes = [Box(100, 100, 650, 150), Box(100, 200, 700, 250)]
    texts = iter(TWO_LINES)
    window.hover.tracker._detector = FakeDetector(boxes)
    window.hover.tracker._read_line = lambda crop, vertical=False: next(texts)
    window.hover.tracker._read_lines = None
    for lemma in ("電話", "名前"):
        window.ctx.known.add_word(lemma)
    window.hover.start(FakeTarget())
    settle(window)


def _hover_word(window, monkeypatch, surface):
    frame = window.hover._frame
    paragraph = frame.scene.paragraphs[0]
    start = paragraph.text.index(surface)
    pos = window.hover._to_global(frame, paragraph.span_boxes(start, start + 1)[0]).center()
    monkeypatch.setattr("kanjilens.ui.hover_session.QCursor.pos", staticmethod(lambda: pos))
    window.hover.track_cursor()
    return window.hover.card.header.text()


def test_known_words_do_not_capture_the_hover_of_other_words(window, monkeypatch):
    _two_line_scene(window)
    for surface, lemma, is_known in [
        ("電話", "電話", True), ("手掛", "手掛かり", False), ("訪れ", "訪れる", False),
        ("名前", "名前", True), ("思い", "思い出す", False), ("電話", "電話", True), ("人", "人", False),
    ]:
        header = _hover_word(window, monkeypatch, surface)
        assert f">{lemma}</span>" in header or f"dictionary form: {lemma}" in header  # the word, as found
        assert ("✓ KNOWN" in header) == is_known


def test_failed_card_hides_the_previous_word_and_recovers(window, monkeypatch):
    _two_line_scene(window)
    _hover_word(window, monkeypatch, "電話")
    detail, calls = window.ctx.reader.detail, []
    monkeypatch.setattr(window.ctx.reader, "detail", lambda word: calls.append(word) or 1 / 0)
    for _ in range(3):
        _hover_word(window, monkeypatch, "訪れ")
    assert len(calls) == 1  # not once per cursor tick
    assert not window.hover.card.isVisible()  # 電話 is not left up over 訪れた
    window.hover.mark_hovered(False)  # the hotkey must not act on a word that isn't shown
    assert window.ctx.known.is_word_known("電話")
    monkeypatch.setattr(window.ctx.reader, "detail", detail)
    _hover_word(window, monkeypatch, "電話")
    assert "訪れる" in _hover_word(window, monkeypatch, "訪れ")
    assert window.hover.card.isVisible()


def test_every_shown_word_is_logged_for_diagnosis(window, monkeypatch, caplog):
    _two_line_scene(window)
    with caplog.at_level("INFO", logger="kanjilens.ui.hover_session"):
        _hover_word(window, monkeypatch, "訪れ")
    assert "hover show: lemma=訪れる" in caplog.text


class _SecondMonitor:
    GEOMETRY = QRect(1920, 0, 1920, 1080)

    @classmethod
    def screenAt(cls, point):  # noqa: N802
        return cls if cls.GEOMETRY.contains(point) else None

    @classmethod
    def availableGeometry(cls):  # noqa: N802
        return cls.GEOMETRY


@pytest.mark.parametrize("cursor", [QPoint(2400, 300), QPoint(3800, 300), QPoint(2400, 1060), QPoint(1925, 5)])
def test_card_stays_on_the_monitor_the_cursor_is_on(window, monkeypatch, cursor):
    monkeypatch.setattr("kanjilens.ui.targets.QGuiApplication", _SecondMonitor)
    card = window.hover.card
    card.show_near(cursor)
    placed = card.geometry()
    card.hide()
    assert _SecondMonitor.GEOMETRY.contains(placed)
    assert not placed.contains(cursor)  # never on top of the word being read


LONG_TRANSLATION = "a fairly long machine translation that needs several lines in the card " * 4


def test_card_can_always_shrink_and_never_cuts_its_text(window):
    """Windows refuses to make a window smaller than its minimum. The card kept the
    minimum of its tallest content, so after shrinking once Qt and Windows disagreed
    on the size and nothing drawn afterwards reached the screen."""
    card = window.hover.card
    words = window.ctx.reader.annotate(TEXT)
    banner = "<div style='font-size:13pt'>✓ marked as known</div>"
    for header, translation in [("word", "short"), (banner + "word<br>" * 12, LONG_TRANSLATION), ("word", "short")]:
        card.show_word(header, words, 0, translation, "footer")
        card.show_near(QPoint(10, 10))
        QApplication.processEvents()
        assert card.minimumHeight() == 0
        assert card.height() == card.layout().totalHeightForWidth(card.width())
        assert card.translation.height() >= card.translation.heightForWidth(card.translation.width())
        assert card.header.geometry().bottom() <= card.footer.geometry().top()
    card.hide()


def test_known_hotkey_marks_and_unmarks(window, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("kanjilens.ui.hover_session.time.monotonic", lambda: clock[0])
    _two_line_scene(window)
    _hover_word(window, monkeypatch, "訪れ")
    for expected in (True, False, True):
        window.knownHotkeyPressed.emit()
        QApplication.processEvents()
        assert window.ctx.known.is_word_known("訪れる") == expected
        clock[0] += 1


def test_known_hotkey_double_press_counts_once(window, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("kanjilens.ui.hover_session.time.monotonic", lambda: clock[0])
    _two_line_scene(window)
    _hover_word(window, monkeypatch, "訪れ")
    window.hover.known_hotkey()
    clock[0] += 0.2  # a real bounce seen in the log: 198 ms
    window.hover.known_hotkey()
    assert window.ctx.known.is_word_known("訪れる")
    _hover_word(window, monkeypatch, "思い")
    window.hover.known_hotkey()  # another word is a new press, not a bounce
    assert window.ctx.known.is_word_known("思い出す")


def test_known_words_show_up_in_their_tab(window, monkeypatch):
    before = len(window.ctx.known.words()) + len(window.ctx.known.kanji())
    _two_line_scene(window)
    _hover_word(window, monkeypatch, "訪れ")
    window.hover.known_hotkey()
    tab = window.known_panel.words_tab
    assert "訪れる" in [tab.list.item(i).text() for i in range(tab.list.count())]
    added = len(window.ctx.known.words()) + len(window.ctx.known.kanji()) - before
    assert added >= 1
    index = window.tabs.indexOf(window.known_panel)
    assert window.tabs.isTabVisible(index) and window.tabs.tabText(index) == f"Known words ({before + added})"


def test_removing_a_known_word_stays_in_the_known_tab(window):
    window.analyze("本を読む")
    window.ctx.known.add_word("本")
    window.open_known()
    window.known_panel.refresh()
    items = window.known_panel.words_tab.list
    items.setCurrentItem(next(items.item(i) for i in range(items.count()) if items.item(i).text() == "本"))
    window.known_panel.words_tab.remove_button.click()
    assert not window.ctx.known.is_word_known("本")
    assert window.tabs.currentWidget() is window.known_panel
    window.show_text("名前を思い出す")  # from the live panel
    assert window.tabs.currentWidget() is window.known_panel
    window.show_word(0)
    assert window.tabs.currentWidget() is window.word_view


def test_main_window_opens_fully_inside_the_primary_screen(window):
    window.place_on_screen()
    available = QApplication.primaryScreen().availableGeometry()
    assert available.contains(window.geometry())
    assert window.y() > available.top()  # title bar reachable


def test_every_finished_scan_is_told_with_the_text_and_the_picture(window):
    seen = []
    window.hover.scanned.connect(lambda texts: seen.append(texts))
    window.hover.start(FakeTarget())
    settle(window, scans=3)  # the text is the same after the first
    assert len(seen) >= 3 and seen[-2:] == [(TEXT,), (TEXT,)]  # also when it didn't change
    assert window.hover.frame_image() is not None


def test_read_now_scans_at_once_or_right_after_the_scan_under_way(window):
    seen = []
    window.hover.scanned.connect(lambda texts: seen.append(texts))
    window.hover.start(FakeTarget())
    window.background.wait()
    for _ in range(5):
        QApplication.processEvents()
    count = len(seen)
    window.hover._busy = True  # a scan is under way
    window.hover.read_now()
    window.hover._on_scene(None, QRect(200, 100, 800, 400), 1.0)  # it ends
    for _ in range(3):
        QApplication.processEvents()  # the one asked for starts
        window.background.wait()
    assert len(seen) == count + 2  # the one under way, and the one asked for
    window.hover.read_now()  # nothing under way: at once
    window.background.wait()
    for _ in range(3):
        QApplication.processEvents()
    assert len(seen) == count + 3


def test_the_games_furigana_is_read_once(window):
    assert window.hover.tracker._read_ruby_lines == window.ctx.ocr.read_lines_once
