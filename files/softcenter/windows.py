"""„Von Windows kommend“: Was hatte ich dort, und was nehme ich hier?"""
import shutil

from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .assistant import bekannte_pakete
from .common import Card, make_label
from .pages import ColumnsPage, clear_layout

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


class WindowsPage(ColumnsPage):
    def __init__(self, win):
        super().__init__()
        self.win = win
        oben = QWidget()
        oben.setObjectName("content")
        lay = QVBoxLayout(oben)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.feld = QLineEdit()
        self.feld.setPlaceholderText("Was hattest du unter Windows? z. B. Outlook, Paint, Spiele")
        self.feld.textChanged.connect(self.zeigen)
        lay.addWidget(self.feld)
        self.treffer = QVBoxLayout()
        self.treffer.setSpacing(12)
        lay.addLayout(self.treffer)
        self.add_column(oben)
        self.zeigen("")

    def installieren(self, name, pakete, aur, helfer):
        # Nicht jede Distribution hat jedes Paket: Unbekanntes weglassen und sagen
        bekannt = bekannte_pakete(pakete)
        da = [p for p in pakete if p in bekannt]
        befehl = " && ".join(([f"sudo pacman -S --needed {' '.join(da)}"] if da else [])
                             + ([f"{helfer} -S --needed {' '.join(aur)}"] if aur else []))
        if not befehl:
            return QMessageBox.information(self, name, "In deinen Paketquellen gibt es das nicht. Suche unter „Alle Kategorien“.")
        fehlt = [p for p in pakete if p not in bekannt]
        zusatz = f"\n\nNicht verfügbar: {', '.join(fehlt)}" if fehlt else ""
        self.win.run_in_terminal(befehl, f"{name} installieren?\n\n{befehl}{zusatz}", install=True)

    def zeigen(self, text):
        clear_layout(self.treffer)
        liste = suchen(text)
        if not liste:
            self.treffer.addWidget(make_label("Nichts gefunden. Probiere die Suche unter „Alle Kategorien“.", "muted", True))
        for windows, hier, erklaerung, pakete, aur in liste:
            karte = Card()
            zeile = QHBoxLayout()
            texte = QVBoxLayout()
            texte.addWidget(make_label(f"{windows}  →  {hier}", "cardTitle", True))
            texte.addWidget(make_label(erklaerung, "muted", True))
            zeile.addLayout(texte, 1)
            helfer = next((h for h in ("paru", "yay") if shutil.which(h)), None)
            if pakete or (aur and helfer):
                knopf = QPushButton("Installieren")
                knopf.clicked.connect(lambda _=False, p=pakete, a=aur if helfer else (), h=helfer, n=hier:
                                      self.installieren(n, p, a, h))
                zeile.addWidget(knopf)
            karte.lay.addLayout(zeile)
            self.treffer.addWidget(karte)
