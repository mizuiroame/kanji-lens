"""0.9: the text detector on the graphics card (DirectML), with the CPU to fall back on."""

import types

import numpy as np
import pytest
from PIL import Image

from kanjilens.reader_onnx import CPU, DML
from kanjilens.scene.detect import Box, TextDetector

from .test_reader_onnx import FakeRuntime, FakeSession

IMAGE = Image.new("RGB", (200, 100))
LINE = np.array([[[10, 10], [150, 10], [150, 40], [10, 40]]], dtype=np.float32)


class FakeDB:
    """rapidocr's DB detector: its ONNX session is ``infer.session``."""

    gpu_breaks = False

    def __init__(self):
        self.infer = types.SimpleNamespace(session=FakeSession("det.onnx", [CPU]))

    def __call__(self, bgr):
        if bgr.shape[1] < 5:
            raise ValueError("image too small")  # rapidocr's own errors, on any device
        if FakeDB.gpu_breaks and DML in self.infer.session.get_providers():
            raise RuntimeError("DirectML: the device was removed")
        return LINE, 0.01


def detector(use_gpu=True, runtime=None):
    FakeDB.gpu_breaks = False
    runtime = runtime or FakeRuntime()
    return TextDetector(use_gpu=use_gpu, runtime=runtime, make_db=lambda: (FakeDB(), "det.onnx")), runtime


def test_it_runs_on_the_graphics_card_when_there_is_directml():
    d, runtime = detector()
    assert d.detect(IMAGE) == [Box(10, 10, 150, 40)]
    assert d.on_gpu and runtime.sessions[-1].get_providers() == [DML, CPU]


def test_on_the_cpu_without_directml_or_when_turned_off():
    d, runtime = detector(runtime=FakeRuntime(providers=(CPU,)))
    d.detect(IMAGE)
    assert not d.on_gpu and runtime.sessions == []  # rapidocr's own CPU session is kept
    d, runtime = detector(use_gpu=False)
    d.detect(IMAGE)
    assert not d.on_gpu and runtime.sessions == []


def test_a_card_that_refuses_directml_leaves_it_on_the_cpu():
    d, _ = detector(runtime=FakeRuntime(broken_gpu=True))
    d.detect(IMAGE)
    assert not d.on_gpu


def test_a_graphics_card_failing_in_the_middle_goes_on_with_the_cpu(caplog):
    d, runtime = detector()
    d.detect(IMAGE)
    FakeDB.gpu_breaks = True  # e.g. the game took the card, or a driver reset
    assert d.detect(IMAGE) == [Box(10, 10, 150, 40)]  # this frame too
    assert not d.on_gpu and runtime.sessions[-1].get_providers() == [CPU]
    assert "CPU" in caplog.text


def test_an_error_that_is_not_the_cards_keeps_the_card():
    d, _ = detector()
    d.detect(IMAGE)
    with pytest.raises(ValueError, match="too small"):  # said, not hidden
        d.detect(Image.new("RGB", (2, 2)))
    assert d.on_gpu and DML in d._model.infer.session.get_providers()


def test_warming_up_tries_it_once_so_a_failing_card_is_known_before_the_game():
    d, _ = detector()
    FakeDB.gpu_breaks = True
    d.warm_up()
    assert not d.on_gpu
