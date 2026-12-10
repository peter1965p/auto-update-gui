"""Gemeinsame Bausteine: Einstellungen, Hilfsfunktionen, Theme und kleine Widgets."""
import html, json, math, os, re, shutil, subprocess, sys, time
from collections import Counter
from datetime import datetime as DT
from types import SimpleNamespace
from PyQt6.QtCore import (QEasingCurve, QEvent, QDateTime, QLocale, QPointF, QProcess, QRectF, QSettings, Qt, QTime,
    QTimer, QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QFontMetrics, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSystemTrayIcon, QTextEdit, QTimeEdit, QVBoxLayout, QWidget)

VERSION = "6.0.4"
SPENDEN_URL = "https://github.com/sponsors/peter1965p"   # https-Adresse der Spendenseite; ohne Adresse bleibt der Knopf unsichtbar
REPO = "peter1965p/auto-update-gui"
CONF = "/etc/auto-update.conf"
THEMES = [("Wie das System", "system"), ("Hell", "light"), ("Dunkel", "dark")]
ACCENTS = [("Wie das System", "system"), ("Bernstein", "#f59e0b"), ("Blau", "#3daee9"), ("Grün", "#2ecc71"), ("Violett", "#9b59b6"),
           ("Orange", "#f5a623"), ("Rot", "#e5534b"), ("Rosa", "#e84393")]
INTERVALS = [("Jede Stunde", 1), ("Alle 3 Stunden", 3), ("Alle 6 Stunden", 6), ("Alle 12 Stunden", 12), ("Täglich", 24)]
AUTOSTART = os.path.expanduser("~/.config/autostart/auto-update-gui.desktop")
cfg = QSettings("auto-update-gui", "auto-update-gui")   # ~/.config/auto-update-gui/auto-update-gui.conf

def flag(key, default=True):
    return str(cfg.value(key, default)).lower() in ("true", "1")

def app_icon():
    """Eigenes Wappen: installiert über das Icon-Thema, aus dem Quellcode direkt neben dem Paket."""
    lokal = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "visual-death-sysupdate.png")
    fallback = QIcon(lokal) if os.path.exists(lokal) else QIcon.fromTheme("system-software-update")
    return QIcon.fromTheme("visual-death-sysupdate", fallback)


def autostart_enabled():
    try:
        return "Hidden=true" not in open(AUTOSTART).read()
    except OSError:
        return os.path.exists("/etc/xdg/autostart/auto-update-gui.desktop")

def set_autostart(on):
    os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
    body = ("[Desktop Entry]\nType=Application\nName=Visual Death SysUpdate\nIcon=visual-death-sysupdate\n"
            + ("Exec=/usr/local/bin/auto-update-gui --tray\n" if on else "Hidden=true\n"))
    open(AUTOSTART, "w").write(body)


theme = {}          # wird von apply_theme() in-place gefüllt, damit alle Module dasselbe Objekt sehen
ORIG_PAL = None     # System-Palette, setzt die App beim Start

def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True)

def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))

def disk_version(path=None):
    """Die VERSION, die jetzt in common.py auf der Platte steht (None, wenn nicht lesbar). Weicht sie von der laufenden ab, wurde das Tool
    aktualisiert, während es lief (Selbst-Update, install.sh, Paketverwaltung)."""
    try:
        m = re.search(r'(?m)^VERSION = "([^"]+)"', open(path or __file__, encoding="utf-8").read())
        return m.group(1) if m else None
    except OSError:
        return None

def parse_ts(s):
    """'Sat 2026-10-24 05:00:00 CEST' -> QDateTime oder None"""
    m = re.search(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)", s or "")
    if not m or m.group(1) == "0000-00-00": return None
    dt = QDateTime.fromString(f"{m.group(1)} {m.group(2)}", "yyyy-MM-dd HH:mm:ss")
    return dt if dt.isValid() else None

def fmt_dt(dt):
    return f"{QLocale().dayName(dt.date().dayOfWeek(), QLocale.FormatType.ShortFormat)}, " \
           f"{dt.toString('dd.MM.yyyy')} um {dt.toString('HH:mm')} Uhr"

def fmt_delta(secs):
    if secs < 0: return ""
    d, r = divmod(secs, 86400); h, r = divmod(r, 3600); m = r // 60
    if d: return f"in {d} Tg. {h} Std."
    if h: return f"in {h} Std. {m} Min."
    return f"in {max(m, 1)} Min."



# ---------------------------------------------------------------- Theme

def palette_for(base):
    mode = str(cfg.value("theme", "system"))
    for a in sys.argv:  # --theme=dark|light überschreibt die Einstellung (z. B. für Screenshots)
        if a.startswith("--theme="): mode = a.split("=", 1)[1]
    dark = base.color(QPalette.ColorRole.Window).lightness() < 128 if mode == "system" else mode == "dark"
    acc = str(cfg.value("accent", "system"))
    t = dict(dark=dark, accent=base.color(QPalette.ColorRole.Highlight).name() if acc == "system" else acc,
             ok="#2ecc71", warn="#f5a623", err="#e5534b")
    if dark:
        t.update(bg="#1a1c22", card="#252830", border="#353946", text="#e8eaf0", muted="#98a0b2",
                 hover="#2f3340", input="#1f2229", sidebar="#14161b")
    else:
        t.update(bg="#f2f3f7", card="#ffffff", border="#dde0ea", text="#1c1e26", muted="#6a7082",
                 hover="#eceef5", input="#f7f8fb", sidebar="#ffffff")
    return t

def apply_theme(app):
    """Wendet Farbschema + Akzentfarbe auf die ganze Anwendung an (auch Dialoge), live."""
    t = palette_for(ORIG_PAL)
    theme.clear(); theme.update(t)
    R = QPalette.ColorRole; G = QPalette.ColorGroup
    pal = QPalette()
    for role, col in ((R.Window, t["bg"]), (R.WindowText, t["text"]), (R.Base, t["input"]), (R.AlternateBase, t["card"]),
                      (R.Text, t["text"]), (R.Button, t["card"]), (R.ButtonText, t["text"]), (R.ToolTipBase, t["card"]),
                      (R.ToolTipText, t["text"]), (R.Highlight, t["accent"]), (R.HighlightedText, "#ffffff"),
                      (R.PlaceholderText, t["muted"]), (R.Link, t["accent"])):
        pal.setColor(role, QColor(col))
    for role in (R.WindowText, R.Text, R.ButtonText): pal.setColor(G.Disabled, role, QColor(t["muted"]))
    app.setPalette(pal)
    Toggle.accent = QColor(t["accent"]); Toggle.off = QColor("#5c6272" if t["dark"] else "#b4b9c6")
    app.setStyleSheet(make_qss(t))
    for wd in app.allWidgets():
        if isinstance(wd, Toggle): wd.update()

def make_qss(t):
    return f"""
    QWidget#root, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {t['bg']}; }}
    QWidget {{ color: {t['text']}; font-size: 13px; }}
    QFrame#card {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 14px; }}
    QFrame#card QLabel {{ background: transparent; }}
    QFrame#sep {{ background: {t['border']}; max-height: 1px; border: none; }}
    QLabel {{ background: transparent; }}
    QLabel#h1 {{ font-size: 21px; font-weight: 700; }}
    QLabel#cardTitle {{ font-size: 14px; font-weight: 700; }}
    QLabel#rowTitle {{ font-weight: 600; }}
    QLabel#muted, QLabel#desc {{ color: {t['muted']}; }}
    QLabel#desc {{ font-size: 12px; }}
    QLabel#mono {{ font-family: monospace; font-size: 12px; color: {t['muted']}; }}
    QLabel#pill {{ border-radius: 14px; padding: 6px 16px; font-weight: 700; font-size: 12px; letter-spacing: 1px;
                  font-family: monospace; background: {t['card']}; color: {t['muted']}; border: 1px solid {t['border']}; }}
    QLabel#pill[state="on"]   {{ color: {t['ok']}; border: 1px solid {t['ok']}; }}
    QLabel#pill[state="run"]  {{ color: {t['accent']}; border: 1px solid {t['accent']}; }}
    QLabel#pill[state="warn"] {{ color: #ffd21f; border: 1px solid #ffd21f; }}
    QLabel#pill[state="err"]  {{ color: #ff3b30; border: 1px solid #ff3b30; }}
    QFrame#kachel {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 14px; }}
    QLabel#kachelZahl {{ font-family: monospace; font-size: 28px; font-weight: 700; color: {t['text']}; background: transparent; }}
    QLabel#kachelZahl[tone="accent"] {{ color: {t['accent']}; }}
    QLabel#kachelZahl[tone="ok"]     {{ color: {t['ok']}; }}
    QLabel#kachelZahl[tone="warn"]   {{ color: {t['warn']}; }}
    QLabel#kachelZahl[tone="err"]    {{ color: {t['err']}; }}
    QLabel#kachelZahl[tone="info"]   {{ color: #3daee9; }}
    QLabel#kachelText {{ color: {t['muted']}; font-size: 12px; background: transparent; }}
    QFrame#bauKachel {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 12px; }}
    QFrame#bauKachel:hover {{ border: 1px solid {t['muted']}; }}
    QFrame#bauKachel[an="true"] {{ border: 1px solid {t['accent']}; background: {t['hover']}; }}
    QLabel#lampe {{ border-radius: 23px; font-size: 22px; font-weight: 800; color: #1a1c22; background: {t['border']}; }}
    QLabel#lampe[stufe="gut"]   {{ background: {t['ok']}; }}
    QLabel#lampe[stufe="knapp"] {{ background: {t['warn']}; }}
    QLabel#lampe[stufe="nein"]  {{ background: {t['err']}; color: white; }}
    QLabel#ampelTitel {{ font-size: 18px; font-weight: 700; background: transparent; }}
    QLabel#befehl {{ background: {t['sidebar']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 10px 12px; font-family: monospace; font-size: 12px; color: {t['ok']}; }}
    QFrame#schritt {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 12px; }}
    QFrame#schritt[state="active"] {{ border: 1px solid {t['accent']}; }}
    QFrame#schritt[state="failed"] {{ border: 1px solid {t['err']}; }}
    QLabel#schrittTitel {{ font-family: monospace; font-size: 11px; font-weight: 700; letter-spacing: 1px; color: {t['muted']}; background: transparent; }}
    QLabel#detail {{ font-size: 12px; color: {t['text']}; }}
    QLabel#detail[state="active"] {{ color: {t['accent']}; font-weight: 600; }}
    QLabel#detail[state="failed"] {{ color: {t['err']}; }}
    QLabel#stState {{ font-size: 12px; font-weight: 600; color: {t['muted']}; }}
    QLabel#stState[state="active"] {{ color: {t['accent']}; }}
    QLabel#stState[state="done"]   {{ color: {t['ok']}; }}
    QLabel#stState[state="failed"] {{ color: {t['err']}; }}
    QPushButton {{ padding: 8px 16px; border-radius: 9px; border: 1px solid {t['border']}; background: {t['card']}; }}
    QPushButton:hover {{ background: {t['hover']}; }}
    QPushButton:disabled {{ color: {t['muted']}; background: {t['bg']}; }}
    QCheckBox, QRadioButton {{ spacing: 8px; padding: 2px 0; background: transparent; }}
    QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border: 2px solid {t['muted']}; background: transparent; }}
    QCheckBox::indicator {{ border-radius: 4px; }}
    QRadioButton::indicator {{ border-radius: 10px; }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
    QTableWidget {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 10px; gridline-color: {t['border']}; }}
    QTabBar::tab {{ background: transparent; color: {t['muted']}; border: none; border-bottom: 2px solid transparent; padding: 8px 18px; }}
    QTabBar::tab:selected {{ color: {t['text']}; border-bottom-color: {t['accent']}; }}
    QHeaderView::section {{ background: {t['sidebar']}; color: {t['muted']}; border: none; padding: 6px 10px; }}
    QPushButton#spende {{ color: #39ff14; font-weight: 700; padding: 7px 20px; border-radius: 12px; min-width: 20px; border: 2px solid #39ff14;
                          background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #14301a, stop:1 #1c2418); }}
    QPushButton#spende:hover {{ color: #1a1c22; border-color: #f5a623;
                                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f5a623, stop:1 #ffd27a); }}
    QPushButton#primary {{ background: {t['accent']}; color: white; border: none; font-weight: 600; }}
    QPushButton#primary:hover {{ background: {t['accent']}; }}
    QPushButton#primary:disabled {{ background: {t['border']}; color: {t['muted']}; }}
    QPushButton#flat {{ border: none; background: transparent; color: {t['muted']}; padding: 6px 10px; }}
    QPushButton#flat:hover {{ color: {t['text']}; background: {t['hover']}; }}
    QPushButton#about {{ border: none; background: transparent; text-align: left; border-radius: 8px; margin: 4px 8px 0 8px; }}
    QPushButton#about:hover {{ background: {t['hover']}; }}
    QLabel#aboutName {{ color: {t['text']}; font-size: 12px; font-weight: 600; background: transparent; }}
    QLabel#aboutRole {{ color: {t['muted']}; font-size: 11px; background: transparent; }}
    QComboBox, QTimeEdit {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 8px;
                           padding: 4px 10px; min-height: 22px; }}
    QComboBox:disabled, QTimeEdit:disabled {{ color: {t['muted']}; }}
    QTimeEdit::up-button, QTimeEdit::down-button {{ width: 0px; border: none; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{ background: {t['card']}; border: 1px solid {t['border']};
                                   selection-background-color: {t['accent']}; selection-color: white; outline: none; }}
    QProgressBar {{ background: {t['border']}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }}
    QProgressBar::chunk {{ background: {t['accent']}; border-radius: 4px; }}
    QPlainTextEdit, QTextEdit {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 8px;
                     font-family: monospace; font-size: 12px; padding: 6px; }}
    QScrollArea {{ border: none; }}
    QToolTip {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 6px; }}

    /* ---- SoftCenter: Seitenleiste, Kopf, Paketkarten ---- */
    QWidget#content {{ background: {t['bg']}; }}
    QFrame#sidebar {{ background: {t['sidebar']}; border-right: 1px solid {t['border']}; }}
    QLabel#logo {{ font-size: 18px; font-weight: 700; padding: 0; background: transparent; }}
    QLabel#logoSub {{ color: {t['muted']}; font-size: 11px; padding: 0 16px 8px 16px; background: transparent; }}
    QListWidget#nav {{ background: transparent; border: none; outline: none; padding: 0 8px; }}
    QListWidget#nav::item {{ padding: 8px 12px; border-radius: 8px; color: {t['muted']}; margin: 1px 0; }}
    QListWidget#nav::item:hover {{ background: {t['hover']}; color: {t['text']}; }}
    QListWidget#nav::item:selected {{ background: {t['hover']}; color: {t['accent']}; font-weight: 600; }}
    QLabel#headerIcon {{ background: {t['hover']}; color: {t['accent']}; border: 2px solid {t['accent']};
                        border-radius: 22px; font-size: 20px; font-weight: 700; }}
    QLabel#pageTitle {{ font-size: 22px; font-weight: 700; background: transparent; }}
    QLabel#pageSubtitle {{ color: {t['muted']}; background: transparent; }}
    QLabel#key {{ color: {t['muted']}; background: transparent; }}
    QLabel#value, QLabel#hint {{ background: transparent; }}
    QLabel#hint {{ color: {t['muted']}; font-size: 12px; }}
    QLabel#warnText {{ color: {t['warn']}; font-size: 12px; background: transparent; }}
    QFrame#hline {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}
    QFrame#infoRow {{ background: transparent; border-radius: 10px; }}
    QFrame#infoRow:hover {{ background: {t['hover']}; }}
    QLabel#infoIcon {{ background: {t['hover']}; color: {t['muted']}; border-radius: 18px; font-weight: 700; }}
    QLabel#infoIcon[state="ok"] {{ background: rgba(46,204,113,.18); color: {t['ok']}; }}
    QLabel#infoIcon[state="warn"] {{ background: rgba(245,166,35,.18); color: {t['warn']}; }}
    QLabel#infoTitle {{ font-weight: 600; background: transparent; }}
    QLabel#infoRight {{ color: {t['ok']}; font-size: 12px; background: transparent; }}
    QLineEdit {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 9px; padding: 8px 12px;
                selection-background-color: {t['accent']}; selection-color: white; }}
    QLineEdit:focus {{ border: 1px solid {t['accent']}; }}
    QPushButton#chip {{ border-radius: 15px; padding: 6px 14px; color: {t['muted']}; }}
    QPushButton#chip:checked {{ background: {t['accent']}; border-color: {t['accent']}; color: white; font-weight: 600; }}
    QPushButton#danger {{ color: {t['err']}; }}
    QListWidget#cards {{ background: transparent; border: none; outline: none; }}
    QListWidget#cards::item {{ background: transparent; border: none; }}
    QFrame#pcard {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 12px; }}
    QFrame#pcard:hover {{ border: 1px solid {t['accent']}; }}
    QLabel#pkgTitle {{ font-size: 15px; font-weight: 600; background: transparent; }}
    QLabel#pkgDesc, QLabel#pkgMeta {{ color: {t['muted']}; background: transparent; }}
    QLabel#pkgBadge {{ background: {t['hover']}; color: {t['muted']}; border-radius: 6px; padding: 2px 8px; font-size: 11px; }}
    QLabel#pkgBadge[source="aur"] {{ color: {t['warn']}; }}
    QLabel#pkgBadge[source="flatpak"] {{ color: {t['accent']}; }}
    QLabel#status {{ color: {t['muted']}; background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QListWidget#nav QScrollBar:vertical {{ width: 7px; margin: 1px; }}
    QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
    """

class Toggle(QAbstractButton):
    accent, off = QColor("#3daee9"), QColor("#7a8090")

    def __init__(self):
        super().__init__()
        self.setCheckable(True); self.setFixedSize(46, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pos_ = 0.0
        self.anim = QVariantAnimation(self, duration=160, easingCurve=QEasingCurve.Type.InOutCubic)
        self.anim.valueChanged.connect(self._step)
        self.toggled.connect(self._start)

    def _step(self, v):
        self.pos_ = v; self.update()

    def _start(self, on):
        self.anim.stop(); self.anim.setStartValue(self.pos_); self.anim.setEndValue(1.0 if on else 0.0)
        if self.isVisible(): self.anim.start()
        else: self._step(1.0 if on else 0.0)

    def setChecked(self, on):
        super().setChecked(on); self.pos_ = 1.0 if on else 0.0; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1 if self.isEnabled() else .4); p.setPen(Qt.PenStyle.NoPen)
        t = self.pos_
        mix = lambda a, b: int(a + (b - a) * t)
        p.setBrush(QColor(mix(self.off.red(), self.accent.red()), mix(self.off.green(), self.accent.green()),
                          mix(self.off.blue(), self.accent.blue())))
        p.drawRoundedRect(QRectF(0, 0, 46, 26), 13, 13)
        p.setBrush(QColor(0, 0, 0, 40)); p.drawEllipse(QRectF(3 + 20 * t, 3.8, 20, 20))  # Schatten
        p.setBrush(QColor("white")); p.drawEllipse(QRectF(3 + 20 * t, 3, 20, 20))
        if t > .5:  # Häkchen im Knopf
            p.setPen(QPen(self.accent, 2, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
            x = 3 + 20 * t
            p.drawPolyline(QPointF(x + 6, 13.5), QPointF(x + 9, 16.5), QPointF(x + 14.5, 10))

def repolish(w):
    w.style().unpolish(w); w.style().polish(w)

def make_label(text="", name=None, wrap=False):
    l = QLabel(text)
    if name: l.setObjectName(name)
    l.setWordWrap(wrap)
    return l

def set_state(w, state):
    w.setProperty("state", state); repolish(w)

class PunktBadge(QWidget):
    """Runder Schritt-Punkt mit kleiner Animation. Wird wie das frühere Label benutzt:
    setText(Zeichen) und set_state(punkt, "idle" | "active" | "done" | "failed" | "off").
      aktiv   : weißer Punkt atmet, ein Ring läuft immer wieder nach außen
      fertig  : (nur beim Wechsel von „aktiv“) der Haken springt hinein, ein grüner Ring läuft einmal nach außen
      Fehler  : (nur beim Wechsel von „aktiv“) schüttelt einmal kurz, roter Ring
    Der Zeitgeber läuft nur, solange etwas zu sehen ist und der Punkt sichtbar ist."""
    PULS = 1.6          # Sekunden je Puls
    POP, RING, SCHUETTELN = 0.45, 0.6, 0.5
    RING_FAKTOR = 0.31  # der Ring wächst bis zum Rand der Fläche (Kreis = 76 % der Fläche)

    def __init__(self, text="", box=34):
        super().__init__()
        self._text, self._state, self._t0 = text, "idle", time.monotonic()
        self._effekt = None                      # (Startzeit, "done" | "failed")
        self.setFixedSize(box, box)
        self._timer = QTimer(self); self._timer.setInterval(33); self._timer.timeout.connect(self.update)

    def text(self): return self._text

    def setText(self, text):
        if text != self._text:
            self._text = text; self.update()

    def event(self, e):
        if e.type() == QEvent.Type.DynamicPropertyChange and bytes(e.propertyName()) == b"state":
            self._setze(self.property("state") or "idle")
        return super().event(e)

    def _setze(self, state):
        alt, self._state = self._state, state
        if state == alt: return                  # jede Abfrage setzt den Zustand neu: nur ein echter Wechsel löst etwas aus
        self._effekt = (time.monotonic(), state) if alt == "active" and state in ("done", "failed") else None
        self._wecke(); self.update()

    def _wecke(self):
        if (self._state == "active" or self._effekt) and self.isVisible(): self._timer.start()
        else: self._timer.stop()

    def showEvent(self, e): super().showEvent(e); self._wecke()
    def hideEvent(self, e): super().hideEvent(e); self._timer.stop()

    def paintEvent(self, _):
        now = time.monotonic(); box = self.width(); d = box * 0.76
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(box / 2, box / 2)
        farbe = {"active": theme["accent"], "done": theme["ok"], "failed": theme["err"]}.get(self._state)
        scale, dx, atem = 1.0, 0.0, 1.0
        ring = None                              # (Farbe, Fortschritt 0..1)
        if self._effekt:
            dt = now - self._effekt[0]
            if dt > max(self.POP, self.RING, self.SCHUETTELN) + 0.05:
                self._effekt = None; self._wecke()
            else:
                if self._effekt[1] == "done": scale = 0.3 + 0.7 * QEasingCurve(QEasingCurve.Type.OutBack).valueForProgress(min(dt / self.POP, 1.0))
                else: dx = 4.0 * math.sin(dt * 28) * max(0.0, 1 - dt / self.SCHUETTELN)
                if dt < self.RING: ring = (farbe, dt / self.RING)
        elif self._state == "active":
            phase = ((now - self._t0) % self.PULS) / self.PULS
            ring = (farbe, phase); atem = 1 - 0.28 * (0.5 - 0.5 * math.cos(2 * math.pi * phase))
        if ring and ring[0]:
            c = QColor(ring[0]); c.setAlphaF(0.85 * (1 - ring[1]))
            pen = QPen(c); pen.setWidthF(2.0); p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
            r = d * (1 + self.RING_FAKTOR * ring[1]) / 2; p.drawEllipse(QPointF(dx, 0), r, r)
        p.save(); p.translate(dx, 0); p.scale(scale, scale)
        if farbe:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(farbe)); p.drawEllipse(QPointF(0, 0), d / 2, d / 2)
            p.setPen(QColor("white")); p.setBrush(QColor("white"))
            if self._state == "active":
                p.setPen(Qt.PenStyle.NoPen); rr = d * 0.17 * atem; p.drawEllipse(QPointF(0, 0), rr, rr)
            else: self._zeichen(p, d)
        else:
            pen = QPen(QColor(theme["border"])); pen.setWidthF(1.0); p.setPen(pen); p.setBrush(QColor(theme["hover"]))
            p.drawEllipse(QPointF(0, 0), d / 2 - 0.5, d / 2 - 0.5)
            p.setPen(QColor(theme["muted"])); self._zeichen(p, d)
        p.restore(); p.end()

    def _zeichen(self, p, d):
        f = QFont(self.font()); f.setBold(True); f.setPixelSize(max(9, int(d * 0.5))); p.setFont(f)
        p.drawText(QRectF(-d / 2, -d / 2, d, d), int(Qt.AlignmentFlag.AlignCenter), self._text)


class Card(QFrame):
    def __init__(self, title=None, right=None):
        super().__init__()
        self.setObjectName("card")
        self.lay = self.body = QVBoxLayout(self); self.lay.setContentsMargins(18, 16, 18, 16); self.lay.setSpacing(12)
        if title:
            head = QHBoxLayout(); head.addWidget(make_label(title, "cardTitle")); head.addStretch()
            if right: head.addWidget(right)
            self.lay.addLayout(head)

def separator():
    s = QFrame(); s.setObjectName("sep"); s.setFixedHeight(1); return s

class OptionRow(QWidget):
    """Titel + Erklärung links, Schalter rechts."""
    def __init__(self, title, desc, tooltip=None):
        super().__init__()
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(14)
        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(make_label(title, "rowTitle")); col.addWidget(make_label(desc, "desc", True))
        lay.addLayout(col, 1)
        self.toggle = Toggle(); lay.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        if tooltip: self.setToolTip(tooltip)

