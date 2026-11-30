"""Fortschrittsanzeige im blauen Look: kleine Tux-Pinguine marschieren über den Balken."""
import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

BLAU_DUNKEL, BLAU, BLAU_HELL = "#273c57", "#476890", "#6885a7"      # Blau aus dem Päffgen-IT-Logo
ORANGE = "#f5a623"
ROT = "#e5534b"


def male_tux(p, x, boden, t, laeuft, groesse=1.0):
    """Ein Pinguin, dessen Füße auf Höhe boden stehen; t treibt das Watscheln an."""
    wippe = math.sin(t * 9) if laeuft else 0.0
    p.save()
    p.translate(x, boden)
    p.scale(groesse, groesse)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(ORANGE))                                   # Füße, abwechselnd angehoben
    for seite, heben in ((-1, max(0.0, wippe)), (1, max(0.0, -wippe))):
        p.drawEllipse(QPointF(seite * 5.0, -1.8 - heben * 2.5), 5.0, 2.4)
    p.rotate(wippe * 7)
    p.setPen(QPen(QColor(255, 255, 255, 210), 1.2))              # heller Rand: auch auf Dunkel sichtbar
    p.setBrush(QColor("#11141c"))
    koerper = QPainterPath()
    koerper.moveTo(0, -30)
    koerper.cubicTo(10, -30, 8, -20, 11, -13)
    koerper.cubicTo(14, -5, 8, -2, 0, -2)
    koerper.cubicTo(-8, -2, -14, -5, -11, -13)
    koerper.cubicTo(-8, -20, -10, -30, 0, -30)
    p.drawPath(koerper)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("white"))
    p.drawEllipse(QPointF(1.0, -10), 6.5, 7.5)                   # Bauch
    for dx in (-1.6, 4.2):                                       # Augen
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(dx, -23), 2.6, 3.2)
        p.setBrush(QColor("#11141c"))
        p.drawEllipse(QPointF(dx + 0.8, -22.6), 1.2, 1.5)
    schnabel = QPainterPath()
    schnabel.moveTo(-1.5, -19.5)
    schnabel.quadTo(3, -22, 9, -18.5)
    schnabel.quadTo(3, -15, -1.5, -19.5)
    p.setBrush(QColor(ORANGE))
    p.drawPath(schnabel)
    p.restore()


class TuxBar(QWidget):
    """Gleiche API wie QProgressBar: Bereich 0–0 bedeutet „Dauer unbekannt“."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(54)
        self.lo, self.hi, self.val, self.shown = 0, 0, 0, 0.0
        self.modus = "run"          # run, fertig, fehler
        self.t0 = time.monotonic()
        self.tm = QTimer(self)
        self.tm.setInterval(33)
        self.tm.timeout.connect(self.update)

    def setRange(self, lo, hi):
        self.lo, self.hi = lo, hi
        if hi <= lo:
            self.shown = 0.0
        self.update()

    def setValue(self, v):
        self.val = v
        self.update()

    def value(self):
        return self.val

    def set_mode(self, modus):
        self.modus = modus
        if modus == "run":
            self.tm.start()
        else:
            self.tm.stop()
        self.update()

    def showEvent(self, e):
        if self.modus == "run":
            self.tm.start()

    def hideEvent(self, e):
        self.tm.stop()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        t = time.monotonic() - self.t0
        spur = QRectF(1, h - 17, w - 2, 15)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(71, 104, 144, 60))
        p.drawRoundedRect(spur, 7.5, 7.5)
        unbekannt = self.hi <= self.lo and self.modus == "run"
        if unbekannt:
            anteil = (t / 6.0) % 1.0
            fuehrer = -10 + anteil * (w + 110)                       # läuft rechts hinaus und links wieder herein
            von, bis = max(spur.left(), fuehrer - 150), min(spur.right(), fuehrer)
        else:
            ziel = 0.0 if self.hi <= self.lo else min(1.0, max(0.0, (self.val - self.lo) / (self.hi - self.lo)))
            self.shown = ziel if self.modus != "run" else self.shown + (ziel - self.shown) * .12
            von, bis = spur.left(), spur.left() + self.shown * spur.width()
            fuehrer = min(w - 14, max(80, bis))
        if self.modus == "fehler":
            von, bis = spur.left(), spur.right()
        if bis - von > 1:
            verlauf = QLinearGradient(von, 0, bis, 0)
            verlauf.setColorAt(0, QColor(BLAU_DUNKEL if self.modus != "fehler" else ROT))
            verlauf.setColorAt(.6, QColor(BLAU if self.modus != "fehler" else ROT))
            verlauf.setColorAt(1, QColor(BLAU_HELL if self.modus != "fehler" else ROT))
            p.setBrush(verlauf)
            p.drawRoundedRect(QRectF(von, spur.top(), max(15.0, bis - von), spur.height()), 7.5, 7.5)
        if self.modus == "run":                                      # Punkte vor dem Anführer
            p.setBrush(QColor(ORANGE))
            for x in range(14, w - 6, 22):
                if x > fuehrer + 18:
                    p.drawEllipse(QPointF(x, spur.center().y()), 2.2, 2.2)
        if self.modus == "fertig":
            for i in range(3):
                male_tux(p, w - 18 - i * 30, spur.top() + 3, t, False)
        else:
            for i, groesse in enumerate((1.0, .86, .74)):
                male_tux(p, fuehrer - i * 29, spur.top() + 3, t + i * .23, self.modus == "run", groesse)
        p.end()
