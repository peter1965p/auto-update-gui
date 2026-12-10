"""Server-Cockpit: laufende Server im Blick (zuerst Proxmox). Der Punkt in der Seitenleiste erscheint erst, wenn ein Server
wirklich geantwortet hat; antwortet er später nicht mehr, bleibt das Cockpit und der Status-Punkt wird rot."""
import json

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QMessageBox,
                             QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import ai, proxmox
from .cockpit import Seite, chip
from .common import Card, cfg, make_label
from .docker_page import _Aufgabe


def alle_server():
    return proxmox.server_laden(cfg)


def gesehen():
    """Mindestens ein Server hat schon einmal geantwortet: dann gibt es das Cockpit."""
    return any(s.get("gesehen") for s in alle_server())


def client_fuer(server):
    geheimnis = ai.key_load(proxmox.geheimnis_name(server["name"]))
    if not geheimnis:
        raise proxmox.ProxmoxFehler("Das Token-Geheimnis fehlt im Schlüsselbund. Verbinde den Server neu.")
    return proxmox.Client(server["host"], server["port"], server["token_id"], geheimnis, server.get("fingerabdruck", ""))


def als_gesehen_merken(name):
    liste = alle_server()
    for s in liste:
        if s["name"] == name and not s.get("gesehen"):
            s["gesehen"] = True
            proxmox.server_speichern(cfg, liste)


class ServerDialog(QDialog):
    """Server verbinden: Adresse, Token, Fingerabdruck bestätigen, Verbindung prüfen, speichern."""
    verbunden = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("root")
        self.setWindowTitle("Server verbinden")
        self.setMinimumSize(560, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(make_label("Proxmox-Server verbinden", "h1"))
        lay.addWidget(make_label(
            "In Proxmox: Datacenter → Berechtigungen → API-Token → Hinzufügen. Zum Ansehen reicht die Rolle PVEAuditor, "
            "zum Starten und Stoppen braucht der Token PVEVMAdmin. Das Passwort deines Proxmox-Kontos wird nie gebraucht.", "desc", True))
        self.felder = {}
        for key, text, platz, geheim in (("name", "Name (so heißt er hier)", "pve", False), ("host", "Adresse", "192.168.178.210", False),
                                         ("port", "Port", "8006", False), ("token_id", "Token-ID", "root@pam!sysupdate", False),
                                         ("secret", "Token-Geheimnis", "", True)):
            lay.addWidget(make_label(text, "rowTitle"))
            e = QLineEdit()
            e.setPlaceholderText(platz)
            if geheim:
                e.setEchoMode(QLineEdit.EchoMode.Password)
            lay.addWidget(e)
            self.felder[key] = e
        self.felder["port"].setText("8006")
        self.meldung = make_label("", "warnText", True)
        lay.addWidget(self.meldung)
        row = QHBoxLayout()
        row.addStretch()
        b = QPushButton("Abbrechen")
        b.clicked.connect(self.reject)
        row.addWidget(b)
        self.ok = QPushButton("Verbinden")
        self.ok.setObjectName("primary")
        self.ok.clicked.connect(self.verbinden)
        row.addWidget(self.ok)
        lay.addLayout(row)

    def verbinden(self):
        f = {k: e.text().strip() for k, e in self.felder.items()}
        try:
            port = int(f["port"])
        except ValueError:
            port = 0
        fehler = proxmox.pruefen(f["host"], port, f["token_id"])
        if not proxmox.NAME.fullmatch(f["name"]):
            fehler.append("Der Name darf Buchstaben, Ziffern, Leerzeichen, Punkt und Strich enthalten.")
        if not f["secret"]:
            fehler.append("Das Token-Geheimnis fehlt.")
        if any(s["name"] == f["name"] for s in alle_server()):
            fehler.append("Diesen Namen gibt es schon.")
        if fehler:
            self.meldung.setText("\n".join(fehler))
            return
        self.meldung.setText("Verbinde …")
        self.ok.setEnabled(False)
        try:
            fp = proxmox.fingerabdruck(f["host"], port)
        except proxmox.ProxmoxFehler as e:
            self.meldung.setText(str(e))
            self.ok.setEnabled(True)
            return
        if not proxmox.vertraut(f["host"], port) and QMessageBox.question(self, "Zertifikat vertrauen?",
                                f"Der Server stellt sich mit diesem Fingerabdruck vor:\n\n{fp}\n\n"
                                "Vergleiche ihn mit Proxmox (Knoten → System → Zertifikate). Stimmt er, merkt sich das Tool ihn; "
                                "ändert er sich später, wird die Verbindung abgelehnt.") != QMessageBox.StandardButton.Yes:
            self.meldung.setText("Abgebrochen.")
            self.ok.setEnabled(True)
            return
        try:
            version = proxmox.Client(f["host"], port, f["token_id"], f["secret"], fp).version()
        except proxmox.ProxmoxFehler as e:
            self.meldung.setText(str(e))
            self.ok.setEnabled(True)
            return
        try:
            ai.key_save(proxmox.geheimnis_name(f["name"]), f["secret"])
        except ai.KiFehler as e:
            self.meldung.setText(str(e))
            self.ok.setEnabled(True)
            return
        liste = alle_server()
        liste.append(dict(name=f["name"], host=f["host"], port=port, token_id=f["token_id"], fingerabdruck=fp, gesehen=True, version=version))
        proxmox.server_speichern(cfg, liste)
        self.verbunden.emit(f["name"])
        self.accept()


class ServerPage(Seite):
    """Kacheln, links der Knoten mit Balken, rechts die Gäste (Container und VMs) mit Start, Neustart, Stopp."""
    zustand_geaendert = pyqtSignal(str, str, int, int)     # Chip-Text, Zustand, laufende, alle

    def __init__(self, win):
        super().__init__([("Knoten", "–", "ok"), ("CPU-Last", "–", "accent"), ("Arbeitsspeicher", "–", "info"),
                          ("Container und VMs laufen", "–", "ok")])
        self.win = win
        self._laeuft = []
        self.aktuell = None          # gewählter Server (dict)
        self.stand = None
        self.hinweis = ("● SERVER", "on")

        self.wahl = QHBoxLayout()
        self.wahl.setSpacing(6)
        self.gruppe = QButtonGroup(self)
        self.gruppe.setExclusive(True)
        self.body.addLayout(self.wahl)

        self.knoten = Card("Knoten")
        self.k_adresse = make_label("", "mono")
        self.knoten.lay.addWidget(self.k_adresse)
        self.balken = {}
        for key, text in (("cpu", "CPU"), ("ram", "Arbeitsspeicher"), ("platte", "Root-Platte")):
            l = make_label(text, "desc")
            b = QProgressBar()
            b.setRange(0, 100)
            b.setTextVisible(False)
            self.knoten.lay.addWidget(l)
            self.knoten.lay.addWidget(b)
            self.balken[key] = (l, b)
        self.k_hinweis = make_label("", "warnText", True)
        self.knoten.lay.addWidget(self.k_hinweis)
        self.oberflaeche = QPushButton("Proxmox-Oberfläche öffnen ↗")
        self.oberflaeche.clicked.connect(self.oberflaeche_oeffnen)
        self.knoten.lay.addWidget(self.oberflaeche)
        self.knoten.lay.addStretch()
        self.knoten.setFixedWidth(340)

        self.gaeste = Card("Container und VMs")
        self.tabelle = QTableWidget()
        self.tabelle.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tabelle.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabelle.verticalHeader().hide()
        self.tabelle.setColumnCount(8)
        self.tabelle.setHorizontalHeaderLabels(["", "ID", "Name", "Typ", "CPU", "RAM", "Laufzeit", ""])
        self.tabelle.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tabelle.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.gaeste.lay.addWidget(self.tabelle, 1)
        self.status = make_label("", "muted", True)
        self.gaeste.lay.addWidget(self.status)

        row = QHBoxLayout()
        row.setSpacing(14)
        row.addWidget(self.knoten)
        row.addWidget(self.gaeste, 1)
        self.body.addLayout(row, 1)

        self.aktion("Server verwalten", self.verwalten)
        self.aktion("Server hinzufügen", self.hinzufuegen)
        self.neu_btn = self.aktion("Neu laden", self.laden, haupt=True)

        self.timer = QTimer(self)
        self.timer.setInterval(10_000)
        self.timer.timeout.connect(self.laden)

    # ---- Anzeige ein- und ausschalten
    def showEvent(self, e):
        self.neu_aufbauen()
        self.timer.start()
        self.laden()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def neu_aufbauen(self):
        while self.wahl.count():
            w = self.wahl.takeAt(0).widget()
            if w:
                self.gruppe.removeButton(w)
                w.deleteLater()
        liste = alle_server()
        if self.aktuell is None or self.aktuell["name"] not in [s["name"] for s in liste]:
            self.aktuell = liste[0] if liste else None
        for s in liste:
            c = chip(s["name"], self.aktuell is not None and s["name"] == self.aktuell["name"])
            c.clicked.connect(lambda _=False, srv=s: self.waehlen(srv))
            self.gruppe.addButton(c)
            self.wahl.addWidget(c)
        self.wahl.addStretch()

    def waehlen(self, server):
        self.aktuell = server
        self.laden()

    # ---- Laden
    def _im_hintergrund(self, arbeit, fertig):
        a = _Aufgabe(arbeit)
        self._laeuft.append(a.signale)

        def ende(ergebnis):
            if a.signale in self._laeuft:
                self._laeuft.remove(a.signale)
            ok, wert = ergebnis
            fertig(ok, wert)

        a.signale.fertig.connect(ende)
        from PyQt6.QtCore import QThreadPool
        QThreadPool.globalInstance().start(a)

    def laden(self):
        if not self.aktuell:
            self.zeige_fehler("Noch kein Server verbunden.")
            return
        server = self.aktuell

        def arbeit():
            c = client_fuer(server)
            return proxmox.zusammenfassen(c, c.version())

        self._im_hintergrund(arbeit, lambda ok, wert, s=server: self.zeige(ok, wert, s))

    def zeige_fehler(self, text):
        self.hinweis = ("● ALARM", "err")
        self.status.setText("⚠ " + text)
        self.zustand_geaendert.emit(*self.hinweis, 0, 0)

    def zeige(self, ok, wert, server):
        if server is not self.aktuell:
            return
        if not ok:
            for k in self.kacheln.kacheln:
                k.set("–", None, "err")
            self.kacheln[0].set("offline", "Knoten antwortet nicht", "err")
            self.zeige_fehler(wert)
            return
        st = self.stand = wert
        als_gesehen_merken(server["name"])
        self.status.setText("")
        self.k_adresse.setText(f"{server['host']}:{server['port']}  ·  pve-manager {st['version']}")
        tone = {"on": "ok", "warn": "warn", "err": "err"}[st["zustand"]]
        self.kacheln[0].set(st["node"], f"Proxmox-Knoten · pve-manager {st['version']}", tone)
        self.kacheln[1].set(f"{st['cpu']:.1%}".replace(".", ","), "CPU-Last", "err" if st["cpu"] >= proxmox.GRENZE_ALARM else "warn" if st["cpu"] >= proxmox.GRENZE_WARN else "accent")
        self.kacheln[2].set(proxmox.bytes_text(st["ram_benutzt"]), f"Arbeitsspeicher von {proxmox.bytes_text(st['ram_gesamt'])}", "info")
        self.kacheln[3].set(f"{st['laufen']} / {len(st['gaeste'])}", "Container und VMs laufen", "ok" if st["laufen"] else "warn")
        for key, (l, b) in self.balken.items():
            w = {"cpu": st["cpu"], "ram": proxmox.anteil(st["ram_benutzt"], st["ram_gesamt"]),
                 "platte": proxmox.anteil(st["platte_benutzt"], st["platte_gesamt"])}[key]
            b.setValue(min(100, int(w * 100)))
            extra = {"cpu": f"{w:.1%}", "ram": f"{proxmox.bytes_text(st['ram_benutzt'])} / {proxmox.bytes_text(st['ram_gesamt'])}",
                     "platte": f"{proxmox.bytes_text(st['platte_benutzt'])} / {proxmox.bytes_text(st['platte_gesamt'])}"}[key]
            l.setText({"cpu": "CPU", "ram": "Arbeitsspeicher", "platte": "Root-Platte"}[key] + "   " + extra.replace(".", ","))
        self.k_hinweis.setText("Achtung: " + ", ".join(st["gruende"]) if st["gruende"] else "")
        self.hinweis = ({"on": "● SYSTEM IDLE", "warn": "● ACHTUNG", "err": "● ALARM"}[st["zustand"]], st["zustand"])
        self.fuelle(st, server)
        self.zustand_geaendert.emit(*self.hinweis, st["laufen"], len(st["gaeste"]))

    def fuelle(self, st, server):
        t = self.tabelle
        t.setRowCount(len(st["gaeste"]))
        for r, g in enumerate(st["gaeste"]):
            led = QTableWidgetItem("●")
            led.setForeground(Qt.GlobalColor.green if g["laeuft"] else Qt.GlobalColor.gray)
            t.setItem(r, 0, led)
            t.setItem(r, 1, QTableWidgetItem(str(g["id"])))
            name = QPushButton(g["name"] + " ↗")
            name.setObjectName("flat")
            name.setCursor(Qt.CursorShape.PointingHandCursor)
            name.setStyleSheet("text-align: left;")
            name.setToolTip("Öffnet die Konsole dieser Instanz in der Proxmox-Oberfläche")
            name.clicked.connect(lambda _=False, g=g, s=server: QDesktopServices.openUrl(QUrl(proxmox.instanz_link(s["host"], s["port"], g["art"], g["id"]))))
            t.setCellWidget(r, 2, name)
            t.setItem(r, 3, QTableWidgetItem("Container" if g["art"] == "lxc" else "VM"))
            t.setItem(r, 4, QTableWidgetItem(f"{g['cpu']:.1%}".replace(".", ",") if g["laeuft"] else "–"))
            t.setItem(r, 5, QTableWidgetItem(f"{proxmox.bytes_text(g['ram'])} / {proxmox.bytes_text(g['ram_max'])}" if g["laeuft"] else "–"))
            t.setItem(r, 6, QTableWidgetItem(proxmox.dauer(g["laufzeit"]) if g["laeuft"] else "aus"))
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 2, 0, 2)
            h.setSpacing(6)
            for text, was, gefahr in ((("Neustart", "neustart", False), ("Stopp", "stop", True)) if g["laeuft"] else (("Start", "start", False),)):
                b = QPushButton(text)
                if gefahr:
                    b.setObjectName("danger")
                b.clicked.connect(lambda _=False, g=g, w=was, s=server: self.aktion_ausfuehren(s, g, w))
                h.addWidget(b)
            t.setCellWidget(r, 7, box)
            t.setRowHeight(r, 44)

    # ---- Aktionen
    def aktion_ausfuehren(self, server, g, was):
        text = {"start": "starten", "stop": "herunterfahren", "neustart": "neu starten"}[was]
        if QMessageBox.question(self, "Server", f"{'Container' if g['art'] == 'lxc' else 'VM'} {g['id']} „{g['name']}“ {text}?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.status.setText(f"{g['name']}: {text} …")

        def arbeit():
            c = client_fuer(server)
            c.aktion(self.stand["node"], g["art"], g["id"], was)
            return True

        def fertig(ok, wert):
            self.status.setText("" if ok else "⚠ " + wert)
            QTimer.singleShot(2500, self.laden)

        self._im_hintergrund(arbeit, fertig)

    def oberflaeche_oeffnen(self):
        if self.aktuell:
            QDesktopServices.openUrl(QUrl(proxmox.oberflaeche_link(self.aktuell["host"], self.aktuell["port"])))

    def hinzufuegen(self):
        d = ServerDialog(self)
        d.verbunden.connect(lambda name: (self.win.server_verbunden(name)))
        d.exec()

    def verwalten(self):
        if not self.aktuell:
            return self.hinzufuegen()
        a = QMessageBox(self)
        a.setWindowTitle("Server verwalten")
        a.setText(f"„{self.aktuell['name']}“ ({self.aktuell['host']}:{self.aktuell['port']})")
        weg = a.addButton("Server entfernen", QMessageBox.ButtonRole.DestructiveRole)
        a.addButton("Schließen", QMessageBox.ButtonRole.RejectRole)
        a.exec()
        if a.clickedButton() is weg and QMessageBox.question(
                self, "Entfernen", f"„{self.aktuell['name']}“ aus dem Cockpit entfernen? Der Server selbst bleibt unberührt.") \
                == QMessageBox.StandardButton.Yes:
            name = self.aktuell["name"]
            proxmox.server_speichern(cfg, [s for s in alle_server() if s["name"] != name])
            ai.key_delete(proxmox.geheimnis_name(name))
            self.aktuell = None
            self.win.server_verbunden(None)
            self.neu_aufbauen()
            self.laden()
