"""Oberfläche der Reparatur: KI wählen oder einrichten, Ablauf mit Protokoll, Diff zur Freigabe, Installation im Terminal."""
import json

from pathlib import Path

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton

from . import ai, autopilot, repair
from .common import Card, OptionRow, make_label
from .security import TRACKER_URL, TrackerWorker, _scroll_body


class AiSetupDialog(QDialog):
    """Zeigt, welche KI bereit ist, und nimmt einen API-Schlüssel entgegen (Schlüsselbund, sonst Datei nur für dich lesbar)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("root")
        self.setWindowTitle("KI einrichten")
        self.resize(560, 520)
        outer, lay = _scroll_body(self)
        lay.addWidget(make_label("KI einrichten", "h1"))
        lay.addWidget(make_label("Die Reparatur braucht eine KI. Die App nimmt zuerst dein Claude-Abo, dann einen API-Schlüssel, "
                                 "dann ein lokales Modell. Der Quelltext des Pakets geht dabei an den gewählten Anbieter.", "desc", True))
        c = Card("Was bereit ist")
        lay.addWidget(c)
        for _i, name, ok, hint in ai.status():
            c.lay.addWidget(make_label(("✓ " if ok else "✗ ") + name + " – " + hint, "value" if ok else "muted", True))
        c.lay.addWidget(make_label("Claude-Abo: im Terminal „claude auth login“, danach ist es hier bereit. Lokal: Ollama starten.", "desc", True))
        c = Card("API-Schlüssel eintragen")
        lay.addWidget(c)
        self.kind = QComboBox()
        self.kind.addItem("Anthropic", "anthropic")
        self.kind.addItem("OpenAI-kompatibel (eigene Adresse und Modell)", "openai")
        self.kind.currentIndexChanged.connect(self._kind)
        c.lay.addWidget(self.kind)
        self.url = QLineEdit(ai.einstellung("openai_url", ai.OPENAI_URL))
        self.model = QLineEdit(ai.einstellung("openai_modell"))
        self.model.setPlaceholderText("Modellname")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("API-Schlüssel")
        for w in (self.url, self.model, self.key):
            c.lay.addWidget(w)
        c.lay.addWidget(make_label("Gespeichert wird im " + ai.key_backend() + ", nie in den Einstellungen.", "desc", True))
        self.msg = make_label("", "muted", True)
        c.lay.addWidget(self.msg)
        row = QHBoxLayout()
        lay.addLayout(row)
        row.addStretch()
        b = QPushButton("Schließen")
        b.clicked.connect(self.accept)
        row.addWidget(b)
        self.save_b = QPushButton("Schlüssel speichern")
        self.save_b.setObjectName("primary")
        self.save_b.clicked.connect(self.save)
        row.addWidget(self.save_b)
        self._kind()

    def _kind(self):
        openai = self.kind.currentData() == "openai"
        self.url.setVisible(openai)
        self.model.setVisible(openai)

    def save(self):
        name = self.kind.currentData()
        try:
            if name == "openai":
                if not self.model.text().strip():
                    raise ai.KiFehler("Bitte den Modellnamen eintragen.")
                if not self.url.text().strip().startswith(("https://", "http://127.0.0.1", "http://localhost")):
                    raise ai.KiFehler("Die Adresse muss mit https:// beginnen.")
            ai.key_save(name, self.key.text())
            if name == "openai":
                ai.speichere_einstellung("openai_url", self.url.text().strip())
                ai.speichere_einstellung("openai_modell", self.model.text().strip())
            self.key.clear()
            self.msg.setText("Gespeichert.")
            ai.speichere_einstellung("anbieter", "auto")
        except (ai.KiFehler, OSError) as e:
            self.msg.setText(str(e))


class AutopilotWorker(QObject):
    """Ein Lauf des Sicherheits-Autopiloten im Hintergrund (siehe autopilot.py)."""
    done = pyqtSignal(object)

    def __init__(self, items):
        super().__init__()
        self.items, self.cancel = items, False

    def run(self):
        try:
            data = TrackerWorker.cache or json.loads(repair.fetch_text(TRACKER_URL, limit=8_000_000, timeout=30))
            sm = autopilot.run(self.items, data, abbruch=lambda: self.cancel)
        except Exception as e:      # nichts darf die App mitreißen
            sm = dict(geschlossen=[], bereit=[], unklar=[], fehler=[], keine_ki=False, error=str(e))
        self.done.emit(sm)


class RepairWorker(QObject):
    log = pyqtSignal(str)
    step = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str, object)       # Text, KeinFix oder None

    def __init__(self, pkg, anbieter, skip_pgp):
        super().__init__()
        self.pkg, self.anbieter, self.skip_pgp, self.cancel = pkg, anbieter, skip_pgp, False

    def run(self):
        try:
            data = TrackerWorker.cache
            if data is None:
                data = json.loads(repair.fetch_text(TRACKER_URL, limit=8_000_000, timeout=30))
            res = repair.repair(self.pkg, data, self.log.emit, self.step.emit, self.anbieter, self.skip_pgp, lambda: self.cancel)
            self.done.emit(res)
        except repair.Abbruch:
            self.failed.emit("Abgebrochen.", None)
        except repair.KeinFix as e:
            self.failed.emit(str(e), e)
        except (repair.Fehler, ai.KiFehler) as e:
            self.failed.emit(str(e), None)
        except Exception as e:      # nichts darf die App mitreißen
            self.failed.emit(f"Unerwarteter Fehler: {e}", None)


class RepairDialog(QDialog):
    """Ein Paket reparieren: holt den Quelltext, lässt die KI den Fix schreiben, baut, zeigt den Diff und installiert erst nach Freigabe."""

    def __init__(self, parent, assessment, host, ready=None):
        super().__init__(parent)
        self.host, self.pkg = host, assessment["item"]["name"]
        self.thread = self.worker = self.result = None
        self.closed_now = False
        self.setObjectName("root")
        self.setWindowTitle(f"{self.pkg} reparieren")
        self.resize(760, 720)
        outer, lay = _scroll_body(self)
        lay.addWidget(make_label(f"„{self.pkg}“ reparieren", "h1"))
        lay.addWidget(make_label(
            "Statt das Paket zu entfernen, holt die App den Quelltext, lässt eine KI den Fehler beheben und baut daraus ein neues Paket "
            "mit gleicher Versionsnummer. Du siehst den Diff und das Ergebnis der Tests; installiert wird erst nach deiner Bestätigung, "
            "mit Schnappschuss. Kommt von Arch ein Fix, ersetzt er das selbst gebaute Paket beim normalen Update. "
            "Hinweis: arch-audit vergleicht nur Versionen und meldet das Paket deshalb weiter.", "desc", True))
        if assessment["needed"]:
            lay.addWidget(make_label(
                f"⚠ {assessment['needed']} Paket{'e' if assessment['needed'] != 1 else ''} brauchen „{self.pkg}“. Ein fehlerhafter Fix kann sie "
                "beeinträchtigen. Deshalb: Diff genau lesen, und die App legt vor der Installation einen Snapper-Schnappschuss an, wenn "
                "Snapper da ist.", "warnText", True))
        c = Card("KI")
        lay.addWidget(c)
        row = QHBoxLayout()
        c.lay.addLayout(row)
        self.ki_label = make_label("", "value", True)
        row.addWidget(self.ki_label, 1)
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self.ki_changed)
        row.addWidget(self.combo)
        b = QPushButton("KI einrichten …")
        b.clicked.connect(self.setup)
        row.addWidget(b)
        self.fill_ki()
        c = Card("Ablauf")
        lay.addWidget(c)
        self.step_label = make_label("Noch nicht gestartet.", "value", True)
        c.lay.addWidget(self.step_label)
        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        self.logbox.setMinimumHeight(170)
        c.lay.addWidget(self.logbox)
        self.skip_row = OptionRow("Signaturprüfung des Quelltexts überspringen",
                                  "Nur nötig, wenn der Signaturschlüssel fehlt. Die Prüfsummen bleiben aktiv.")
        self.skip = self.skip_row.toggle
        self.skip_row.setVisible(False)
        c.lay.addWidget(self.skip_row)
        self.result_card = Card("Ergebnis")
        self.result_card.setVisible(False)
        lay.addWidget(self.result_card)
        self.result_label = make_label("", "value", True)
        self.result_card.lay.addWidget(self.result_label)
        self.diffbox = QPlainTextEdit()
        self.diffbox.setReadOnly(True)
        self.diffbox.setMinimumHeight(220)
        self.diffbox.setStyleSheet("font-family: monospace;")
        self.result_card.lay.addWidget(self.diffbox)
        row = QHBoxLayout()
        lay.addLayout(row)
        row.addStretch()
        self.close_b = QPushButton("Schließen")
        self.close_b.clicked.connect(self.reject)
        row.addWidget(self.close_b)
        self.start_b = QPushButton("Reparatur starten")
        self.start_b.setObjectName("primary")
        self.start_b.clicked.connect(self.start)
        row.addWidget(self.start_b)
        self.install_b = QPushButton("Installieren …")
        self.install_b.setObjectName("primary")
        self.install_b.setVisible(False)
        self.install_b.clicked.connect(self.install)
        row.addWidget(self.install_b)
        if ready:       # vom Autopiloten gebaut: gleich Diff und Installation zeigen
            self.logbox.setPlainText(f"Vom Sicherheits-Autopiloten am {ready.get('date', '?')} gebaut.")
            self.on_done(dict(diff=ready["diff"], pkgfile=Path(ready["pkgfile"]), source=ready["source"], ki=ready["ki"],
                              version=ready["version"]))

    # --- KI
    def fill_ki(self):
        self.combo.blockSignals(True)
        self.combo.clear()
        stat = ai.status()
        self.combo.addItem("Automatisch", "auto")
        for i, name, ok, _h in stat:
            if ok:
                self.combo.addItem(name, i)
        fest = ai.einstellung("anbieter", "auto")
        k = self.combo.findData(fest)
        self.combo.setCurrentIndex(k if k >= 0 else 0)
        self.combo.blockSignals(False)
        self.chosen = ai.waehle(stat)
        if self.chosen:
            self.ki_label.setText("Benutzt wird: " + ai.name_von(self.chosen) + ".")
        else:
            self.ki_label.setText("Keine KI bereit. Melde Claude Code an, starte Ollama oder trage einen API-Schlüssel ein.")

    def ki_changed(self):
        ai.speichere_einstellung("anbieter", self.combo.currentData())
        self.fill_ki()

    def setup(self):
        AiSetupDialog(self).exec()
        self.fill_ki()

    # --- Ablauf
    def start(self):
        if not self.chosen:
            self.step_label.setText("Keine KI bereit – bitte zuerst „KI einrichten …“.")
            return
        self.logbox.clear()
        self.result_card.setVisible(False)
        self.install_b.setVisible(False)
        self.start_b.setEnabled(False)
        self.combo.setEnabled(False)
        self.close_b.setText("Abbrechen")
        self.thread = QThread(self)
        self.worker = RepairWorker(self.pkg, self.chosen, self.skip.isChecked())
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.log.connect(self.logbox.appendPlainText)
        self.worker.step.connect(lambda t: self.step_label.setText(t + " …"))
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.thread.start()

    def stop_thread(self):
        if self.thread:
            self.thread.quit()
            self.thread.wait(3000)
            self.thread = None
        self.close_b.setText("Schließen")
        self.start_b.setEnabled(True)
        self.combo.setEnabled(True)

    def on_failed(self, msg, kf=None):
        self.stop_thread()
        if kf is not None and kf.geschlossen:
            repair.mark_closed(self.pkg, kf.version, kf.geschlossen, msg, kf.ki, kf.evidence)
            if kf.behoben:
                self.closed_now = True
                self.step_label.setText("✓ Alle Lücken sind in deiner Version schon geschlossen. Die KI hat es je CVE im Quelltext belegt und die App "
                                        "hat nachgeprüft, dass die zitierten Zeilen wirklich dort stehen. Das Paket steht ab jetzt als „bereits "
                                        "geschlossen“ da, nicht mehr als Lücke (bis eine neue Version oder neue Meldung kommt).\n\nBegründung: " + msg)
            else:
                self.step_label.setText("Teilweise geschlossen: Belegt und vermerkt sind " + ", ".join(kf.geschlossen) + ". Nicht belegt, also weiter "
                                        "offen: " + ", ".join(kf.offen) + ". Das Paket bleibt deshalb in der Liste.\n\nBegründung: " + msg)
            self.start_b.setText("Nochmal fragen")
        elif kf is not None:
            self.step_label.setText("Die KI sieht hier nichts zu reparieren und kann auch nicht belegen, dass es schon behoben ist – "
                                    "nichts gebaut, nichts geändert. Ihre Begründung: " + msg + "\n\nMit „Nochmal fragen“ kannst du es erneut versuchen.")
            self.start_b.setText("Nochmal fragen")
        else:
            self.step_label.setText("Nicht geschafft: " + msg)
            self.start_b.setText("Erneut versuchen")
            self.skip_row.setVisible("Signatur" in msg)
        self.logbox.appendPlainText("\n" + ("KI: " if kf is not None else "Fehler: ") + msg)

    def on_done(self, res):
        self.stop_thread()
        self.result = res
        self.step_label.setText("Fertig gebaut. Bitte Diff prüfen.")
        self.result_label.setText(
            f"Quelle des Fixes: {res['source']}" + (f" (KI: {res['ki']})" if res["ki"] else "")
            + f"\nPaket: {res['pkgfile'].name}\nDer Bau lief mit den Tests des Pakets (check()), soweit es welche hat.\n"
            "Lies den Diff: Du installierst Code, den eine KI geschrieben hat.")
        self.diffbox.setPlainText(res["diff"])
        self.result_card.setVisible(True)
        self.start_b.setVisible(False)
        self.install_b.setVisible(True)

    def install(self):
        r = self.result
        cmd = repair.install_command(r["pkgfile"], self.pkg)
        pkg, version, source, ki, f = self.pkg, r["version"], r["source"], r["ki"], r["pkgfile"]
        self.accept()
        parent = self.parent()
        if isinstance(parent, QDialog):
            parent.accept()          # der Übersichtsdialog ist modal und würde das Terminal sperren
        QTimer.singleShot(0, lambda: self.host.run_in_terminal(
            cmd, f"Das selbst gebaute Paket {pkg} ({source}) installieren?\n\n{cmd}",
            danach=lambda: (repair.mark(pkg, version, source, ki, f), autopilot.forget(pkg))))

    def reject(self):
        if self.worker and self.thread:
            self.worker.cancel = True
            self.step_label.setText("Wird abgebrochen …")
            return
        super().reject()
