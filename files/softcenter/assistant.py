"""System-Assistent: Bausteine ankreuzen, Fragen beantworten, Rechner prüfen, dann erst installieren."""
import os
import shutil

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QProgressBar, QPushButton, QScrollArea,
                             QStackedWidget, QVBoxLayout, QWidget)

from . import blocks, serverdialog, system_info
from .cockpit import FlowLayout, Schrittleiste, Seite, chip
from .common import Card, Toggle, make_label, repolish, sh


def hardware():
    flags = system_info._read("/proc/cpuinfo")
    virtuell = os.path.exists("/dev/kvm") or any(f" {x} " in flags for x in ("vmx", "svm"))
    return {"threads": os.cpu_count() or 1, "ram": system_info._ram_gb(), "frei": shutil.disk_usage("/").free / 1e9,
            "virtuell": virtuell, "gpus": [v for v, _ in system_info._gpus()]}


def bekannte_pakete(namen):
    """Welche der Namen kennt pacman (Paket oder Gruppe)?"""
    r = sh("pacman", "-Slq")
    text = r[1] if isinstance(r, tuple) else getattr(r, "stdout", r)
    alle = set(str(text).split())
    return {n for n in namen if n in alle} if alle else set(namen)


UNTER = {"gaming": "Steam, Heroic, Lutris", "dev": "Sprachen, Editor, Datenbanken",
         "server": "Heimserver · Proxmox · S3-Cloud", "office": "Office, Mail, Drucken, PDF",
         "kreativ": "Fotos, Video, Ton, 3D"}


class BauKachel(QFrame):
    """Baustein als Kachel mit Schalter: Klick irgendwo auf die Kachel schaltet um."""
    toggled = pyqtSignal(bool)

    def __init__(self, titel, unter):
        super().__init__()
        self.setObjectName("bauKachel")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addWidget(make_label(titel, "rowTitle"))
        col.addWidget(make_label(unter, "desc"))
        lay.addLayout(col, 1)
        self.schalter = Toggle()
        self.schalter.toggled.connect(self._geaendert)
        lay.addWidget(self.schalter, 0, Qt.AlignmentFlag.AlignVCenter)

    def _geaendert(self, an):
        self.setProperty("an", an)
        repolish(self)
        self.toggled.emit(an)

    def mousePressEvent(self, e):
        self.schalter.toggle()

    def isChecked(self):
        return self.schalter.isChecked()

    def setChecked(self, an):
        self.schalter.setChecked(an)


class AssistantPage(Seite):
    """Drei Spalten: Bausteine, Fragen, Prüfung. Oben vier Kacheln und die Schritte, unten die Hauptaktion."""

    def __init__(self, win):
        super().__init__([("Bausteine gewählt", "0", "accent"), ("Pakete", "–", "info"),
                          ("Arbeitsspeicher nötig", "–", None), ("Platz nötig", "–", None)])
        self.win = win
        self.felder = {}      # (baustein, frage) -> {wahl: Knopf}
        self.karten = {}      # baustein -> Seite mit den Fragen
        self.reiter = {}      # baustein -> Reiter-Knopf
        self.plan = None
        self.schritte = Schrittleiste([("bau", "Bausteine", "ankreuzen"), ("fragen", "Fragen", "antworten"),
                                       ("pruefen", "Prüfen", "Ampel und Befehl"), ("los", "Einrichten", "im Terminal, sichtbar")])
        self.body.addWidget(self.schritte)

        start = Card("1 · Was soll der Rechner können?")
        self.haken = {}
        for key, (titel, _) in blocks.BAUSTEINE.items():
            h = BauKachel(titel, UNTER.get(key, ""))
            h.toggled.connect(lambda an, k=key: self.umschalten(k, an))
            start.lay.addWidget(h)
            self.haken[key] = h
        self.db_server = QCheckBox("Datenbank im Heimserver statt auf dem PC")
        self.db_server.setChecked(True)
        self.db_server.toggled.connect(lambda *_: self.rechnen())
        self.db_server.hide()
        start.lay.addWidget(self.db_server)
        start.lay.addWidget(make_label("Mehrere ankreuzen ist erwünscht – gerechnet wird gemeinsam.", "muted", True))
        start.lay.addStretch()

        self.fragenkarte = Card("2 · Ein paar Fragen")
        self.empf = QPushButton("Empfehlung nehmen")
        self.empf.setObjectName("flat")
        self.empf.clicked.connect(lambda: self.empfehlung(self.aktiv) if getattr(self, "aktiv", None) else None)
        self.fragenkarte.lay.itemAt(0).layout().addWidget(self.empf)
        self.leer = make_label("Kreuze links einen Baustein an, dann erscheinen hier seine Fragen.", "muted", True)
        self.fragenkarte.lay.addWidget(self.leer)
        self.reihe = QHBoxLayout()
        self.reihe.setSpacing(6)
        self.fragenkarte.lay.addLayout(self.reihe)
        self.gruppe = QButtonGroup(self)
        self.gruppe.setExclusive(True)
        self.stapel = QStackedWidget()
        self.fragenkarte.lay.addWidget(self.stapel, 1)
        for key, (titel, fragen) in blocks.BAUSTEINE.items():
            seite = QScrollArea()
            seite.setWidgetResizable(True)
            seite.setFrameShape(QFrame.Shape.NoFrame)
            seite.setStyleSheet("QScrollArea { background: transparent; }")
            inhalt = QWidget()
            inhalt.setStyleSheet("background: transparent;")
            lay = QVBoxLayout(inhalt)
            lay.setContentsMargins(0, 0, 6, 0)
            lay.setSpacing(14)
            for frage in fragen:
                lay.addWidget(make_label(frage.text, "rowTitle", True))
                reihe = QHBoxLayout()
                reihe.setSpacing(6)
                grp = QButtonGroup(inhalt)
                grp.setExclusive(not frage.mehrfach)
                knoepfe = {}
                zeile_breite = 0
                for w in frage.wahlen:
                    k = chip(w.text.replace("&", "&&"), w.vorgabe)
                    if not frage.mehrfach:
                        grp.addButton(k)
                    k.toggled.connect(lambda *_: self.rechnen())
                    knoepfe[w.key] = k
                flow = FlowLayout()
                for k in knoepfe.values():
                    flow.addWidget(k)
                lay.addLayout(flow)
                self.felder[(key, frage.key)] = knoepfe
            lay.addStretch()
            seite.setWidget(inhalt)
            self.karten[key] = seite
            self.stapel.addWidget(seite)
            r = chip(titel.replace("&", "&&"))
            r.clicked.connect(lambda _=False, k=key: self.zeige(k))
            self.gruppe.addButton(r)
            self.reiter[key] = r
            r.hide()
            self.reihe.addWidget(r)
        self.reihe.addStretch()
        self.fragenkarte.hide_all = False

        ergebnis = Card("3 · Passt das auf deinen Rechner?")
        kopf = QHBoxLayout()
        kopf.setSpacing(14)
        self.lampe = make_label("·", "lampe")
        self.lampe.setFixedSize(46, 46)
        self.lampe.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kopf.addWidget(self.lampe)
        tx = QVBoxLayout()
        tx.setSpacing(0)
        self.ampel = make_label("Kreuze links einen Baustein an.", "ampelTitel", True)
        self.ampel_sub = make_label("", "desc", True)
        tx.addWidget(self.ampel)
        tx.addWidget(self.ampel_sub)
        kopf.addLayout(tx, 1)
        ergebnis.lay.addLayout(kopf)
        self.m_ram = QProgressBar()
        self.m_disk = QProgressBar()
        self.l_ram = make_label("", "desc")
        self.l_disk = make_label("", "desc")
        for lab, bar in ((self.l_ram, self.m_ram), (self.l_disk, self.m_disk)):
            bar.setTextVisible(False)
            bar.setRange(0, 100)
            ergebnis.lay.addWidget(lab)
            ergebnis.lay.addWidget(bar)
        self.gruende = make_label("", "value", True)
        ergebnis.lay.addWidget(self.gruende)
        self.liste = make_label("", "muted", True)
        self.liste.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ergebnis.lay.addWidget(self.liste)
        self.befehl = make_label("", "befehl", True)
        self.befehl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ergebnis.lay.addWidget(self.befehl)
        ergebnis.lay.addStretch()

        self.body.addLayout(self._spalten(start, self.fragenkarte, ergebnis), 1)
        self.zuruecksetzen = self.aktion("Zurücksetzen", self.leeren)
        self.los = self.aktion("Los – im Terminal installieren", self.installieren, haupt=True)
        self.los.setEnabled(False)
        self.hw = None
        self.bekannt = None
        self.aktiv = None

    @staticmethod
    def _spalten(*karten):
        row = QHBoxLayout()
        row.setSpacing(14)
        for karte, gewicht in zip(karten, (5, 6, 6)):
            row.addWidget(karte, gewicht)
        return row

    def leeren(self):
        for h in self.haken.values():
            h.setChecked(False)

    def zeige(self, baustein):
        self.aktiv = baustein
        self.stapel.setCurrentWidget(self.karten[baustein])
        self.reiter[baustein].setChecked(True)

    def empfehlung(self, baustein):
        for frage, wahl in blocks.vorgaben(baustein).items():
            for key, knopf in self.felder[(baustein, frage)].items():
                knopf.setChecked(key in wahl)

    def umschalten(self, baustein, an):
        self.reiter[baustein].setVisible(an)
        gewaehlt = [k for k, h in self.haken.items() if h.isChecked()]
        self.leer.setVisible(not gewaehlt)
        self.stapel.setVisible(bool(gewaehlt))
        self.empf.setVisible(bool(gewaehlt))
        if an:
            self.zeige(baustein)
        elif self.aktiv == baustein and gewaehlt:
            self.zeige(gewaehlt[0])
        self.db_server.setVisible(self.haken["server"].isChecked() and self.haken["dev"].isChecked())
        self.rechnen()

    def auswahl(self):
        return {b: {f.key: [k for k, w in self.felder[(b, f.key)].items() if w.isChecked()] for f in blocks.BAUSTEINE[b][1]}
                for b, h in self.haken.items() if h.isChecked()}

    def _ampel(self, stufe, titel, unter=""):
        self.lampe.setText({"gut": "✓", "knapp": "!", "nein": "✕"}.get(stufe, "·"))
        self.lampe.setProperty("stufe", stufe or "")
        repolish(self.lampe)
        self.ampel.setText(titel)
        self.ampel_sub.setText(unter)

    def rechnen(self):
        if not hasattr(self, "los"):
            return
        auswahl = self.auswahl()
        n = len(auswahl)
        self.kacheln[0].set(n, "Bausteine gewählt", "accent" if n else None)
        if not auswahl:
            self._ampel("", "Kreuze links einen Baustein an.")
            self.gruende.setText("")
            self.liste.setText("")
            self.befehl.hide()
            self.l_ram.setText("")
            self.l_disk.setText("")
            self.m_ram.setValue(0)
            self.m_disk.setValue(0)
            for k in (1, 2, 3):
                self.kacheln[k].set("–", None, None)
            self.los.setEnabled(False)
            self.schritte.chips["bau"].set("active", "ankreuzen")
            for key in ("fragen", "pruefen", "los"):
                self.schritte.chips[key].set("idle")
            return
        if self.hw is None:
            self.hw = hardware()
            alle = [p for _, fragen in blocks.BAUSTEINE.values() for f in fragen for w in f.wahlen for p in w.pakete]
            self.bekannt = bekannte_pakete(alle + list(blocks.SERVER_GRUND.pakete))
        plan = blocks.planen(auswahl, self.db_server.isChecked())
        self.plan = plan
        stufe, gruende = blocks.bewerten(plan, self.hw)
        titel = {"gut": "Das passt gut.", "knapp": "Geht, wird aber knapp.", "nein": "So geht das nicht."}[stufe]
        self._ampel(stufe, titel, {"gut": "Alles im grünen Bereich", "knapp": "Eine Sache solltest du dir ansehen",
                                   "nein": "Hier fehlt etwas"}[stufe])
        self.gruende.setText("\n".join(gruende))
        self.helfer = next((h for h in ("paru", "yay") if shutil.which(h)), None)
        fehlt = [p for p in plan.pakete if p not in self.bekannt] + ([] if self.helfer else plan.aur)
        self.server = plan.server
        self.cmd = blocks.befehl(plan, self.bekannt, self.helfer)
        pakete = [p for p in plan.pakete if p in self.bekannt] + (plan.aur if self.helfer else [])
        ram, frei = self.hw["ram"], self.hw["frei"]
        tone = lambda anteil: "err" if anteil > 1.1 else "warn" if anteil > .8 else "ok"
        self.kacheln[1].set(len(pakete), f"Pakete · {len(plan.aur) if self.helfer else 0} aus dem AUR", "info")
        self.kacheln[2].set(f"{plan.ram:.1f} GB".replace(".", ","), f"Arbeitsspeicher nötig · {ram:.0f} GB da", tone(plan.ram / ram if ram else 9))
        self.kacheln[3].set(f"{plan.disk} GB", f"Platz nötig · {frei:.0f} GB frei", tone(plan.disk / frei if frei else 9))
        self.l_ram.setText(f"Arbeitsspeicher: {plan.ram:.1f} von {ram:.1f} GB".replace(".", ",") )
        self.l_disk.setText(f"Plattenplatz: {plan.disk} von {frei:.0f} GB")
        self.m_ram.setValue(min(100, int(100 * plan.ram / ram)) if ram else 100)
        self.m_disk.setValue(min(100, int(100 * plan.disk / frei)) if frei else 100)
        text = []
        if fehlt:
            text.append("Nicht verfügbar und deshalb ausgelassen: " + ", ".join(fehlt))
        if plan.hinweise:
            text += ["• " + h for h in plan.hinweise]
        self.liste.setText("\n".join(text))
        self.liste.setVisible(bool(text))
        self.befehl.setText("$ " + (self.cmd or "–").replace(" && ", " &&\n  "))
        self.befehl.show()
        self.los.setEnabled(bool(self.cmd) and stufe != "nein")
        c = self.schritte.chips
        c["bau"].set("done", f"{n} gewählt")
        c["fragen"].set("active", "Antworten prüfen")
        c["pruefen"].set("failed" if stufe == "nein" else "done", titel.rstrip("."))
        c["los"].set("idle" if stufe == "nein" else "active", "bereit" if stufe != "nein" else "nicht möglich")

    def installieren(self):
        self.win.run_in_terminal(self.cmd, "Diese Auswahl jetzt installieren?\n\n" + self.cmd.replace(" && ", "\n"),
                                 install=True,
                                 danach=(lambda a=list(self.server): serverdialog.oeffnen(self.win, a)) if self.server else None)
