"""„Von Windows kommend“: Was hatte ich dort, und was nehme ich hier?"""
import shutil

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget)

from .assistant import bekannte_pakete
from .cockpit import Seite
from .common import Card, make_label
from .pages import clear_layout

# (Windows, hier, Erklärung, Pakete, AUR)
ENTSPRECHUNGEN = (
    ("Microsoft Office (Word, Excel, PowerPoint)", "LibreOffice", "Öffnet und speichert auch .docx und .xlsx.", ("libreoffice-fresh", "libreoffice-fresh-de"), ()),
    ("Outlook", "Thunderbird", "E-Mail, Kalender und Kontakte.", ("thunderbird", "thunderbird-i18n-de"), ()),
    ("Edge, Chrome", "Firefox oder Chromium", "Firefox ist meist schon dabei.", ("firefox",), ()),
    ("Explorer", "Dolphin (KDE) oder Dateien (GNOME)", "Der Dateimanager deines Desktops.", ("dolphin",), ()),
    ("Notepad, Editor", "Kate", "Texteditor mit Farben und Reitern.", ("kate",), ()),
    ("Notepad++", "Kate", "Suchen und Ersetzen, Reiter, Syntaxfarben.", ("kate",), ()),
    ("Paint", "KolourPaint", "Schnell etwas malen oder beschriften.", ("kolourpaint",), ()),
    ("Photoshop", "GIMP oder Krita", "GIMP für Fotos, Krita zum Zeichnen.", ("gimp", "krita"), ()),
    ("Illustrator, CorelDRAW", "Inkscape", "Vektorgrafik und Logos.", ("inkscape",), ()),
    ("Windows Media Player", "VLC", "Spielt so gut wie alles.", ("vlc",), ()),
    ("Movie Maker, Premiere", "Kdenlive", "Videoschnitt.", ("kdenlive",), ()),
    ("Snipping Tool", "Spectacle", "Bildschirmfotos, Taste „Druck“.", ("spectacle",), ()),
    ("Task-Manager", "Systemmonitor", "Prozesse und Auslastung.", ("plasma-systemmonitor",), ()),
    ("Systemsteuerung", "Systemeinstellungen", "Im Startmenü, schon vorhanden.", (), ()),
    ("Microsoft Store", "Diese App (Software-Seiten)", "Pakete aus Repo, AUR und Flathub.", (), ()),
    ("Windows Update", "Diese App (Updates)", "Zeitplan, Sicherung vorher, Protokoll.", (), ()),
    ("WinRAR, 7-Zip", "Ark", "Archive packen und entpacken.", ("ark", "7zip", "unrar"), ()),
    ("Acrobat Reader", "Okular", "PDF lesen und markieren.", ("okular",), ()),
    ("Rechner", "KCalc", "Taschenrechner.", ("kcalc",), ()),
    ("OneDrive, Dropbox", "rclone", "Verbindet viele Cloud-Speicher, auch OneDrive und Dropbox.", ("rclone",), ()),
    ("Teams, Zoom", "Im Browser oder als App", "Teams läuft im Browser; Zoom gibt es als Paket.", (), ("zoom",)),
    ("WhatsApp Desktop", "ZapZap", "WhatsApp Web in eigenem Fenster.", (), ("zapzap",)),
    ("Spiele (Steam, Epic, GOG)", "Steam und Heroic", "Steam nutzt Proton für viele Windows-Spiele.", ("steam", "heroic-games-launcher"), ()),
    ("TeamViewer", "RustDesk", "Fernwartung, offen.", (), ("rustdesk-bin",)),
    ("Defender", "Meist nicht nötig", "Wichtiger: Updates einspielen, Software aus vertrauten Quellen.", (), ()),
)


def suchen(text):
    woerter = text.lower().split()
    return [e for e in ENTSPRECHUNGEN if all(w in " ".join(e[:3]).lower() for w in woerter)]


class WindowsPage(Seite):
    """Windows-Programm → Ersatz hier. Ankreuzen, gemeinsam installieren; was schon da ist, zeigt ein Häkchen."""

    def __init__(self, win):
        super().__init__([("Programme übersetzt", str(len(ENTSPRECHUNGEN)), "accent"), ("schon installiert", "–", "ok"),
                          ("noch verfügbar", "–", "info"), ("ausgewählt", "0", None)])
        self.win = win
        self.korb = {}          # Ersatzname -> (Pakete, AUR)
        self._installiert = None
        self.feld = QLineEdit()
        self.feld.setPlaceholderText("Was hattest du unter Windows? z. B. Outlook, Paint, Spiele")
        self.feld.textChanged.connect(self.zeigen)
        self.body.addWidget(self.feld)

        self.liste_karte = Card("Windows → das nimmst du hier")
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setStyleSheet("QScrollArea { background: transparent; }")
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        self.treffer = QVBoxLayout(inner)
        self.treffer.setContentsMargins(0, 0, 6, 0)
        self.treffer.setSpacing(4)
        sc.setWidget(inner)
        self.liste_karte.lay.addWidget(sc, 1)

        self.korb_karte = Card("Deine Auswahl")
        self.korb_text = make_label("", "value", True)
        self.korb_befehl = make_label("", "befehl", True)
        self.korb_befehl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.korb_karte.lay.addWidget(self.korb_text)
        self.korb_karte.lay.addWidget(self.korb_befehl)
        self.korb_karte.lay.addWidget(make_label("Gut zu wissen", "cardTitle"))
        self.korb_karte.lay.addWidget(make_label(
            "Microsoft Store → diese App, Seite „Software & Pakete“.\nWindows Update → diese App, Seite „Updates“.\n"
            "Defender: meist nicht nötig, wichtig sind Updates und Software aus vertrauten Quellen.", "hint", True))
        self.korb_karte.lay.addStretch()
        self.korb_karte.setFixedWidth(340)
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(self.liste_karte, 1)
        row.addWidget(self.korb_karte)
        self.body.addLayout(row, 1)

        self.leeren_btn = self.aktion("Auswahl leeren", self.leeren)
        self.install_btn = self.aktion("Auswahl installieren", self.korb_ausfuehren, haupt=True)
        self.zeigen("")
        self.korb_aktualisieren()

    def showEvent(self, e):
        self._installiert = None
        self.zeigen(self.feld.text())
        super().showEvent(e)

    def _da(self):
        if self._installiert is None:
            try:
                from .backend import installed_names
                self._installiert = installed_names()
            except Exception:
                self._installiert = set()
        return self._installiert

    def installieren(self, name, pakete, aur, helfer):
        # Nicht jede Distribution hat jedes Paket: Unbekanntes weglassen und sagen
        bekannt = bekannte_pakete(pakete)
        da = [p for p in pakete if p in bekannt]
        befehl = " && ".join(([f"sudo pacman -S --needed {' '.join(da)}"] if da else [])
                             + ([f"{helfer} -S --needed {' '.join(aur)}"] if aur else []))
        if not befehl:
            return QMessageBox.information(self, name, "In deinen Paketquellen gibt es das nicht. Suche unter „Software & Pakete“.")
        fehlt = [p for p in pakete if p not in bekannt]
        zusatz = f"\n\nNicht verfügbar: {', '.join(fehlt)}" if fehlt else ""
        self.win.run_in_terminal(befehl, f"{name} installieren?\n\n{befehl}{zusatz}", install=True)

    def pick(self, hier, pakete, aur, an):
        if an:
            self.korb[hier] = (tuple(pakete), tuple(aur))
        else:
            self.korb.pop(hier, None)
        self.korb_aktualisieren()

    def leeren(self):
        self.korb.clear()
        self.zeigen(self.feld.text())
        self.korb_aktualisieren()

    def _befehl(self):
        pakete, aur = [], []
        for p, a in self.korb.values():
            pakete += [x for x in p if x not in pakete]
            aur += [x for x in a if x not in aur]
        helfer = next((h for h in ("paru", "yay") if shutil.which(h)), None)
        bekannt = bekannte_pakete(pakete) if pakete else set()
        da = [p for p in pakete if p in bekannt]
        return " && ".join(([f"sudo pacman -S --needed {' '.join(da)}"] if da else [])
                           + ([f"{helfer} -S --needed {' '.join(aur)}"] if aur and helfer else []))

    def korb_aktualisieren(self):
        n = len(self.korb)
        self.kacheln[3].set(n, "für die Installation ausgewählt", "accent" if n else None)
        self.leeren_btn.setVisible(n > 0)
        self.install_btn.setEnabled(n > 0)
        self.install_btn.setText(f"{n} Programm{'e' if n != 1 else ''} installieren" if n else "Auswahl installieren")
        if not n:
            self.korb_text.setText("Noch nichts ausgewählt. Hake links ein Programm an.")
            self.korb_befehl.hide()
            return
        self.korb_text.setText("\n".join(f"• {h}" for h in sorted(self.korb)))
        self.korb_befehl.setText("$ " + (self._befehl() or "–").replace(" && ", " &&\n  "))
        self.korb_befehl.show()

    def korb_ausfuehren(self):
        cmd = self._befehl()
        if cmd:
            self.win.run_in_terminal(cmd, "Diese Auswahl jetzt installieren?\n\n" + cmd.replace(" && ", "\n"), install=True)

    def zeigen(self, text):
        clear_layout(self.treffer)
        liste = suchen(text)
        da = self._da()
        if not liste:
            self.treffer.addWidget(make_label("Nichts gefunden. Probiere die Suche unter „Software & Pakete“.", "muted", True))
        schon = 0
        helfer = next((h for h in ("paru", "yay") if shutil.which(h)), None)
        for windows, hier, erklaerung, pakete, aur in ENTSPRECHUNGEN:
            if (windows, hier, erklaerung, pakete, aur) not in liste:
                continue
            alle = list(pakete) + list(aur)
            fertig = bool(alle) and all(p in da for p in alle)
            zeile = QFrame()
            zeile.setObjectName("infoRow")
            z = QHBoxLayout(zeile)
            z.setContentsMargins(8, 8, 8, 8)
            z.setSpacing(12)
            ck = QCheckBox()
            ck.setVisible(bool(pakete or (aur and helfer)) and not fertig)
            ck.setChecked(hier in self.korb)
            ck.toggled.connect(lambda an, h=hier, p=pakete, a=aur if helfer else (): self.pick(h, p, a, an))
            z.addWidget(ck)
            tx = QVBoxLayout()
            tx.setSpacing(1)
            kopf = make_label(f"{windows}  →  {hier}", "rowTitle", True)
            tx.addWidget(kopf)
            tx.addWidget(make_label(erklaerung, "desc", True))
            z.addLayout(tx, 1)
            if fertig:
                z.addWidget(make_label("✓ installiert", "infoRight"))
            elif pakete or (aur and helfer):
                knopf = QPushButton("Installieren")
                knopf.setCursor(Qt.CursorShape.PointingHandCursor)
                knopf.clicked.connect(lambda _=False, p=pakete, a=aur if helfer else (), h=helfer, n=hier:
                                      self.installieren(n, p, a, h))
                z.addWidget(knopf)
            self.treffer.addWidget(zeile)
        self.treffer.addStretch()
        gesamt = sum(1 for e in ENTSPRECHUNGEN if (e[3] or e[4]) and all(p in da for p in list(e[3]) + list(e[4])))
        self.kacheln[1].set(gesamt, "davon schon installiert", "ok")
        self.kacheln[2].set(sum(1 for e in ENTSPRECHUNGEN if (e[3] or e[4])) - gesamt, "noch verfügbar", "info")
