"""Fenster zur Heimserver-Einrichtung: Passwort, Schritte mit Häkchen, Fortschritt – ohne Konsole."""
import os
import re
import sys

from PyQt6.QtCore import QProcess, Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QApplication, QDialog, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox,
                             QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from . import serversetup
from .common import make_label
from .tuxbar import TuxBar

STEUERUNG = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PROZENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%\s*$")


def _stil(widget, zustand):
    widget.setProperty("state", zustand)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ServerDialog(QDialog):
    def __init__(self, argumente, parent=None):
        super().__init__(parent)
        self.argumente = list(argumente)
        self.s3 = "--s3" in self.argumente
        self.heimnetz = "--heimnetz" in self.argumente
        self.proc = None
        self.aktiv = None
        self.fehlertext = None
        self._rest = ""
        self.setWindowTitle("Visual Death SysUpdate – Heimserver")
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        self.titel = make_label("Heimserver einrichten", "h1")
        lay.addWidget(self.titel)

        # Seite 1: Passwort
        self.eingabe = QWidget()
        e = QVBoxLayout(self.eingabe)
        e.setContentsMargins(0, 0, 0, 0)
        e.addWidget(make_label("Proxmox wird jetzt in einer virtuellen Maschine installiert"
                               + (", darin ein eigener S3-Speicher" if self.s3 else "")
                               + ". Das dauert meist 15 bis 30 Minuten und läuft von allein.", "muted", True))
        e.addWidget(make_label("Vergib ein Passwort für die Proxmox-Oberfläche (Benutzer „root“). "
                               "Merke es dir gut.", "rowTitle", True))
        self.pw1, self.pw2 = QLineEdit(), QLineEdit()
        for feld, text in ((self.pw1, "Passwort (mindestens 8 Zeichen)"), (self.pw2, "Passwort wiederholen")):
            feld.setEchoMode(QLineEdit.EchoMode.Password)
            feld.setPlaceholderText(text)
            feld.textChanged.connect(lambda *_: self._pruefen())
            e.addWidget(feld)
        self.hinweis = make_label("", "muted", True)
        e.addWidget(self.hinweis)
        lay.addWidget(self.eingabe)

        # Seite 2: Ablauf
        self.ablauf = QWidget()
        a = QVBoxLayout(self.ablauf)
        a.setContentsMargins(0, 0, 0, 0)
        a.setSpacing(10)
        gitter = QGridLayout()
        gitter.setHorizontalSpacing(12)
        gitter.setVerticalSpacing(8)
        gitter.setColumnStretch(1, 1)
        self.punkte = {}
        for i, (marke, text) in enumerate(serversetup.schritte(self.s3)):
            punkt = make_label(str(i + 1), "badge")
            punkt.setFixedSize(34, 34)
            punkt.setAlignment(Qt.AlignmentFlag.AlignCenter)
            name = make_label(text, "rowTitle")
            gitter.addWidget(punkt, i, 0)
            gitter.addWidget(name, i, 1)
            gitter.setRowMinimumHeight(i, 34)
            self.punkte[marke] = (punkt, str(i + 1))
        a.addLayout(gitter)
        self.balken = TuxBar()
        a.addWidget(self.balken)
        self.stand = make_label("", "muted", True)
        self.stand.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        a.addWidget(self.stand)
        self.protokoll = QPlainTextEdit()
        self.protokoll.setReadOnly(True)
        self.protokoll.setMaximumBlockCount(2000)
        self.protokoll.setMinimumHeight(180)
        self.protokoll.hide()
        a.addWidget(self.protokoll)
        self.ablauf.hide()
        lay.addWidget(self.ablauf)
        lay.addStretch()

        reihe = QHBoxLayout()
        self.b_protokoll = QPushButton("Protokoll anzeigen")
        self.b_protokoll.clicked.connect(self._protokoll_umschalten)
        self.b_protokoll.hide()
        self.b_web = QPushButton("Proxmox öffnen")
        self.b_web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"https://127.0.0.1:{serversetup.PORT_WEB}")))
        self.b_web.hide()
        self.b_zugang = QPushButton("S3-Zugang öffnen")
        self.b_zugang.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(serversetup.KONFIG / "s3-zugang.txt"))))
        self.b_zugang.hide()
        self.b_ende = QPushButton("Abbrechen")
        self.b_ende.clicked.connect(self.close)
        self.b_start = QPushButton("Einrichten")
        self.b_start.setObjectName("primary")
        self.b_start.clicked.connect(self.starten)
        self.b_start.setEnabled(False)
        reihe.addWidget(self.b_protokoll)
        reihe.addStretch()
        for knopf in (self.b_web, self.b_zugang, self.b_ende, self.b_start):
            reihe.addWidget(knopf)
        lay.addLayout(reihe)
        self.pw1.setFocus()

    def _pruefen(self):
        fehler = serversetup.passwort_fehler(self.pw1.text(), self.pw2.text())
        self.hinweis.setText(fehler or "✓ Passt." if self.pw1.text() else "")
        self.b_start.setEnabled(fehler is None)

    def _protokoll_umschalten(self):
        zeigen = self.protokoll.isHidden()
        self.protokoll.setVisible(zeigen)
        self.b_protokoll.setText("Protokoll ausblenden" if zeigen else "Protokoll anzeigen")
        self.adjustSize()

    # --- Ablauf ---
    def befehl(self):
        return sys.executable, ["-u", "-m", "softcenter.serversetup", *self.argumente, "--gui", "--passwort-stdin"]

    def starten(self):
        passwort = self.pw1.text()
        if serversetup.passwort_fehler(passwort, self.pw2.text()):
            return
        self.pw1.clear()
        self.pw2.clear()
        self.eingabe.hide()
        self.b_start.hide()
        self.ablauf.show()
        self.b_protokoll.show()
        self.balken.setRange(0, 0)
        self.balken.set_mode("run")
        self.proc = QProcess(self)
        umgebung = self.proc.processEnvironment()
        if umgebung.isEmpty():
            umgebung = umgebung.systemEnvironment()
        umgebung.insert("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.proc.setProcessEnvironment(umgebung)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._lesen)
        self.proc.finished.connect(self._fertig)
        self.proc.errorOccurred.connect(self._startfehler)
        QApplication.instance().aboutToQuit.connect(self._abbrechen_und_warten)
        programm, argumente = self.befehl()
        self.proc.start(programm, argumente)
        self.proc.write((passwort + "\n").encode())    # nie über die Befehlszeile
        self.proc.closeWriteChannel()
        self.adjustSize()

    def _lesen(self):
        self.verarbeiten(bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace"))

    def verarbeiten(self, text):
        """Ausgabe der Einrichtung zeilenweise auswerten; Zeilen enden auch mit \\r (Fortschritt von curl)."""
        teile = re.split(r"[\r\n]", self._rest + text)
        self._rest = teile.pop()
        for zeile in teile:
            self.zeile(STEUERUNG.sub("", zeile).rstrip())

    def zeile(self, z):
        if not z:
            return
        if z.startswith("@SCHRITT "):
            self.schritt(z.split()[1])
        elif z.startswith("@INFO "):
            self.stand.setText(z[6:])
        elif z == "@FEHLER":
            self.fehlertext = []
        elif (m := PROZENT.search(z)) and self.aktiv == "download":
            prozent = float(m.group(1).replace(",", "."))
            self.balken.setRange(0, 100)
            self.balken.setValue(int(prozent))
            self.stand.setText(f"{int(prozent)} % geladen")
        else:
            self.protokoll.appendPlainText(z)
            if self.fehlertext is not None:
                self.fehlertext.append(z)

    def _setze(self, marke, zustand):
        punkt, nummer = self.punkte[marke]
        punkt.setText({"done": "✓", "failed": "✕"}.get(zustand, nummer))
        _stil(punkt, zustand)

    def schritt(self, marke):
        """Ein neuer Schritt beginnt: alle davor sind erledigt."""
        for andere in self.punkte:
            if andere == marke:
                break
            self._setze(andere, "done")
        self.aktiv = marke if marke in self.punkte else None
        if self.aktiv:
            self._setze(marke, "active")
        self.balken.setRange(0, 0)
        self.stand.setText("Proxmox installiert sich selbst, meist 5 bis 15 Minuten." if marke == "installation" else "")

    def _startfehler(self, fehler):
        if fehler == QProcess.ProcessError.FailedToStart:
            self.zeile("@FEHLER")
            self.zeile("Die Einrichtung ließ sich nicht starten.")
            self._fertig(1)

    def _fertig(self, code, *_):
        if self.proc is None:
            return
        self.verarbeiten("\n")
        self.proc = None
        self.balken.setRange(0, 1)
        self.balken.setValue(1 if code == 0 else 0)
        self.balken.set_mode("fertig" if code == 0 else "fehler")
        self.b_ende.setText("Schließen")
        if code == 0:
            for marke in self.punkte:
                self._setze(marke, "done")
            self.titel.setText("Dein Heimserver läuft")
            wo = serversetup.lan_adresse() if self.heimnetz else "127.0.0.1"
            self.stand.setText(f"Proxmox: https://{wo}:{serversetup.PORT_WEB} – Benutzer root, dein Passwort. "
                               "Die Zertifikatswarnung im Browser ist normal."
                               + (f"\nS3: http://{wo}:{serversetup.PORT_S3} – Schreiben und Lesen wurde getestet."
                                  if self.s3 else ""))
            self.b_web.show()
            self.b_zugang.setVisible(self.s3)
        else:
            if self.aktiv:
                self._setze(self.aktiv, "failed")
            self.titel.setText("Das hat nicht geklappt")
            self.stand.setText("\n".join(self.fehlertext or ["Die Einrichtung wurde beendet. Details im Protokoll."]))
        self.adjustSize()

    # --- Abbrechen ---
    def _abbrechen_und_warten(self):
        if self.proc is not None:
            self.proc.terminate()
            self.proc.waitForFinished(20000)

    def reject(self):
        if self.proc is not None:
            frage = ("Die Einrichtung läuft noch. Wirklich abbrechen?\n\nEine halb installierte virtuelle Maschine "
                     "wird wieder entfernt.")
            if QMessageBox.question(self, "Abbrechen?", frage) != QMessageBox.StandardButton.Yes:
                return
            if self.proc is not None:
                self.stand.setText("Wird abgebrochen und aufgeräumt …")
                self.proc.terminate()
            return
        super().reject()


def oeffnen(parent, argumente):
    dlg = ServerDialog(argumente, parent)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.show()
    return dlg
