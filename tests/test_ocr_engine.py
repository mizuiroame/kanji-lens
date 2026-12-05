"""OcrEngine: batching, the graphics card and falling back to the CPU, downloading (with a fake reader)."""

import types
from typing import ClassVar

import pytest
from PIL import Image

from kanjilens import ocr
from kanjilens.ocr import BATCH_PIECES, OcrEngine, OcrUnavailable
from kanjilens.reader_beam import Reading
from kanjilens.scene.detect import Box
from kanjilens.scene.tracker import SceneTracker


class FakeReader:
    """Reads each image as its width; fails on the graphics card while ``gpu_error`` is set."""

    made: ClassVar[list] = []
    load_error = None
    gpu_error = None

    def __init__(self, folder, use_gpu=True):
        FakeReader.made.append(use_gpu)
        if FakeReader.load_error and use_gpu:
            raise RuntimeError(FakeReader.load_error)
        self.on_gpu = use_gpu
        self.batches = []

    @property
    def device(self):
        return "the graphics card (DirectML)" if self.on_gpu else "CPU"

    def use_cpu(self):
        self.on_gpu = False

    def encode(self, images):
        if self.on_gpu and FakeReader.gpu_error:
            raise RuntimeError(FakeReader.gpu_error)
        self.batches.append(len(images))
        return [i.width for i in images]

    scores: ClassVar[dict] = {}  # width -> how sure of it; 0 (certain) when not told

    def decode_scored(self, hidden):
        return [Reading(f"字{w}", FakeReader.scores.get(w, 0.0)) for w in hidden]


@pytest.fixture
def fake(monkeypatch):
    FakeReader.made, FakeReader.load_error, FakeReader.gpu_error, FakeReader.scores = [], None, None, {}
    monkeypatch.setattr("kanjilens.reader_onnx.OnnxReader", FakeReader)
    monkeypatch.setattr(ocr.cat_download, "is_installed", lambda model: True)
    monkeypatch.setattr(ocr, "is_available", lambda: True)  # CI installs no onnxruntime
    monkeypatch.setattr("kanjilens.scene.lines.line_pieces", lambda crop, vertical: [crop, crop.resize((7, 7))])
    monkeypatch.setattr("kanjilens.scene.lines.other_cuttings",
                        lambda crop, vertical: [[crop.resize((crop.width + 1, 20))], [crop.resize((crop.width + 2, 20))]])
    return FakeReader


def _crop(width):
    return Image.new("RGB", (width, 20), "white")


def test_lines_are_read_together_and_kept_apart(fake):
    engine = OcrEngine()
    assert engine.read_lines([(_crop(10), False), (_crop(2), False), (_crop(30), True)]) == ["字10字7", "", "字30字7"]
    assert engine._model.batches == [4]
    assert engine.read_line(_crop(12)) == "字12字7"


def test_an_unsure_line_is_read_again_cut_elsewhere(fake):
    fake.scores = {10: -0.02, 11: -0.001, 12: -0.01}  # the first cutting of the 10 px line is doubtful
    engine = OcrEngine()
    assert engine.read_lines([(_crop(10), False), (_crop(30), False)]) == ["字11", "字30字7"]
    assert engine._model.batches == [4, 2]  # only the doubtful line again, its other cuttings together


def test_each_line_read_again_gets_its_own_readings(fake, monkeypatch):
    monkeypatch.setattr("kanjilens.scene.lines.other_cuttings",
                        lambda crop, vertical: [[crop.resize((crop.width + 1, 20)), crop.resize((crop.width + 2, 20))]])
    fake.scores = {20: -0.02, 40: -0.02}  # the second and the fourth line are doubtful
    lines = [(_crop(10), False), (_crop(20), False), (_crop(2), False), (_crop(40), True)]
    assert OcrEngine().read_lines(lines) == ["字10字7", "字21字22", "", "字41字42"]


def test_the_first_reading_stays_when_no_other_is_surer(fake):
    fake.scores = {10: -0.008, 11: -0.02, 12: -0.03}
    assert OcrEngine().read_lines([(_crop(10), False)]) == ["字10字7"]


def test_an_unsure_short_line_is_read_again(fake, monkeypatch):
    monkeypatch.setattr("kanjilens.scene.lines.line_pieces", lambda crop, vertical: [crop])
    fake.scores = {10: -0.02, 11: -0.001, 12: -0.01}
    assert OcrEngine().read_lines([(_crop(10), False)]) == ["字11"]


def test_a_line_is_judged_by_its_surest_reading_not_its_first(fake):
    fake.scores = {10: -0.3, 11: -0.01, 12: -0.02}
    assert OcrEngine().read_lines([(_crop(10), False)]) == ["字11"]


def test_what_the_model_invents_where_there_is_no_text_is_dropped(fake):
    fake.scores = {10: -0.3, 11: -0.2, 12: -0.25}  # nothing the first line is read as is credible
    assert OcrEngine().read_lines([(_crop(10), False), (_crop(30), False)]) == ["", "字30字7"]


def test_reading_once_neither_reads_again_nor_drops(fake):
    """For the game's furigana: tiny, and already read twice and compared."""
    fake.scores = {10: -0.3, 7: -0.3}
    engine = OcrEngine()
    assert engine.read_lines_once([(_crop(10), False), (_crop(2), False)]) == ["字10字7", ""]
    assert engine._model.batches == [2]


def test_nothing_to_read_does_not_load_the_model(fake):
    assert OcrEngine().read_lines([(_crop(1), False)]) == [""]
    assert OcrEngine().read_lines([]) == []
    assert fake.made == []


def test_batches_are_bounded(fake):
    engine = OcrEngine()
    engine.read_lines([(_crop(10), False)] * BATCH_PIECES)
    assert engine._model.batches == [BATCH_PIECES, BATCH_PIECES]


def test_uses_the_graphics_card_and_says_so(fake):
    engine = OcrEngine()
    engine.warm_up()
    assert fake.made == [True] and engine.device == "the graphics card (DirectML)"


def test_graphics_card_can_be_turned_off(fake):
    engine = OcrEngine(use_gpu=False)
    engine.warm_up()
    assert fake.made == [False] and engine.device == "CPU"


def test_graphics_card_that_cannot_load_the_model_falls_back(fake):
    fake.load_error = "DirectML device removed"
    engine = OcrEngine()
    engine.warm_up()
    assert fake.made == [True, False] and engine.device == "CPU"


def test_errors_on_the_cpu_are_not_hidden(fake, monkeypatch):
    class Broken(FakeReader):
        def __init__(self, folder, use_gpu=True):
            raise RuntimeError("broken file")

    monkeypatch.setattr("kanjilens.reader_onnx.OnnxReader", Broken)
    with pytest.raises(RuntimeError, match="broken file"):
        OcrEngine(use_gpu=False).warm_up()


def test_read_errors_on_the_cpu_are_not_hidden(fake):
    engine = OcrEngine(use_gpu=False)
    engine.warm_up()
    engine._model.encode = lambda images: (_ for _ in ()).throw(RuntimeError("bad input"))
    with pytest.raises(RuntimeError, match="bad input"):
        engine.read_lines([(_crop(10), False)])


def test_a_decoder_error_is_not_taken_for_the_graphics_card(fake):
    engine = OcrEngine()
    engine.warm_up()
    engine._model.decode_scored = lambda hidden: (_ for _ in ()).throw(ValueError("beam search bug"))
    with pytest.raises(ValueError, match="beam search bug"):
        engine.read_lines([(_crop(10), False)])
    assert engine._model.on_gpu  # still on the card


def test_a_graphics_card_failing_while_reading_continues_on_the_cpu(fake):
    fake.gpu_error = "887A0005 device removed"
    engine = OcrEngine()
    assert engine.read_lines([(_crop(10), False)]) == ["字10字7"]
    assert engine.device == "CPU"
    fake.gpu_error = None


def test_not_downloaded_yet(fake, monkeypatch):
    monkeypatch.setattr(ocr.cat_download, "is_installed", lambda model: False)
    engine = OcrEngine()
    assert not engine.is_cached()
    with pytest.raises(OcrUnavailable, match="isn't downloaded"):
        engine.warm_up(download=False)
    installed = []
    monkeypatch.setattr(ocr, "install", lambda: installed.append(1))
    engine.warm_up()
    assert installed == [1] and engine.loaded


def test_tracker_reads_new_lines_in_one_call_and_caches_them():
    boxes = [Box(100, 100, 700, 150), Box(100, 300, 700, 350)]
    detector = types.SimpleNamespace(detect=lambda image: list(boxes))
    calls = []

    def read_lines(crops):
        calls.append(len(crops))
        return [f"勇者{i}" for i in range(len(crops))]

    tracker = SceneTracker(detector, lambda crop, vertical: "", read_lines=read_lines)
    frame = Image.new("RGB", (1280, 720), "white")
    assert tracker.update(frame) is None
    scene = tracker.update(frame)
    assert [line.text for line in scene.lines] == ["勇者0", "勇者1"]
    tracker.update(frame)
    assert calls == [2] and tracker.ocr_calls == 2

