"""reader_onnx: the pictures it takes, the text it gives, and where it runs (with a fake ONNX Runtime)."""

import types

import numpy as np
import pytest
from PIL import Image

from kanjilens.reader_beam import END
from kanjilens.reader_onnx import (
    CPU,
    DML,
    FILES,
    OnnxReader,
    is_complete,
    pixels,
    post_process,
)

VOCAB = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "猫", "が", "!"]


def test_pictures_become_what_the_encoder_takes():
    out = pixels([Image.new("RGB", (40, 10), "white"), Image.new("RGB", (5, 50), (255, 0, 0))])
    assert out.shape == (2, 3, 224, 224) and out.dtype == np.float32
    assert np.allclose(out[0], 1.0)  # white
    assert np.allclose(out[1][0], out[1][1])  # read in grey
    assert out.min() >= -1.0


@pytest.mark.parametrize(("raw", "text"), [
    ("猫 が いる", "猫がいる"), ("え…", "え．．．"), ("ま・・・", "ま．．．"), ("HP12", "ＨＰ１２"),
])
def test_text_is_tidied_as_manga_ocr_does(raw, text):
    assert post_process(raw) == text


class FakeSession:
    def __init__(self, name, providers):
        self.name, self.providers = name, providers

    def get_providers(self):
        return list(self.providers)

    def run(self, _outputs, feed):
        if self.name == "encoder_model.onnx":
            return [np.zeros((len(feed["pixel_values"]), 197, 768), dtype=np.float32)]
        if self.name == "decoder_cross.onnx":
            rows = len(feed["encoder_hidden"])
            return [np.zeros((rows, 12, 197, 64), dtype=np.float32)] * 4
        script = [5, 6, 7, END]  # 猫が! then the end, whatever the picture
        rows, position = len(feed["token"]), int(feed["position"])
        logp = np.full((rows, len(VOCAB)), np.log(1e-6), dtype=np.float32)
        logp[:, script[min(position, len(script) - 1)]] = 0.0
        past = feed["pk0"]
        present = np.concatenate([past, np.zeros((rows, 12, 1, 64), dtype=np.float32)], axis=2)
        return [logp, present, present, present, present]


class FakeRuntime:
    def __init__(self, providers=(DML, CPU), broken_gpu=False):
        self.providers, self.broken_gpu, self.sessions = list(providers), broken_gpu, []

    def get_available_providers(self):
        return self.providers

    ExecutionMode = types.SimpleNamespace(ORT_SEQUENTIAL="sequential")

    class SessionOptions:
        def add_session_config_entry(self, key, value):
            pass

    def InferenceSession(self, path, options, providers, provider_options=None):
        given = [p for p in providers if not (self.broken_gpu and p == DML)]
        session = FakeSession(path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1], given)
        session.provider_options = provider_options
        self.sessions.append(session)
        return session


@pytest.fixture
def folder(tmp_path):
    for name in FILES:
        (tmp_path / name).write_text("\n".join(VOCAB) if name == "vocab.txt" else "model", encoding="utf-8")
    return tmp_path


def test_reads_several_pictures_at_once(folder):
    reader = OnnxReader(folder, runtime=FakeRuntime())
    assert reader.recognize([Image.new("RGB", (30, 10))] * 3) == ["猫が！"] * 3


def test_reads_with_how_sure_it_is(folder):
    reader = OnnxReader(folder, runtime=FakeRuntime())
    readings = reader.decode_scored(reader.encode([Image.new("RGB", (30, 10))] * 2))
    assert [(r.text, r.score) for r in readings] == [("猫が！", 0.0)] * 2


def test_the_encoder_goes_to_the_graphics_card_the_decoder_stays_on_the_cpu(folder):
    runtime = FakeRuntime()
    reader = OnnxReader(folder, runtime=runtime)
    assert reader.on_gpu and reader.device == "the graphics card (DirectML)"
    providers = {s.name: s.providers for s in runtime.sessions}
    assert providers == {"encoder_model.onnx": [DML, CPU], "decoder_cross.onnx": [CPU], "decoder_step.onnx": [CPU]}
    reader.use_cpu()
    assert not reader.on_gpu and reader.device == "CPU" and reader.encoder.providers == [CPU]


@pytest.mark.parametrize(("runtime", "use_gpu"), [(FakeRuntime(providers=(CPU,)), True),
                                                  (FakeRuntime(), False),
                                                  (FakeRuntime(broken_gpu=True), True)])
def test_on_the_cpu_without_directml_when_turned_off_or_when_it_refuses(folder, runtime, use_gpu):
    assert OnnxReader(folder, use_gpu=use_gpu, runtime=runtime).device == "CPU"


def test_a_complete_download(folder):
    assert is_complete(folder)
    (folder / "decoder_step.onnx").unlink()
    assert not is_complete(folder)


def test_argos_reads_a_text_sentence_by_sentence(monkeypatch, tmp_path):
    from kanjilens import argos

    seen = []
    translator = argos.ArgosTranslator(tmp_path)
    monkeypatch.setattr(translator, "_sentence", lambda text: seen.append(text) or f"<{text}>")
    assert translator.translate("猫だ。犬だ！") == "<猫だ。> <犬だ！>" and seen == ["猫だ。", "犬だ！"]
