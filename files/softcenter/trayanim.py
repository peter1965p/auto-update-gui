"""Dreht im Tray das Zahnrad samt Pfeilen, solange geladen oder installiert wird. Die Kachel steht still."""
from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QIcon, QPainter, QPainterPath, QPixmap

GROESSE, SCHRITT, TAKT_MS = 64, 20, 90


def bilder(icon):
    basis = icon.pixmap(GROESSE, GROESSE)
    s = basis.width()
    mitte, radius = s / 2, s * 0.45
    ergebnis = []
    for winkel in range(0, 360, SCHRITT):
        bild = QPixmap(basis)
        bild.setDevicePixelRatio(basis.devicePixelRatio())
        p = QPainter(bild)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = basis.devicePixelRatio()
        p.scale(1 / r, 1 / r)
        kreis = QPainterPath()
        kreis.addEllipse(QRectF(mitte - radius, mitte - radius, 2 * radius, 2 * radius))
        p.setClipPath(kreis)
        p.translate(mitte, mitte)
        p.rotate(winkel)
        p.translate(-mitte, -mitte)
        quelle = QPixmap(basis)
        quelle.setDevicePixelRatio(1)
        p.drawPixmap(0, 0, quelle)
        p.end()
        ergebnis.append(QIcon(bild))
    return ergebnis


class TrayAnimation:
    def __init__(self, tray, icon, danach, parent=None):
        """danach() stellt das ruhende Symbol (mit Zähler) wieder her."""
        self.tray, self.icon, self.danach = tray, icon, danach
        self.nummer, self.rahmen = 0, []
        self.uhr = QTimer(parent)
        self.uhr.timeout.connect(self.weiter)

    @property
    def aktiv(self):
        return self.uhr.isActive()

    def setzen(self, an):
        if an == self.aktiv:
            return
        if an:
            self.rahmen = self.rahmen or bilder(self.icon)
            self.nummer = 0
            self.uhr.start(TAKT_MS)
            self.tray.setToolTip("Visual Death SysUpdate – lädt und installiert …")
        else:
            self.uhr.stop()
            self.danach()

    def weiter(self):
        self.nummer = (self.nummer + 1) % len(self.rahmen)
        self.tray.setIcon(self.rahmen[self.nummer])
