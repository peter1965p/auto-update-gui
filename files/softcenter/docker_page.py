"""Docker-Verwaltung: Einrichtung, Container, Images, Volumes, Netzwerke, Compose und Aufräumen."""
import getpass
import os
import shlex

from PyQt6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
                             QLineEdit, QMessageBox, QPlainTextEdit, QDialog, QPushButton, QScrollArea, QStackedWidget,
                             QTabBar, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import dockercli, dockerhub
from .cockpit import Seite, chip
from .common import Card, make_label

HUB = "✦ Docker Hub"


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


class HubSuche(QWidget):
    """Linke Seite des Hub-Reiters: Suche, Filter, Trefferliste. gewaehlt(treffer) kommt, wenn jemand „Installieren“ drückt."""
    gewaehlt = pyqtSignal(dict)
    fertig = pyqtSignal(object)

    def __init__(self, hintergrund):
        super().__init__()
        self.setObjectName("content")
        self._hintergrund = hintergrund
        self._gen = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.feld = QLineEdit()
        self.feld.setPlaceholderText("Docker Hub durchsuchen … z. B. nginx, postgres, vaultwarden")
        self.feld.returnPressed.connect(self.suchen)
        self.zeit = QTimer(self)
        self.zeit.setSingleShot(True)
        self.zeit.setInterval(700)
        self.zeit.timeout.connect(self.suchen)
        self.feld.textChanged.connect(lambda _: self.zeit.start())
        lay.addWidget(self.feld)
        reihe = QHBoxLayout()
        reihe.setSpacing(6)
        self.alle, self.offiziell = chip("Alle", True), chip("Offiziell")
        gr = QButtonGroup(self)
        for c in (self.alle, self.offiziell):
            gr.addButton(c)
            reihe.addWidget(c)
        gr.buttonClicked.connect(lambda _: self.suchen())
        reihe.addStretch()
        self.status = make_label("Gesucht wird auf hub.docker.com. Dorthin geht nur dein Suchbegriff.", "muted")
        reihe.addWidget(self.status)
        lay.addLayout(reihe)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setStyleSheet("QScrollArea { background: transparent; }")
        inner = QWidget()
        inner.setObjectName("hubListe")
        inner.setStyleSheet("QWidget#hubListe { background: transparent; }")
        self.liste = QVBoxLayout(inner)
        self.liste.setContentsMargins(0, 0, 6, 0)
        self.liste.setSpacing(4)
        self.liste.addStretch()
        sc.setWidget(inner)
        lay.addWidget(sc, 1)

    def suchen(self):
        self.zeit.stop()
        begriff = self.feld.text().strip()
        if len(begriff) < 2:
            return
        self._gen += 1
        gen, nur = self._gen, self.offiziell.isChecked()
        self.status.setText("Suche …")

        def fertig(treffer, g=gen):
            if g != self._gen:
                return
            self.zeigen(treffer)

        self._hintergrund(lambda: dockerhub.suchen(begriff, nur), fertig, "")

    def zeigen(self, treffer):
        while self.liste.count() > 1:
            w = self.liste.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.status.setText(f"{len(treffer)} Treffer" if treffer else "Nichts gefunden.")
        for t in treffer:
            z = QFrame()
            z.setObjectName("infoRow")
            r = QHBoxLayout(z)
            r.setContentsMargins(8, 8, 8, 8)
            r.setSpacing(12)
            tx = QVBoxLayout()
            tx.setSpacing(1)
            kopf = QHBoxLayout()
            kopf.setSpacing(8)
            kopf.addWidget(make_label(t["name"], "rowTitle"))
            if t["offiziell"]:
                b = make_label("OFFICIAL", "pkgBadge")
                kopf.addWidget(b)
            kopf.addStretch()
            tx.addLayout(kopf)
            tx.addWidget(make_label(t["beschreibung"] or "Keine Beschreibung", "desc"))
            r.addLayout(tx, 1)
            r.addWidget(make_label(f"★ {dockerhub.kurz(t['sterne'])}", "mono"))
            r.addWidget(make_label(f"⬇ {dockerhub.kurz(t['downloads'])}", "mono"))
            k = QPushButton("Installieren")
            k.setCursor(Qt.CursorShape.PointingHandCursor)
            k.clicked.connect(lambda _=False, tr=t: self.gewaehlt.emit(tr))
            r.addWidget(k)
            self.liste.insertWidget(self.liste.count() - 1, z)


class HubFormular(QWidget):
    """Rechte Seite: aus dem gewählten Treffer eine Compose-Datei machen, sichtbar und änderbar."""
    speichern = pyqtSignal(str, str)         # Name, Compose-Text
    starten = pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("content")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.karte = Card("Einrichten")
        self.leer = make_label("Wähle links einen Treffer mit „Installieren“, dann richtest du ihn hier ein.", "muted", True)
        self.karte.lay.addWidget(self.leer)
        self.karte.lay.addStretch()
        self.form = QWidget()
        self.form.setObjectName("hubForm")
        self.form.setStyleSheet("QWidget#hubForm { background: transparent; }")
        f = QVBoxLayout(self.form)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(8)
        self.titel = make_label("", "cardTitle", True)
        f.addWidget(self.titel)
        self.felder = {}
        for key, text, platz in (("name", "Name des Containers", "web2"), ("ports", "Ports (Rechner:Container, mehrere mit Komma)", "8081:80"),
                                 ("volumes", "Ordner (Rechner:Container)", "./html:/usr/share/nginx/html"),
                                 ("env", "Umgebung (NAME=wert, mehrere mit Komma)", "")):
            f.addWidget(make_label(text, "rowTitle", True))
            e = QLineEdit()
            e.setMinimumHeight(32)
            e.setPlaceholderText(platz)
            e.textChanged.connect(self.vorschau)
            f.addWidget(e)
            self.felder[key] = e
        f.addWidget(make_label("Nach einem Neustart", "rowTitle"))
        zeile = QHBoxLayout()
        zeile.setSpacing(6)
        self.neu_ja, self.neu_nein = chip("wieder starten", True), chip("nicht starten")
        gr = QButtonGroup(self)
        for c in (self.neu_ja, self.neu_nein):
            gr.addButton(c)
            zeile.addWidget(c)
            c.toggled.connect(lambda *_: self.vorschau())
        zeile.addStretch()
        f.addLayout(zeile)
        f.addWidget(make_label("So sieht die Compose-Datei aus", "rowTitle"))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setStyleSheet("font-family: monospace; font-size: 11px;")
        self.text.setMinimumHeight(120)
        f.addWidget(self.text, 1)
        self.fehler = make_label("", "warnText", True)
        f.addWidget(self.fehler)
        self.rolle = QScrollArea()
        self.rolle.setWidgetResizable(True)
        self.rolle.setFrameShape(QFrame.Shape.NoFrame)
        self.rolle.setStyleSheet("QScrollArea { background: transparent; }")
        self.rolle.setWidget(self.form)
        self.karte.lay.insertWidget(self.karte.lay.count() - 1, self.rolle, 1)
        self.knopfleiste = QWidget()
        self.knopfleiste.setObjectName("hubKnoepfe")
        self.knopfleiste.setStyleSheet("QWidget#hubKnoepfe { background: transparent; }")
        knoepfe = QHBoxLayout(self.knopfleiste)
        knoepfe.setContentsMargins(0, 0, 0, 0)
        self.sichern_btn = QPushButton("Compose speichern")
        self.sichern_btn.clicked.connect(lambda: self._senden(self.speichern))
        self.start_btn = QPushButton("Installieren && starten")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(lambda: self._senden(self.starten))
        knoepfe.addWidget(self.sichern_btn)
        knoepfe.addWidget(self.start_btn)
        self.karte.lay.insertWidget(self.karte.lay.count() - 1, self.knopfleiste)
        self.knopfleiste.hide()
        self.rolle.hide()
        lay.addWidget(self.karte)
        self.image, self.befehl = "", ""

    def waehlen(self, treffer):
        self.image = treffer["name"] + (":stable" if treffer["name"] == "nginx" else "")
        v = dockerhub.vorgaben(treffer["name"])
        self.befehl = v["befehl"]
        self.titel.setText(treffer["name"] + ("" if v["bekannt"] else "  ·  Port und Ordner trägst du selbst ein"))
        for e in self.felder.values():
            e.blockSignals(True)
        self.felder["name"].setText(dockerhub.standardname(treffer["name"]))
        self.felder["ports"].setText(", ".join(v["ports"]))
        self.felder["volumes"].setText(", ".join(v["volumes"]))
        self.felder["env"].setText(", ".join(v["env"]))
        for e in self.felder.values():
            e.blockSignals(False)
        self.neu_ja.setChecked(True)
        self.leer.hide()
        self.rolle.show()
        self.knopfleiste.show()
        self.vorschau()

    @staticmethod
    def _liste(text):
        return [x.strip() for x in text.split(",") if x.strip()]

    def werte(self):
        return dict(name=self.felder["name"].text().strip(), image=self.image, ports=self._liste(self.felder["ports"].text()),
                    volumes=self._liste(self.felder["volumes"].text()), env=self._liste(self.felder["env"].text()),
                    neustart="unless-stopped" if self.neu_ja.isChecked() else "no", befehl=self.befehl)

    def vorschau(self, *_):
        w = self.werte()
        try:
            self.text.setPlainText(dockerhub.compose_text(**w))
            self.fehler.setText("")
            ok = True
        except ValueError as e:
            self.text.setPlainText("")
            self.fehler.setText(str(e))
            ok = False
        self.sichern_btn.setEnabled(ok)
        self.start_btn.setEnabled(ok)

    def _senden(self, signal):
        w = self.werte()
        try:
            signal.emit(w["name"], dockerhub.compose_text(**w))
        except ValueError as e:
            self.fehler.setText(str(e))


class DockerPage(Seite):
    def __init__(self, win):
        super().__init__([("Container laufen", "–", "ok"), ("Images", "–", "info"), ("Volumes", "–", "accent"),
                          ("Netzwerke", "–", "info")])
        self.win, self._laeuft, self._zeilen = win, [], []
        self.hinweis = ("● DOCKER", "on")

        self.hilfe = Card("Docker einrichten")
        self.hilfe_text = make_label("", "value", True)
        self.hilfe.lay.addWidget(self.hilfe_text)
        self.hilfe_knoepfe = QHBoxLayout()
        self.hilfe.lay.addLayout(self.hilfe_knoepfe)
        self.hilfe.hide()
        self.body.addWidget(self.hilfe)

        # links: Reiter mit Tabelle oder Hub-Suche; rechts: Auswahl mit Aktionen oder Einrichtungsformular
        self.reiter = QTabBar()
        for name in dockercli.ANSICHTEN:
            self.reiter.addTab(name)
        self.reiter.addTab(HUB)
        self.reiter.currentChanged.connect(lambda *_: self.laden())
        self.tabelle = QTableWidget()
        self.tabelle.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabelle.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabelle.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabelle.verticalHeader().hide()
        self.tabelle.itemSelectionChanged.connect(self.auswahl_geaendert)
        self.hub = HubSuche(self._im_hintergrund)
        self.hub.gewaehlt.connect(self.hub_gewaehlt)
        self.links = QStackedWidget()
        self.links.addWidget(self.tabelle)
        self.links.addWidget(self.hub)
        linke_karte = Card()
        linke_karte.lay.addWidget(self.reiter)
        linke_karte.lay.addWidget(self.links, 1)

        self.detail = Card("Auswahl")
        self.detail_name = make_label("Nichts ausgewählt", "cardTitle", True)
        self.detail.lay.addWidget(self.detail_name)
        self.detail_box = QVBoxLayout()
        self.detail_box.setSpacing(6)
        self.detail.lay.addLayout(self.detail_box)
        self.detail.lay.addStretch()
        self.formular = HubFormular()
        self.formular.speichern.connect(self.hub_speichern)
        self.formular.starten.connect(self.hub_starten)
        self.rechts = QStackedWidget()
        self.rechts.addWidget(self.detail)
        self.rechts.addWidget(self.formular)
        self.rechts.setFixedWidth(420)
        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(linke_karte, 1)
        row.addWidget(self.rechts)
        self.body.addLayout(row, 1)

        self.aktionen = []      # (Knopf, Ansicht oder None, immer aktiv)
        for text, aktion, wo, immer, fuss in (
                ("Starten", lambda: self.container("start"), "Container", False, False),
                ("Stoppen", lambda: self.container("stop"), "Container", False, False),
                ("Neu starten", lambda: self.container("restart"), "Container", False, False),
                ("Protokoll", self.protokoll, "Container", False, False),
                ("Auslastung", self.auslastung, "Container", False, False),
                ("Image laden …", self.image_laden, "Images", False, False),
                ("Entfernen", self.entfernen, None, False, False),
                ("Compose …", self.compose, None, False, True),
                ("Aufräumen …", self.aufraeumen, None, False, True),
                ("Aktualisieren", self.laden, None, True, True)):
            if fuss:
                k = self.aktion(text, aktion, haupt=(text == "Aktualisieren"))
            else:
                k = QPushButton(text)
                if text == "Entfernen":
                    k.setObjectName("danger")
                k.clicked.connect(lambda _=False, a=aktion: a())
                self.detail_box.addWidget(k)
            self.aktionen.append((k, wo, immer))
        self.status = make_label("", "muted", True)
        self.body.addWidget(self.status)

    def auswahl_geaendert(self):
        r = self.tabelle.currentRow()
        name = self._zeilen[r][1] if 0 <= r < len(self._zeilen) else ""
        self.detail_name.setText(name or "Nichts ausgewählt")

    def hub_gewaehlt(self, treffer):
        self.formular.waehlen(treffer)

    def hub_speichern(self, name, text):
        try:
            pfad = dockerhub.speichern(name, text)
        except (OSError, ValueError) as e:
            self.status.setText("⚠ " + str(e))
            return None
        self.status.setText(f"Gespeichert: {pfad}")
        return pfad

    def hub_starten(self, name, text):
        pfad = dockerhub.zielordner(name) + "/compose.yaml"
        if os.path.exists(pfad) and QMessageBox.question(
                self, "Compose-Datei ersetzen?", f"{pfad} gibt es schon. Die Datei wird überschrieben.") != QMessageBox.StandardButton.Yes:
            return
        pfad = self.hub_speichern(name, text)
        if pfad:
            self.win.run_in_terminal(f"docker compose -f {shlex.quote(pfad)} up -d",
                                     f"„{name}“ installieren und starten?\n\nCompose-Datei: {pfad}\n\n{text}", install=False)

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
        hub = ansicht == HUB
        self.links.setCurrentIndex(1 if hub else 0)
        self.rechts.setCurrentIndex(1 if hub else 0)
        for k, wo, _ in self.aktionen:
            k.setVisible(wo is None or wo == ansicht)

        def arbeit():
            stand, text = dockercli.zustand()
            zaehl = {}
            if stand == "ok":
                for v in dockercli.ANSICHTEN:
                    zaehl[v] = dockercli.liste(v)[1]
            daten = (dockercli.ANSICHTEN[ansicht][1], zaehl[ansicht]) if ansicht in zaehl else ((), [])
            return stand, text, ansicht, daten, zaehl

        self._im_hintergrund(arbeit, self.zeigen, "Docker wird abgefragt …")

    def zeigen(self, ergebnis):
        stand, text, ansicht, (spalten, daten), zaehl = ergebnis
        if ansicht != self.reiter.tabText(self.reiter.currentIndex()):
            return
        self.einrichtung(stand, text)
        if stand == "ok":
            lauf = sum(1 for werte, _ in zaehl.get("Container", []) if len(werte) > 2 and werte[2] == "running")
            self.kacheln[0].set(f"{lauf} / {len(zaehl.get('Container', []))}", "Container laufen", "ok" if lauf else "warn")
            self.kacheln[1].set(len(zaehl.get("Images", [])), "Images", "info")
            self.kacheln[2].set(len(zaehl.get("Volumes", [])), "Volumes", "accent")
            self.kacheln[3].set(len(zaehl.get("Netzwerke", [])), "Netzwerke", "info")
            self.hinweis = ("● DOCKER LÄUFT", "on")
        else:
            for k in self.kacheln.kacheln:
                k.set("–", None, None)
            self.hinweis = ("● DOCKER AUS" if stand == "aus" else "● DOCKER FEHLT" if stand == "fehlt" else "● DOCKER-FEHLER", "warn" if stand != "fehler" else "err")
        self.win.docker_hinweis()
        if ansicht == HUB:
            self.status.setText("")
            return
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
        for k, _, immer in self.aktionen:
            k.setEnabled(stand == "ok" or immer)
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
