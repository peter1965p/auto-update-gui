"""Einrichtungs-Assistent: Bausteine ankreuzen, Fragen beantworten, Rechner prüfen, dann erst installieren."""
import os
import shutil

from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QHBoxLayout, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from . import blocks, serverdialog, system_info
from .common import Card, make_label, sh
from .pages import ColumnsPage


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


class AssistantPage(ColumnsPage):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.felder = {}      # (baustein, frage) -> {wahl: Knopf}
        self.karten = {}
        start = Card("1. Was soll der Rechner können?")
        start.lay.addWidget(make_label("Mehrere ankreuzen ist erwünscht – gerechnet wird gemeinsam.", "muted", True))
        self.haken = {}
        for key, (titel, _) in blocks.BAUSTEINE.items():
            h = QCheckBox(titel.replace("&", "&&"))
            h.toggled.connect(lambda an, k=key: self.umschalten(k, an))
            start.lay.addWidget(h)
            self.haken[key] = h
        self.db_server = QCheckBox("Datenbank im Heimserver statt auf dem PC")
        self.db_server.setChecked(True)
        self.db_server.toggled.connect(lambda *_: self.rechnen())
        self.db_server.hide()
        start.lay.addWidget(self.db_server)

        self.fragen = QWidget()
        self.fragen.setObjectName("content")
        self.fragen_lay = QVBoxLayout(self.fragen)
        self.fragen_lay.setContentsMargins(0, 0, 0, 0)
        self.fragen_lay.setSpacing(16)
        self.schritt2 = make_label("2. Ein paar Fragen", "cardTitle")
        self.schritt2.hide()
        self.fragen_lay.addWidget(self.schritt2)
        for key, (titel, fragen) in blocks.BAUSTEINE.items():
            karte = Card(titel.replace("&", "&&"))
            for frage in fragen:
                karte.lay.addWidget(make_label(frage.text, "cardTitle", True))
                gruppe = QButtonGroup(karte)
                gruppe.setExclusive(not frage.mehrfach)
                knoepfe = {}
                for w in frage.wahlen:
                    beschriftung = w.text.replace("&", "&&")
                    k = QCheckBox(beschriftung) if frage.mehrfach else QRadioButton(beschriftung)
                    if not frage.mehrfach:
                        gruppe.addButton(k)
                    k.setChecked(w.vorgabe)
                    k.toggled.connect(lambda *_: self.rechnen())
                    karte.lay.addWidget(k)
                    knoepfe[w.key] = k
                self.felder[(key, frage.key)] = knoepfe
            empfehlung = QPushButton("Empfehlung nehmen")
            empfehlung.clicked.connect(lambda _=False, k=key: self.empfehlung(k))
            karte.lay.addWidget(empfehlung)
            karte.hide()
            self.karten[key] = karte
            self.fragen_lay.addWidget(karte)

        ergebnis = Card("3. Passt das auf deinen Rechner?")
        self.ampel = make_label("Kreuze links einen Baustein an.", "value", True)
        ergebnis.lay.addWidget(self.ampel)
        self.liste = make_label("", "muted", True)
        ergebnis.lay.addWidget(self.liste)
        self.los = QPushButton("Los – im Terminal installieren")
        self.los.setObjectName("primary")
        self.los.clicked.connect(self.installieren)
        self.los.setEnabled(False)
        ergebnis.lay.addWidget(self.los)

        self.hw = None
        self.bekannt = None
        self.add_column(start, self.fragen, stretch=1)
        self.add_column(ergebnis, stretch=1)

    def empfehlung(self, baustein):
        for frage, wahl in blocks.vorgaben(baustein).items():
            for key, knopf in self.felder[(baustein, frage)].items():
                knopf.setChecked(key in wahl)

    def umschalten(self, baustein, an):
        self.karten[baustein].setVisible(an)
        self.schritt2.setVisible(any(h.isChecked() for h in self.haken.values()))
        self.db_server.setVisible(self.haken["server"].isChecked() and self.haken["dev"].isChecked())
        self.rechnen()

    def auswahl(self):
        return {b: {f.key: [k for k, w in self.felder[(b, f.key)].items() if w.isChecked()] for f in blocks.BAUSTEINE[b][1]}
                for b, h in self.haken.items() if h.isChecked()}

    def rechnen(self):
        if not hasattr(self, "los"):
            return
        auswahl = self.auswahl()
        if not auswahl:
            self.ampel.setText("Kreuze links einen Baustein an.")
            self.liste.setText("")
            self.los.setEnabled(False)
            return
        if self.hw is None:
            self.hw = hardware()
            alle = [p for _, fragen in blocks.BAUSTEINE.values() for f in fragen for w in f.wahlen for p in w.pakete]
            self.bekannt = bekannte_pakete(alle + list(blocks.SERVER_GRUND.pakete))
        plan = blocks.planen(auswahl, self.db_server.isChecked())
        stufe, gruende = blocks.bewerten(plan, self.hw)
        kopf = {"gut": "🟢 Das passt gut.", "knapp": "🟡 Geht, wird aber knapp.", "nein": "🔴 So geht das nicht."}[stufe]
        self.ampel.setText(kopf + "\n\n" + "\n".join(gruende))
        self.helfer = next((h for h in ("paru", "yay") if shutil.which(h)), None)
        fehlt = [p for p in plan.pakete if p not in self.bekannt] + ([] if self.helfer else plan.aur)
        self.server = plan.server
        self.cmd = blocks.befehl(plan, self.bekannt, self.helfer)
        text = ["Das wird installiert:", ", ".join([p for p in plan.pakete if p in self.bekannt]
                                                   + (plan.aur if self.helfer else [])) or "nichts"]
        if fehlt:
            text += ["", "Nicht verfügbar und deshalb ausgelassen: " + ", ".join(fehlt)]
        if plan.hinweise:
            text += ["", *("• " + h for h in plan.hinweise)]
        text += ["", "Befehl:", self.cmd or "–"]
        self.liste.setText("\n".join(text))
        self.los.setEnabled(bool(self.cmd) and stufe != "nein")

    def installieren(self):
        self.win.run_in_terminal(self.cmd, "Diese Auswahl jetzt installieren?\n\n" + self.cmd.replace(" && ", "\n"),
                                 install=True,
                                 danach=(lambda a=list(self.server): serverdialog.oeffnen(self.win, a)) if self.server else None)
