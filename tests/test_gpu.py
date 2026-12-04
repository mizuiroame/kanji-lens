"""Which graphics card DirectML uses, and saying it."""

from kanjilens import gpu, reader_onnx
from kanjilens.gpu import Adapter

from .test_reader_onnx import CPU, DML, FakeRuntime

LAPTOP = (Adapter(0, "Intel(R) UHD Graphics", 128), Adapter(1, "NVIDIA GeForce RTX 5050 Laptop GPU", 8000),
          Adapter(2, "Microsoft Basic Render Driver", 0, software=True))


def test_the_card_with_its_own_memory_is_chosen_over_the_built_in_one():
    assert gpu.best(LAPTOP).index == 1
    assert gpu.best(LAPTOP[2:]) is None and gpu.best(()) is None


def test_directml_is_told_which_card(monkeypatch, tmp_path):
    monkeypatch.setattr(gpu, "adapters", lambda: LAPTOP)
    runtime = FakeRuntime()
    session = reader_onnx.make_session(runtime, tmp_path / "m.onnx", [DML, CPU])
    assert session.provider_options == [{"device_id": "1"}, {}]
    cpu_only = reader_onnx.make_session(runtime, tmp_path / "m.onnx", [CPU])
    assert cpu_only.provider_options is None


def test_the_card_is_named(monkeypatch):
    monkeypatch.setattr(gpu, "adapters", lambda: LAPTOP)
    assert gpu.card_name() == "NVIDIA GeForce RTX 5050 Laptop GPU"
    monkeypatch.setattr(gpu, "adapters", lambda: ())
    assert gpu.card_name() == "the graphics card"
