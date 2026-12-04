import os
import sys

import pytest

from kanjilens.hotkey import ChordState, parse_combo


def test_parse_combo():
    chord = parse_combo("<ctrl>+<alt>+k")
    assert chord.key == ord("K") and set(chord.modifiers) == {0x11, 0x12}
    assert parse_combo("<shift>+<f5>").key == 0x74
    with pytest.raises(ValueError):
        parse_combo("<ctrl>+<alt>")
    with pytest.raises(ValueError):
        parse_combo("<ctrl>+<weird>")


def test_chord_fires_once_per_press():
    state = ChordState(parse_combo("<ctrl>+<alt>+k"))
    held: set[int] = set()
    press = lambda: state.update(lambda vk: vk in held)  # noqa: E731
    assert not press()
    held |= {0x11, 0x12}
    assert not press()  # modifiers only
    held.add(ord("K"))
    assert press()  # rising edge
    assert not press()  # still held: no repeat
    held.discard(ord("K"))
    assert not press()
    held.add(ord("K"))
    assert press()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows key-state polling")
def test_real_ctrl_alt_k_is_detected_on_windows():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import time

    from pynput import keyboard
    from PySide6.QtWidgets import QApplication

    from kanjilens.hotkey import GlobalHotkeys

    app = QApplication.instance() or QApplication([])
    fired = []
    hotkeys = GlobalHotkeys({"<ctrl>+<alt>+k": lambda: fired.append("k")})
    assert hotkeys.start()
    controller = keyboard.Controller()
    with controller.pressed(keyboard.Key.ctrl_l), controller.pressed(keyboard.Key.alt_l):
        controller.press("k")
        deadline = time.time() + 1
        while not fired and time.time() < deadline:
            app.processEvents()
            time.sleep(0.01)
        controller.release("k")
    hotkeys.stop()
    assert fired == ["k"]


def test_a_hotkey_held_while_it_is_bound_does_not_fire_until_pressed_again():
    from kanjilens.hotkey import ChordState, parse_combo

    held = {0x11, 0x12, ord("K")}
    state = ChordState(parse_combo("<ctrl>+<alt>+k"), held.__contains__)  # bound again while still held
    assert not state.update(held.__contains__)
    assert not state.update(set().__contains__)  # let go
    assert state.update(held.__contains__)  # pressed again: fires
