"""Saying what reads and translates on the graphics card, and on which, or on the CPU."""

from kanjilens import gpu, translate
from kanjilens.gpu import Adapter
from kanjilens.ui.device_status import describe

from .test_hover import qapp, window  # noqa: F401 (fixtures)

CARD = "NVIDIA GeForce RTX 5050 Laptop GPU (DirectML)"


def test_all_on_the_card():
    text, tip = describe(CARD, CARD, "NVIDIA GeForce RTX 5050 Laptop GPU (CUDA)")
    assert text == "Reading: NVIDIA GeForce RTX 5050 Laptop GPU · Translating: NVIDIA GeForce RTX 5050 Laptop GPU"
    assert "Finding text: " + CARD in tip and "Reading text: " + CARD in tip


def test_on_the_cpu_and_not_loaded_yet():
    text, _ = describe("CPU", "CPU", None)
    assert text == "Reading: CPU · Translating: not loaded yet"
    text, _ = describe(None, None, "CPU")
    assert text == "Reading: not loaded yet · Translating: CPU"


def test_finding_and_reading_on_different_devices_is_said():
    text, _ = describe(CARD, "CPU", "CPU")
    assert text.startswith("Reading: NVIDIA GeForce RTX 5050 Laptop GPU (finding text: CPU)")


def test_the_translator_says_its_device(monkeypatch):
    monkeypatch.setattr(gpu, "adapters", lambda: (Adapter(0, "Intel(R) UHD Graphics", 128),
                                                  Adapter(1, "NVIDIA GeForce RTX 5050 Laptop GPU", 8000)))

    class Cat:
        device = "cuda"

    monkeypatch.setattr(translate, "_cat", Cat())
    assert translate.device() == "NVIDIA GeForce RTX 5050 Laptop GPU (CUDA)"
    Cat.device = "cpu"
    assert translate.device() == "CPU"
    monkeypatch.setattr(translate, "_cat", None)
    monkeypatch.setattr(translate.cat_download, "installed", lambda: None)
    assert translate.device() == "CPU (Argos)"
    monkeypatch.setattr(translate.cat_download, "installed", lambda: "model")
    assert translate.device() is None  # installed, not loaded yet
    monkeypatch.setattr(translate, "_cat_broken", True)
    assert translate.device() == "CPU (Argos)"  # it could not run: Argos translates


def test_the_main_window_and_the_game_panel_tell_it(window):  # noqa: F811
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    assert window.device_label.text().startswith("Reading: ")
    assert window.panel.devices.text() == window.device_label.text()
