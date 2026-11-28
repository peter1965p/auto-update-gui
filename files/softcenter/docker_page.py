"""Docker-Verwaltung: Einrichtung, Container, Images, Volumes, Netzwerke, Compose und Aufräumen."""
import getpass
import os
import shlex

from PyQt6.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QMessageBox,
                             QPlainTextEdit, QDialog, QPushButton, QTabBar, QTableWidget, QTableWidgetItem, QVBoxLayout,
                             QWidget)

from . import dockercli
from .common import Card, make_label


class _Signale(QObject):
    fertig = pyqtSignal(object)


class _Aufgabe(QRunnable):
    def __init__(self, arbeit):
        super().__init__()
        self.arbeit, self.signale = arbeit, _Signale()

    def run(self):
        try:
            self.signale.fertig.emit((True, self.arbeit()))
        except Exception as e:  # Meldung gehört in die Statuszeile
            self.signale.fertig.emit((False, str(e)))


class TextDialog(QDialog):
    def __init__(self, titel, text, parent, speichern_als=None):
        super().__init__(parent)
        self.setWindowTitle(titel)
        self.resize(900, 600)
        lay = QVBoxLayout(self)
        feld = QPlainTextEdit(text)
        feld.setReadOnly(speichern_als is None)
        feld.setStyleSheet("font-family: monospace;")
        lay.addWidget(feld)
        zeile = QHBoxLayout()
        zeile.addStretch()
        if speichern_als:
            def sichern():
                with open(speichern_als, "w", encoding="utf-8") as f:
                    f.write(feld.toPlainText())
                self.accept()
            s = QPushButton("Speichern")
            s.setObjectName("primary")
            s.clicked.connect(sichern)
            zeile.addWidget(s)
        z = QPushButton("Schließen")
        z.clicked.connect(self.reject)
        zeile.addWidget(z)
        lay.addLayout(zeile)


class DockerPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self._laeuft, self._zeilen = win, [], []
        self.setObjectName("content")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self.hilfe = Card("Docker einrichten")
        self.hilfe_text = make_label("", "value", True)
        self.hilfe.lay.addWidget(self.hilfe_text)
        self.hilfe_knoepfe = QHBoxLayout()
        self.hilfe.lay.addLayout(self.hilfe_knoepfe)
        self.hilfe.hide()
        lay.addWidget(self.hilfe)

        self.reiter = QTabBar()
        for name in dockercli.ANSICHTEN:
            self.reiter.addTab(name)
        self.reiter.currentChanged.connect(lambda *_: self.laden())
        lay.addWidget(self.reiter)
        self.tabelle = QTableWidget()
        self.tabelle.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabelle.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabelle.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabelle.verticalHeader().hide()
        lay.addWidget(self.tabelle, 1)

        self.knoepfe = QHBoxLayout()
        self.aktionen = []
        for text, aktion, wo in (
                ("Starten", lambda: self.container("start"), "Container"),
                ("Stoppen", lambda: self.container("stop"), "Container"),
                ("Neu starten", lambda: self.container("restart"), "Container"),
                ("Protokoll", self.protokoll, "Container"),
                ("Auslastung", self.auslastung, "Container"),
                ("Image laden …", self.image_laden, "Images"),
                ("Entfernen", self.entfernen, None),
                ("Compose …", self.compose, None),
                ("Aufräumen …", self.aufraeumen, None),
                ("Aktualisieren", self.laden, None)):
            k = QPushButton(text)
            k.clicked.connect(lambda _=False, a=aktion: a())
            self.knoepfe.addWidget(k)
            self.aktionen.append((k, wo))
        self.knoepfe.addStretch()
        lay.addLayout(self.knoepfe)
        self.status = make_label("", "muted", True)
        lay.addWidget(self.status)

    # ---- Laden und Einrichtung
    def _im_hintergrund(self, arbeit, fertig, meldung):
        self.status.setText(meldung)
        a = _Aufgabe(arbeit)
        self._laeuft.append(a.signale)

        def ende(ergebnis):
            self._laeuft.remove(a.signale)
            ok, wert = ergebnis
            if ok:
                fertig(wert)
            else:
                self.status.setText("⚠ " + wert)

        a.signale.fertig.connect(ende)
        QThreadPool.globalInstance().start(a)

    def laden(self):
        ansicht = self.reiter.tabText(self.reiter.currentIndex())
        for k, wo in self.aktionen:
            k.setVisible(wo is None or wo == ansicht)

        def arbeit():
            stand, text = dockercli.zustand()
            return stand, text, ansicht, dockercli.liste(ansicht) if stand == "ok" else ((), [])

        self._im_hintergrund(arbeit, self.zeigen, "Docker wird abgefragt …")

    def zeigen(self, ergebnis):
        stand, text, ansicht, (spalten, daten) = ergebnis
        if ansicht != self.reiter.tabText(self.reiter.currentIndex()):
            return
        self.einrichtung(stand, text)
        self._zeilen = daten
        self.tabelle.clear()
        self.tabelle.setColumnCount(len(spalten))
        self.tabelle.setHorizontalHeaderLabels(list(spalten))
        self.tabelle.setRowCount(len(daten))
        for r, (werte, _) in enumerate(daten):
            for c, wert in enumerate(werte):
                self.tabelle.setItem(r, c, QTableWidgetItem(wert))
        self.tabelle.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tabelle.horizontalHeader().setStretchLastSection(True)
        for k, _ in self.aktionen:
            k.setEnabled(stand == "ok" or k.text() == "Aktualisieren")
        self.status.setText(f"{len(daten)} Einträge" if stand == "ok" else text)

    def einrichtung(self, stand, text):
        while self.hilfe_knoepfe.count():
            w = self.hilfe_knoepfe.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.hilfe.setVisible(stand != "ok")
        if stand == "ok":
            return
        nutzer = shlex.quote(getpass.getuser())
        angebote = {
            "fehlt": [("Docker installieren", "sudo pacman -S --needed docker docker-compose docker-buildx && "
                       "sudo systemctl enable --now docker.service", True)],
            "aus": [("Nur jetzt starten", "sudo systemctl start docker.service", False),
                    ("Starten und bei jedem Start mitlaufen", "sudo systemctl enable --now docker.service", False)],
            "rechte": [("Meinen Benutzer in die Docker-Gruppe", f"sudo usermod -aG docker {nutzer}", False)],
        }.get(stand, [])
        if stand == "rechte":
            text += ("\n\nAchtung: Wer in der Docker-Gruppe ist, hat praktisch Root-Rechte ohne Passwort. "
                     "Danach einmal ab- und anmelden.")
        self.hilfe_text.setText(text)
        for titel, befehl, installiert in angebote:
            k = QPushButton(titel)
            k.setObjectName("primary")
            k.clicked.connect(lambda _=False, b=befehl, t=titel, i=installiert:
                              self.win.run_in_terminal(b, f"{t}?\n\n{b}", install=i))
            self.hilfe_knoepfe.addWidget(k)
        self.hilfe_knoepfe.addStretch()

    # ---- Aktionen
    def gewaehlt(self):
        r = self.tabelle.currentRow()
        if 0 <= r < len(self._zeilen) and dockercli.NAME.fullmatch(self._zeilen[r][1] or ""):
            return self._zeilen[r][1]
        self.status.setText("Erst eine Zeile auswählen.")

    def _docker(self, args, meldung, zeit=120):
        def arbeit():
            code, aus, fehler = dockercli.lauf(*args, zeit=zeit)
            if code:
                raise RuntimeError(fehler)
            return aus

        self._im_hintergrund(arbeit, lambda _: self.laden(), meldung)

    def container(self, was):
        if name := self.gewaehlt():
            self._docker((was, name), f"{name}: {was} …")

    def protokoll(self):
        if name := self.gewaehlt():
            def arbeit():
                code, aus, fehler = dockercli.lauf("logs", "--tail", "500", name)
                return aus + ("\n" + fehler if fehler else "")

            def zeigen(text):
                self.status.setText("")
                TextDialog(f"Protokoll: {name}", text or "(leer)", self).exec()

            self._im_hintergrund(arbeit, zeigen, "Protokoll wird geholt …")

    def auslastung(self):
        def zeigen(werte):
            self.status.setText("   ".join(f"{n}: {w}" for n, w in werte.items()) or "Es läuft kein Container.")

        self._im_hintergrund(dockercli.werte, zeigen, "Auslastung wird gemessen …")

    def image_laden(self):
        name, ok = QInputDialog.getText(self, "Image laden", "Name, z. B. postgres:17 oder nginx")
        name = name.strip()
        if ok and name:
            if not dockercli.NAME.fullmatch(name):
                return self.status.setText("Das ist kein gültiger Image-Name.")
            self.win.run_in_terminal(f"docker pull {shlex.quote(name)}", None)

    def entfernen(self):
        if not (name := self.gewaehlt()):
            return
        ansicht = self.reiter.tabText(self.reiter.currentIndex())
        warnung = "\n\nDie Daten in diesem Volume sind danach weg." if ansicht == "Volumes" else ""
        if QMessageBox.question(self, "Entfernen", f"{ansicht}: „{name}“ wirklich entfernen?{warnung}") \
                != QMessageBox.StandardButton.Yes:
            return
        art = {"Container": ("rm",), "Images": ("rmi",), "Volumes": ("volume", "rm"), "Netzwerke": ("network", "rm")}[ansicht]
        self._docker((*art, name), f"{name} wird entfernt …")

    def compose(self):
        pfad, _ = QFileDialog.getOpenFileName(self, "Compose-Datei", os.path.expanduser("~"), "Compose (*.yml *.yaml)")
        if not pfad:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Compose")
        box.setText(pfad)
        hoch = box.addButton("Starten", QMessageBox.ButtonRole.AcceptRole)
        runter = box.addButton("Stoppen", QMessageBox.ButtonRole.ActionRole)
        bearbeiten = box.addButton("Bearbeiten", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        k = box.clickedButton()
        if k is bearbeiten:
            with open(pfad, encoding="utf-8", errors="replace") as f:
                TextDialog(pfad, f.read(), self, speichern_als=pfad).exec()
        elif k in (hoch, runter):
            was = "up -d" if k is hoch else "down"
            self.win.run_in_terminal(f"docker compose -f {shlex.quote(pfad)} {was}", None)

    def aufraeumen(self):
        befehl = "docker system df && docker system prune"
        self.win.run_in_terminal(befehl, "Ungenutzte Container, Netzwerke und Zwischenstände entfernen?\n"
                                         "Volumes bleiben erhalten. Docker fragt vor dem Löschen noch einmal.")
