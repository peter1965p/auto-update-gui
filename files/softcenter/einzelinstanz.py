"""Nur eine laufende SysUpdate-Instanz: Ein zweiter Start (z. B. aus dem Cockpit) meldet sich bei der laufenden
und beendet sich, statt ein zweites Tray-Symbol anzulegen. Die laufende Instanz zeigt dann ihr Fenster."""
import os

from PyQt6.QtCore import QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

NAME = f"visualdeath-sysupdate-{os.getuid()}"


def an_laufende(befehl: bytes = b"show", name: str = NAME, warten_ms: int = 800) -> bool:
    """True, wenn eine Instanz lief und den Befehl bekommen hat."""
    s = QLocalSocket()
    s.connectToServer(name)
    if not s.waitForConnected(warten_ms):
        return False
    s.write(befehl)
    s.waitForBytesWritten(warten_ms)
    s.disconnectFromServer()
    return True


class Wache(QObject):
    """Lauscht auf Meldungen weiterer Starts; `bei_befehl(bytes)` wird in der Qt-Schleife aufgerufen."""

    def __init__(self, bei_befehl, name: str = NAME, parent=None):
        super().__init__(parent)
        self.bei_befehl = bei_befehl
        self.server = QLocalServer(self)
        QLocalServer.removeServer(name)   # Rest einer abgestürzten Instanz wegräumen
        self.ok = self.server.listen(name)
        self.server.newConnection.connect(self._neu)

    def _neu(self):
        while (c := self.server.nextPendingConnection()) is not None:
            c.readyRead.connect(lambda c=c: self._lesen(c))
            if c.bytesAvailable():
                self._lesen(c)

    def _lesen(self, c):
        daten = bytes(c.readAll()).strip()
        c.disconnectFromServer()
        if daten:
            self.bei_befehl(daten)
