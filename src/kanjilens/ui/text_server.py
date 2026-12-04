"""The lines read in the game, sent over a websocket to other apps: texthooker pages, Yomitan's search page.

Like Textractor's websocket extension and owocr: each line is one text message, to every client connected.
Only this computer can connect (localhost), and only when turned on in Settings.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QAbstractSocket, QHostAddress
from PySide6.QtWebSockets import QWebSocket, QWebSocketServer

log = logging.getLogger(__name__)

NAME = "KanjiLens"
MAX_INCOMING = 4096  # bytes: nothing is read from the clients, so nothing big is let in


class TextServer(QObject):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server = QWebSocketServer(NAME, QWebSocketServer.SslMode.NonSecureMode, self)
        self._server.newConnection.connect(self._on_connection)
        self._clients: list[QWebSocket] = []
        self.error = ""

    @property
    def listening(self) -> bool:
        return self._server.isListening()

    @property
    def clients(self) -> int:
        return len(self._clients)

    def address(self) -> QHostAddress:
        return self._server.serverAddress()

    def start(self, port: int) -> bool:
        """Listens on ``port`` of this computer; False (and ``error`` says why) if it can't, e.g. in use."""
        self.stop()
        try:
            listening = self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), port)
        except (OverflowError, TypeError) as exc:  # a port Settings would never give
            self.error = f"port {port} can't be used ({exc})"
            return False
        if listening:
            self.error = ""
            log.info("sending the lines read to ws://localhost:%d", port)
            return True
        in_use = self._server.error() == QAbstractSocket.SocketError.AddressInUseError
        self.error = f"port {port} is in use by another program" if in_use else self._server.errorString()
        log.warning("could not send the lines read: %s", self.error)
        return False

    def stop(self) -> None:
        clients, self._clients = self._clients, []
        for client in clients:
            client.disconnected.disconnect()
            client.close()
            client.deleteLater()
        if self._server.isListening():
            self._server.close()

    def send(self, text: str) -> None:
        for client in self._clients:
            client.sendTextMessage(text)

    def _on_connection(self) -> None:
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            client.setMaxAllowedIncomingMessageSize(MAX_INCOMING)
            client.disconnected.connect(lambda c=client: self._on_gone(c))
            self._clients.append(client)

    def _on_gone(self, client: QWebSocket) -> None:
        if client in self._clients:
            self._clients.remove(client)
        client.deleteLater()
