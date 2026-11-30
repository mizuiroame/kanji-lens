"""OcrEngine: batching, GPU use and falling back to the CPU (with a fake model)."""

import sys
import types

import pytest
from PIL import Image

from kanjilens.ocr import BATCH_PIECES, OcrEngine
from kanjilens.scene.detect import Box
from kanjilens.scene.tracker import SceneTracker


class _Tensor:
    def __init__(self, items):
        self.items = items

    @property
    def pixel_values(self):
        return self

    def to(self, *_):
        return self

    def cpu(self):
        return self


class _Net:
    """Reads each image as its width; fails on the GPU while ``gpu_error`` is set."""

    def __init__(self, device, gpu_error=None):
        self.device = types.SimpleNamespace(type=device)
        self.gpu_error = gpu_error
        self.batches = []

    def generate(self, pixels, max_length):
        if self.device.type == "cuda" and self.gpu_error:
            raise RuntimeError(self.gpu_error)
        self.batches.append(len(pixels.items))
        return pixels

    def cpu(self):
        raise RuntimeError("CUDA error: device lost")  # sticky driver error


class _Model:
    def __init__(self, device="cpu", gpu_error=None):
        self.model = _Net(device, gpu_error)
        self.processor = lambda images, return_tensors: _Tensor([i.width for i in images])
        self.tokenizer = types.SimpleNamespace(batch_decode=lambda t, skip_special_tokens: [f"<{w} >" for w in t.items])


@pytest.fixture
def fake_libs(monkeypatch):
    """Stand-ins for manga_ocr and torch; returns how MangaOcr was created."""
    created = []
    libs = types.SimpleNamespace(created=created, device="cpu", load_error=None, gpu_error=None, freed=[])

    def factory(force_cpu=False):
        created.append(force_cpu)
        if libs.load_error and not force_cpu:
            raise RuntimeError(libs.load_error)
        return _Model("cpu" if force_cpu else libs.device, libs.gpu_error)

    package, module = types.ModuleType("manga_ocr"), types.ModuleType("manga_ocr.ocr")
    package.MangaOcr, module.post_process = factory, lambda text: text
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(get_device_name=lambda: "Fake RTX", empty_cache=lambda: libs.freed.append(1))
    for name, mod in (("manga_ocr", package), ("manga_ocr.ocr", module), ("torch", torch)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr("kanjilens.scene.lines.line_pieces", lambda crop, vertical: [crop, crop.resize((7, 7))])
    return libs


def _crop(width):
    return Image.new("RGB", (width, 20), "white")


def test_lines_are_read_together_and_kept_apart(fake_libs):
    engine = OcrEngine()
    assert engine.read_lines([(_crop(10), False), (_crop(2), False), (_crop(30), True)]) == ["<10><7>", "", "<30><7>"]
    assert engine._model.model.batches == [4]
    assert engine.read_line(_crop(12)) == "<12><7>"


def test_nothing_to_read_does_not_load_the_model(fake_libs):
    assert OcrEngine().read_lines([(_crop(1), False)]) == [""]
    assert OcrEngine().read_lines([]) == []
    assert fake_libs.created == []


def test_batches_are_bounded(fake_libs):
    engine = OcrEngine()
    engine.read_lines([(_crop(10), False)] * BATCH_PIECES)
    assert engine._model.model.batches == [BATCH_PIECES, BATCH_PIECES]


def test_uses_the_gpu_and_names_it(fake_libs):
    fake_libs.device = "cuda"
    engine = OcrEngine()
    engine.warm_up()
    assert fake_libs.created == [False] and engine.device == "Fake RTX"


def test_gpu_can_be_turned_off(fake_libs):
    fake_libs.device = "cuda"
    engine = OcrEngine(use_gpu=False)
    engine.warm_up()
    assert fake_libs.created == [True] and engine.device == "CPU"


def test_gpu_that_cannot_load_the_model_falls_back(fake_libs):
    fake_libs.load_error = "CUDA out of memory"
    engine = OcrEngine()
    engine.warm_up()
    assert fake_libs.created == [False, True] and engine.device == "CPU"


def test_other_load_errors_are_not_hidden(fake_libs):
    fake_libs.load_error = "no internet"
    with pytest.raises(RuntimeError, match="no internet"):
        OcrEngine().warm_up()


def test_running_out_of_video_memory_continues_on_the_cpu(fake_libs):
    fake_libs.device, fake_libs.gpu_error = "cuda", "CUDA out of memory. Tried to allocate 2 GiB"
    engine = OcrEngine()
    assert engine.read_line(_crop(10)) == "<10><7>"
    assert engine.device == "CPU" and fake_libs.freed and engine.loaded


def test_video_memory_that_cannot_be_released_is_not_fatal(fake_libs):
    def lost():
        raise RuntimeError("CUDA error: device lost")

    fake_libs.device, fake_libs.gpu_error = "cuda", "CUDA error: device lost"
    sys.modules["torch"].cuda.empty_cache = lost
    assert OcrEngine().read_line(_crop(10)) == "<10><7>"


def test_other_read_errors_are_not_hidden(fake_libs):
    fake_libs.device, fake_libs.gpu_error = "cuda", "bad shape"
    with pytest.raises(RuntimeError, match="bad shape"):
        OcrEngine().read_line(_crop(10))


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
