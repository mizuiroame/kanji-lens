"""After 0.9: the lines read, sent over a websocket for texthooker pages and Yomitan (as Textractor and owocr do)."""

import pytest
from PySide6.QtCore import QCoreApplication, QDeadlineTimer, QUrl
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWebSockets import QWebSocket

from kanjilens.ui.text_server import TextServer

from .test_hover import TEXT, FakeTarget, qapp, settle, window  # noqa: F401 (fixtures)

PORT = 46677  # not the real 6677: a texthooker open on this computer would get the tests' lines


def _wait(condition, ms=3000):
    deadline = QDeadlineTimer(ms)
    while not condition() and not deadline.hasExpired():
        QCoreApplication.processEvents()
    return condition()


def _client(port=PORT):
    socket, got = QWebSocket(), []
    socket.textMessageReceived.connect(got.append)
    socket.open(QUrl(f"ws://localhost:{port}"))
    assert _wait(lambda: socket.isValid())
    return socket, got


@pytest.fixture
def server(qapp):  # noqa: F811
    s = TextServer()
    yield s
    s.stop()


def test_each_line_goes_to_every_page_connected(server):
    assert server.start(PORT)
    (a, got_a), (_b, got_b) = _client(), _client()  # _b kept: a socket let go is closed
    assert _wait(lambda: server.clients == 2)
    server.send("記憶を失ったあなたが、")
    assert _wait(lambda: got_a and got_b)
    assert got_a == got_b == ["記憶を失ったあなたが、"]
    a.close()
    assert _wait(lambda: server.clients == 1)


def test_only_this_computer_can_connect(server):
    assert server.start(PORT)
    assert server.address() == QHostAddress(QHostAddress.SpecialAddress.LocalHost)


def test_a_port_in_use_is_said_not_raised(server):
    other = TextServer()
    assert other.start(PORT)
    try:
        assert not server.start(PORT)
        assert "in use" in server.error
    finally:
        other.stop()


def test_stopping_closes_the_pages(server):
    server.start(PORT)
    socket, _ = _client()
    server.stop()
    assert _wait(lambda: not socket.isValid()) and server.clients == 0


def test_the_lines_read_in_the_game_are_sent_once_typed_out(window):  # noqa: F811
    sent = []
    window.progress.lineRead.connect(sent.append)
    window.hover.start(FakeTarget())
    settle(window, scans=3)
    window.progress.flush()  # as when the line has stayed a moment
    assert sent == [TEXT]


def test_turned_on_in_settings_it_listens_and_off_it_stops(window):  # noqa: F811
    try:
        window.apply_settings(window.ctx.settings.with_changes(websocket=True, websocket_port=PORT))
        assert window.text_server.listening
        _socket, got = _client()
        window.progress.lineRead.emit("映画を見た。")
        assert _wait(lambda: got) and got == ["映画を見た。"]
        window.apply_settings(window.ctx.settings.with_changes(websocket=False))
        assert not window.text_server.listening
    finally:
        window.text_server.stop()


def test_a_port_in_use_is_said_after_saving(window, server):  # noqa: F811
    server.start(PORT)
    try:
        window.apply_settings(window.ctx.settings.with_changes(websocket=True, websocket_port=PORT))
        message = window.statusBar().currentMessage()
        assert "Settings saved" in message and "in use" in message
    finally:
        window.text_server.stop()


def test_a_port_written_wrong_by_hand_is_not_a_crash(tmp_path):
    import json

    from kanjilens import config

    path = tmp_path / "settings.json"
    for wrong in (70000, "6677x", 1.5e9):
        path.write_text(json.dumps({"websocket": True, "websocket_port": wrong}), encoding="utf-8")
        assert config.load(path).websocket_port == config.Settings.websocket_port
