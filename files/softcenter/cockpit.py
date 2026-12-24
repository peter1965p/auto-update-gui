"""Bausteine des Cockpit-Looks (Version 6): Kennzahl-Kacheln, Schritt-Chips und der pulsierende Statuspunkt.

Alle Seiten benutzen dasselbe Gerüst: Kopf mit Status-Chip, eine Reihe Kacheln, darunter Karten, unten die
Hauptaktion. So sieht es von vorne bis innen gleich aus."""
import math
import time

from PyQt6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

from .common import PunktBadge, make_label, repolish, set_state, theme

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
        self.setFixedHeight(94)      # alle Kacheln einer Reihe gleich hoch, auch wenn ein Text umbricht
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
        self.badge = PunktBadge(self.nummer)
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



def spendenknopf():
    """Der Kaffee-Knopf, auf jeder Seite gleich."""
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices
    from PyQt6.QtWidgets import QPushButton
    from .common import SPENDEN_URL
    b = QPushButton("☕  I need a Dollar or Coffee")
    b.setObjectName("spende")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setToolTip("Gefällt dir das Tool? Spendier einen Kaffee. Öffnet den Browser.")
    b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SPENDEN_URL)))
    b.setVisible(SPENDEN_URL.startswith("https://"))
    return b


class Seite(QWidget):
    """Gemeinsames Gerüst: eine Reihe Kacheln oben, der Inhalt in der Mitte (scrollt nicht), unten die Fußleiste
    mit dem Kaffee-Knopf links und den Aktionen rechts (die wichtigste zuletzt, in der Akzentfarbe)."""

    def __init__(self, kacheln=None):
        super().__init__()
        self.setObjectName("content")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 6)
        outer.setSpacing(14)
        self.kacheln = KachelReihe(kacheln) if kacheln else None
        if self.kacheln:
            outer.addWidget(self.kacheln)
        self.body = QVBoxLayout()
        self.body.setSpacing(14)
        outer.addLayout(self.body, 1)
        self.fuss = QHBoxLayout()
        self.fuss.setSpacing(8)
        self.fuss.addWidget(spendenknopf())
        self.fuss.addStretch()
        outer.addLayout(self.fuss)

    def aktion(self, text, fn, haupt=False, gefahr=False):
        """Knopf rechts in der Fußleiste. haupt = Hauptaktion (Akzentfarbe), gefahr = rot."""
        from PyQt6.QtWidgets import QPushButton
        b = QPushButton(text)
        if haupt:
            b.setObjectName("primary")
        elif gefahr:
            b.setObjectName("danger")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False: fn())
        self.fuss.addWidget(b)
        return b


def chip(text, an=False):
    """Umschaltbarer Chip als Knopf (QPushButton#chip, checkable)."""
    from PyQt6.QtWidgets import QPushButton
    b = QPushButton(text)
    b.setObjectName("chip")
    b.setCheckable(True)
    b.setChecked(an)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class FlowLayout(QLayout):
    """Ordnet Widgets nebeneinander an und bricht in die nächste Zeile um (für Antwort-Chips)."""

    def __init__(self, abstand=6):
        super().__init__()
        self._items = []
        self._abstand = abstand

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, breite):
        return self._lege(QRect(0, 0, breite, 0), nur_messen=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._lege(rect, nur_messen=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        gr = QSize()
        for it in self._items:
            gr = gr.expandedTo(it.minimumSize())
        return gr

    def _lege(self, rect, nur_messen):
        x, y, zeile = rect.x(), rect.y(), 0
        for it in self._items:
            b = it.sizeHint()
            if x + b.width() > rect.right() + 1 and zeile:
                x, y, zeile = rect.x(), y + zeile + self._abstand, 0
            if not nur_messen:
                it.setGeometry(QRect(QPoint(x, y), b))
            x += b.width() + self._abstand
            zeile = max(zeile, b.height())
        return y + zeile - rect.y()


STEELBLUE = "#4682B4"


class FortschrittsBalken(QWidget):
    """Schlichter Fortschrittsbalken in SteelBlue. Gleiche Schnittstelle wie der frühere PacBar (setRange, setValue, set_mode).
    Unbestimmt (Bereich 0 bis 0) läuft ein Streifen gleichmäßig von links nach rechts durch."""
    TEXTE = {"ready": "Bereit", "run": "", "clear": "Fertig", "over": "Fehler"}

    def __init__(self):
        super().__init__()
        self.setFixedHeight(18)
        self.lo, self.hi, self.val, self.shown, self.mode = 0, 100, 0, 0.0, "ready"
        self.farbe = None   # Füllfarbe im Lauf (Phase); None = SteelBlue
        # Abschnitte: je Schritt des Updates ein Stück der Spur in seiner Farbe (Snapshot, System, AUR, Programme)
        self.seg_farben, self.seg_ziel, self.seg_gezeigt, self.seg_aktuell, self.seg_unbestimmt = [], [], [], -1, False
        self.t0 = time.monotonic()
        self.tm = QTimer(self)
        self.tm.setInterval(33)
        self.tm.timeout.connect(self._tick)

    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        if mode == "run":
            self.shown = 0.0
        self.update()

    def setRange(self, lo, hi):
        self.lo, self.hi = lo, hi

    def setValue(self, v):
        self.val = v

    def set_segmente(self, farben, anteile, aktuell=-1, unbestimmt=False):
        """Balken in Abschnitten: farben/anteile je Schritt (Anteil 0..1 gefüllt), aktuell = laufender Abschnitt,
        unbestimmt = der laufende Abschnitt hat keinen Wert (gleichmäßiger Streifen). Leere Liste = ein einfacher Balken."""
        if farben != self.seg_farben:
            self.seg_gezeigt = [min(a, 1.0) for a in anteile]      # neue Aufteilung: ohne Anlauf zeichnen
        self.seg_farben, self.seg_ziel = list(farben), [max(0.0, min(1.0, a)) for a in anteile]
        self.seg_aktuell, self.seg_unbestimmt = aktuell, unbestimmt
        self.seg_gezeigt = (self.seg_gezeigt + [0.0] * len(farben))[:len(farben)]
        self.update()

    def set_farbe(self, farbe):
        if farbe != self.farbe:
            self.farbe = farbe
            self.update()

    def indeterminate(self):
        return self.hi <= self.lo

    def showEvent(self, e):
        self.tm.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.tm.stop()
        super().hideEvent(e)

    def _tick(self):
        if self.seg_farben:
            for i, ziel in enumerate(self.seg_ziel):
                if ziel < self.seg_gezeigt[i] - .3: self.seg_gezeigt[i] = ziel
                self.seg_gezeigt[i] += (ziel - self.seg_gezeigt[i]) * .15
                if abs(ziel - self.seg_gezeigt[i]) < .001: self.seg_gezeigt[i] = ziel
            if self.mode == "run": self.update()
            return
        ziel = 0.0 if self.indeterminate() else min(1.0, max(0.0, (self.val - self.lo) / (self.hi - self.lo)))
        if ziel < self.shown - .3:
            self.shown = ziel
        self.shown += (ziel - self.shown) * .15
        if abs(ziel - self.shown) < .001:
            self.shown = ziel
        if self.mode == "run":
            self.update()

    SPUR_HOEHE = 8
    TEXT_BREITE = 64

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = self.TEXTE[self.mode]
        if self.mode == "run" and self.seg_farben:
            text = f"{int(100 * sum(self.seg_gezeigt) / len(self.seg_farben))} %"
        elif self.mode == "run" and not self.indeterminate():
            text = f"{int(self.shown * 100)} %"
        gesamt_w, gesamt_h = self.width(), self.height()
        w = max(40, gesamt_w - self.TEXT_BREITE)
        h = self.SPUR_HOEHE
        y0 = (gesamt_h - h) / 2
        p.translate(0, y0)
        spur = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setPen(QPen(QColor(STEELBLUE).darker(160), 1))
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawRoundedRect(spur, h / 2, h / 2)
        if self.mode == "over":
            farbe = QColor("#ff3b30")
        elif self.mode == "clear":
            farbe = QColor(theme["ok"])      # Lauf fertig: ganze Leiste grün
        else:
            farbe = QColor(self.farbe or STEELBLUE)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(farbe)
        p.setClipPath(self._rund(spur))
        jetzt = time.monotonic() - self.t0
        if self.seg_farben and self.mode in ("run", "clear"):
            n, luecke = len(self.seg_farben), 3.0
            breite = (w - luecke * (n - 1)) / n
            for i, fb in enumerate(self.seg_farben):
                x0 = i * (breite + luecke)
                p.setBrush(QColor(fb))
                if self.mode == "clear":
                    p.drawRect(QRectF(x0, 0, breite, h))
                else:
                    if self.seg_gezeigt[i] > 0:
                        p.drawRect(QRectF(x0, 0, max(1.0, breite * self.seg_gezeigt[i]), h))
                    if i == self.seg_aktuell and self.seg_unbestimmt:      # Fortschritt unbekannt: Streifen läuft im Abschnitt weiter
                        sb, ph = breite * .35, (jetzt / 1.8) % 1.0
                        p.setClipRect(QRectF(x0, 0, breite, h))
                        p.setBrush(QColor(fb))      # gleiche Farbe wie der Abschnitt (AUR: das Violett aus dem Log), nur der Streifen bewegt sich
                        p.drawRoundedRect(QRectF(x0 - sb + ph * (breite + sb), 0, sb, h), h / 2, h / 2)
                        p.setClipPath(self._rund(spur)); p.setBrush(QColor(fb))
            p.setBrush(QColor(0, 0, 0, 150)); p.setPen(Qt.PenStyle.NoPen)     # Trennstriche zwischen den Abschnitten
            for i in range(1, n):
                p.drawRect(QRectF(i * breite + (i - 1) * luecke, 0, luecke, h))
            p.setBrush(farbe)
        elif self.mode in ("clear", "over"):
            p.drawRect(QRectF(0, 0, w, h))
        elif self.mode == "run":
            if self.indeterminate():
                # ein Streifen läuft immer in dieselbe Richtung durch die Spur, tritt rechts aus und links wieder ein
                breite = w * .28
                ph = (jetzt / 1.8) % 1.0
                x = -breite + ph * (w + breite)
                p.drawRoundedRect(QRectF(x, 0, breite, h), h / 2, h / 2)
            else:
                p.drawRect(QRectF(0, 0, max(h, w * self.shown), h))
        p.setClipping(False)
        p.translate(0, -y0)
        if text:
            f = p.font()
            f.setPixelSize(12)
            f.setBold(True)
            p.setFont(f)
            p.setPen(farbe if self.mode in ("run", "clear") and (self.farbe or self.mode == "clear") else self.palette().color(self.palette().ColorRole.WindowText))
            p.drawText(QRectF(w + 8, 0, gesamt_w - w - 8, gesamt_h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    @staticmethod
    def _rund(r):
        from PyQt6.QtGui import QPainterPath
        pfad = QPainterPath()
        pfad.addRoundedRect(r, r.height() / 2, r.height() / 2)
        return pfad
