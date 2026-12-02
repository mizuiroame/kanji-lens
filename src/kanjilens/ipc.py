"""Single-instance IPC so ``kanjilens capture`` can trigger the running app."""

from __future__ import annotations

import getpass
import os
import re

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

COMMANDS = {"capture", "show", "region", "live", "hover", "panel"}
CONNECT_TIMEOUT_MS = 500
MAX_BUFFER = 256
ACK_TIMEOUT_MS = 1500
NAME_OVERRIDE = "KANJILENS_IPC_NAME"  # tests / multiple profiles


def server_name() -> str:
    override = os.environ.get(NAME_OVERRIDE)
    if override:
        return override
    try:
        user = getpass.getuser()
    except (KeyError, OSError):  # containers without a passwd entry
        user = str(os.getuid()) if hasattr(os, "getuid") else "user"
    return "kanjilens-" + re.sub(r"[^A-Za-z0-9_]", "_", user)


def _connect() -> QLocalSocket | None:
    socket = QLocalSocket()
    socket.connectToServer(server_name())
    return socket if socket.waitForConnected(CONNECT_TIMEOUT_MS) else None


def send(command: str) -> bool:
    """Send a command to a running instance. Returns False if none is running."""
    if command not in COMMANDS:
        raise ValueError(f"unknown command {command!r}")
    socket = _connect()
    if socket is None:
        return False
    socket.write(command.encode("ascii") + b"\n")
    socket.flush()
    socket.waitForBytesWritten(CONNECT_TIMEOUT_MS)
    # Let the server hang up once it has read the command: on Windows, closing
    # a named pipe before the server reads it discards the data.
    if not socket.waitForDisconnected(ACK_TIMEOUT_MS):
        socket.disconnectFromServer()
    return True


class CommandServer(QObject):
    command = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # owner only
        self._server.newConnection.connect(self._on_connection)
        self._buffers: dict[QLocalSocket, bytes] = {}

    def listen(self) -> bool:
        # Never take over a live instance's name. (Checked first: Windows named
        # pipes would happily let a second server listen on the same name.)
        live = _connect()
        if live is not None:
            live.disconnectFromServer()
            return False
        if self._server.listen(server_name()):
            return True
        # Nobody answered, so the Unix socket file is stale after a crash.
        QLocalServer.removeServer(server_name())
        return self._server.listen(server_name())

    def _on_connection(self) -> None:
        socket = self._server.nextPendingConnection()
        if socket is None:
            return
        self._buffers[socket] = b""
        socket.readyRead.connect(lambda s=socket: self._read(s))
        socket.disconnected.connect(lambda s=socket: self._drop(s))
        # Clients write and hang up immediately; data that arrived before we
        # accepted the connection won't trigger readyRead again.
        if socket.bytesAvailable():
            self._read(socket)
        if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            self._drop(socket)

    def _drop(self, socket: QLocalSocket) -> None:
        self._buffers.pop(socket, None)
        socket.deleteLater()

    def _read(self, socket: QLocalSocket) -> None:
        data = self._buffers.get(socket, b"") + bytes(socket.readAll())
        *lines, rest = data.split(b"\n")
        self._buffers[socket] = rest[-MAX_BUFFER:]  # keep a partial command for the next packet
        for line in lines:
            cmd = line.decode("ascii", "ignore").strip()
            if cmd in COMMANDS:
                self.command.emit(cmd)
        if lines:
            socket.disconnectFromServer()  # acknowledges receipt to the client
