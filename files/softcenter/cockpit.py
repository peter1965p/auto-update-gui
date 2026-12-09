"""Bausteine des Cockpit-Looks (Version 6): Kennzahl-Kacheln, Schritt-Chips und der pulsierende Statuspunkt.

Alle Seiten benutzen dasselbe Gerüst: Kopf mit Status-Chip, eine Reihe Kacheln, darunter Karten, unten die
Hauptaktion. So sieht es von vorne bis innen gleich aus."""
import math
import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .common import make_label, repolish, set_state

# Farbe des Punktes je Zustand: (dunkel, hell) – dazwischen pulsiert er
PUNKT = {"on": ((10, 70, 12), (57, 255, 20)), "run": ((10, 70, 12), (57, 255, 20)),
         "warn": ((90, 76, 8), (255, 210, 31)), "err": ((90, 14, 10), (255, 59, 48))}
TAKT = 1.4          # Sekunden pro Puls


def punkt_farbe(state, jetzt=None):
    """Hex-Farbe des Statuspunkts für diesen Zeitpunkt (None, wenn der Zustand nicht pulsiert)."""
    if state not in PUNKT:
        return None
    lo, hi = PUNKT[state]
    w = (math.sin((time.monotonic() if jetzt is None else jetzt) * 2 * math.pi / TAKT) + 1) / 2
    return "#%02x%02x%02x" % tuple(round(a + (b - a) * w) for a, b in zip(lo, hi))


class Kachel(QFrame):
    """Große Zahl in Monospace mit kleiner Beschriftung. tone: ok, warn, err, info, accent oder None."""

    def __init__(self, text="", wert="–", tone=None):
        super().__init__()
        self.setObjectName("kachel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        self.zahl = make_label(wert, "kachelZahl")
        self.text = make_label(text, "kachelText", True)
        lay.addWidget(self.zahl)
        lay.addWidget(self.text)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set(wert, text, tone)

    def set(self, wert=None, text=None, tone=None):
        if wert is not None:
            self.zahl.setText(str(wert))
        if text is not None:
            self.text.setText(text)
        self.zahl.setProperty("tone", tone or "")
        repolish(self.zahl)


class KachelReihe(QWidget):
    """Eine Zeile gleich breiter Kacheln: KachelReihe([("Updates", "24", "accent"), ...])."""

    def __init__(self, kacheln):
        super().__init__()
        self.setObjectName("content")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self.kacheln = []
        for text, wert, tone in kacheln:
            k = Kachel(text, wert, tone)
            lay.addWidget(k, 1)
            self.kacheln.append(k)

    def __getitem__(self, i):
        return self.kacheln[i]


class SchrittChip(QFrame):
    """Ein Schritt eines Ablaufs: Rund-Zeichen, Titel und eine Zeile Zustand. state: idle, active, done, failed, off."""

    def __init__(self, nummer, titel, unter=""):
        super().__init__()
        self.setObjectName("schritt")
        self.nummer = str(nummer)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 14, 8)
        lay.setSpacing(10)
        self.badge = make_label(self.nummer, "badge")
        self.badge.setFixedSize(28, 28)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.badge)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.titel = make_label(titel, "rowTitle")
        self.unter = make_label(unter, "desc")
        col.addWidget(self.titel)
        col.addWidget(self.unter)
        lay.addLayout(col, 1)
        self.set("idle", unter)

    def set(self, state, unter=None):
        glyph = {"done": "✓", "failed": "✕", "off": "–", "active": "●"}.get(state, self.nummer)
        self.badge.setText(glyph)
        set_state(self.badge, state)
        if unter is not None:
            self.unter.setText(unter)
        self.setProperty("state", state)
        repolish(self)


class Schrittleiste(QWidget):
    """Waagerechte Reihe von SchrittChips."""

    def __init__(self, schritte):
        super().__init__()
        self.setObjectName("content")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.chips = {}
        for i, (key, titel, unter) in enumerate(schritte, 1):
            c = SchrittChip(i, titel, unter)
            lay.addWidget(c, 1)
            self.chips[key] = c

