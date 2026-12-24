#!/usr/bin/env python3
"""Simulation des AUR-Schritts in SysUpdate: spielt einen ganzen Lauf mit vier Paketen durch, ohne etwas zu laden.

  python3 tools/aur_simulation.py            Fenster öffnen, die Simulation läuft in 15-facher Geschwindigkeit
  python3 tools/aur_simulation.py --bilder D PNG-Bilder zu festen Zeitpunkten nach D schreiben (ohne Bildschirm)

Verändert nichts am System: Journal, laufende Prozesse und Paketcache werden nur nachgebildet."""
import os
import sys
import tempfile
import time as _time
from datetime import datetime, timedelta
from types import SimpleNamespace

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HIER, "..", "files"))
# Die Simulation sieht aus wie dein SysUpdate: sie arbeitet mit einer Kopie deiner Einstellungen (Akzentfarbe, Farbschema).
# Das Original wird nur gelesen und nie verändert.
_CONF = os.path.expanduser("~/.config/auto-update-gui/auto-update-gui.conf")
if "XDG_CONFIG_HOME" not in os.environ:
    os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
    if os.path.exists(_CONF):
        os.makedirs(os.path.join(os.environ["XDG_CONFIG_HOME"], "auto-update-gui"), exist_ok=True)
        import shutil
        shutil.copy(_CONF, os.path.join(os.environ["XDG_CONFIG_HOME"], "auto-update-gui", "auto-update-gui.conf"))
if "--theme=light" not in sys.argv and "--theme=dark" not in sys.argv:
    if "--bilder" in sys.argv:           # ohne Bildschirm kennt Qt das dunkle System-Schema nicht: Bilder immer dunkel
        sys.argv.append("--theme=dark")
if "--bilder" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtCore import QTimer  # noqa: E402
from softcenter import app as anwendung, updates  # noqa: E402

MIB = 1024 ** 2
# (Paket, Quelldatei, Größe, Tempo je Sekunde, Bauzeit in Sekunden)
PAKETE = [("android-studio", "android-studio-rabbit3-patch1-linux.tar.gz", int(1.58 * 1024 * MIB), 1.5 * MIB, 60),
          ("zapzap", "zapzap-7.5.3.tar.gz", 80 * MIB, 3 * MIB, 20),
          ("angular-cli", "angular-cli-22.3.2.tgz", 2 * MIB, 1 * MIB, 10),
          ("visual-studio-code-bin", "code-stable-x64-1.151.1.tar.gz", 130 * MIB, 4 * MIB, 15)]
ZEITEN, t = [], 0.0
for p, f, gr, tempo, bau in PAKETE:
    ZEITEN.append((p, f, gr, tempo, t, t + gr / tempo, t + gr / tempo + bau)); t += gr / tempo + bau
AUR_ENDE = t
PACMAN_DAUER = 9
LAB_DAUER = 30       # Sekunden für die Visual-Death-Programme
UHR = [0.0]   # Simulationszeit in Sekunden seit dem Start des Laufs


def aur_t(): return UHR[0] - PACMAN_DAUER


def aktivitaet(_since):
    """Wie updates.aur_activity: fertig gebaute Pakete und wachsende Quelldateien."""
    gebaut, teile = [], []
    for p, f, gr, tempo, ab, dl_ende, bau_ende in ZEITEN:
        if aur_t() >= bau_ende: gebaut.append(p)
        elif ab <= aur_t() < dl_ende: teile.append((p, f, int((aur_t() - ab) * tempo)))
    return sorted(gebaut), teile


def baut():
    for p, f, gr, tempo, ab, dl_ende, bau_ende in ZEITEN:
        if dl_ende <= aur_t() < bau_ende: return p
    return None


def journal():
    jetzt = datetime.now().replace(microsecond=0)
    start = jetzt - timedelta(seconds=UHR[0])
    z = lambda s: (start + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%S+0100")
    zeilen = [(0, "[auto-update] Phase: snapshot"), (2, "Snapshot angelegt"), (3, "[auto-update] Phase: pacman"), (PACMAN_DAUER - 1, "Starte Systemaktualisierung …")]
    if UHR[0] >= PACMAN_DAUER:
        zeilen += [(PACMAN_DAUER, "[auto-update] Phase: aur"), (PACMAN_DAUER, "== AUR-Update (als peter) =="),
                   (PACMAN_DAUER + 1, ":: Lade PKGBUILDS herunter…")]
        zeilen += [(PACMAN_DAUER + 1, f" ({i}/4) Herunterladen: {p}") for i, (p, *_r) in enumerate(PAKETE, 1)]
        for p, f, gr, tempo, ab, dl_ende, bau_ende in ZEITEN:
            if aur_t() >= ab: zeilen.append((PACMAN_DAUER + ab, f"==> Erstelle Paket: {p}"))
            if aur_t() >= dl_ende: zeilen.append((PACMAN_DAUER + dl_ende, f"==> Quellen entpacken: {p}"))
            if aur_t() >= bau_ende: zeilen.append((PACMAN_DAUER + bau_ende, f"==> Fertig: {p}"))
    if aur_t() >= AUR_ENDE:
        zeilen += [(PACMAN_DAUER + AUR_ENDE, "[auto-update] Phase: lab"), (PACMAN_DAUER + AUR_ENDE + 1, "Visual Death Net: 0.2.9 · aktuell"),
                   (PACMAN_DAUER + AUR_ENDE + LAB_DAUER, "[auto-update] Phase: done")]
    return "\n".join(f"{z(s)} itlab systemd-inhibit[1]: {m}" for s, m in zeilen if s <= UHR[0] + .001)


def vorbereiten():
    """Ersetzt alles, was das System berührt, durch die Nachbildung."""
    updates.time = SimpleNamespace(**{k: getattr(_time, k) for k in dir(_time) if not k.startswith("_")}, )
    updates.time.monotonic = lambda: UHR[0]
    updates.aur_activity = aktivitaet
    updates.aur_baut = baut
    updates.quell_groesse = lambda name: next((gr for p, f, gr, *_r in ZEITEN if f == name), None)
    echt = updates.sh
    def sh(*cmd):
        if cmd[:2] == ("systemctl", "is-active") and "auto-update.service" in cmd:
            return SimpleNamespace(stdout="activating\n" if UHR[0] < PACMAN_DAUER + AUR_ENDE + LAB_DAUER else "inactive\n", returncode=0, stderr="")
        return echt(*cmd)
    updates.sh = sh
    updates.UpdatesPage.fetch_run = lambda self: updates.parse_run(journal())


def main():
    vorbereiten()
    qapp, fenster = anwendung.create()
    fenster.resize(1700, 1040); fenster.show()
    seite = fenster.findChild(updates.UpdatesPage)
    seite.counts["aur"] = 4          # so viele AUR-Updates hat die Vorabprüfung gefunden (die Seite prüft selbst nach und überschreibt es)
    import json
    seite.vd_fertig(0, json.dumps([{"k": k, "name": n, "alt": v, "neu": v, "status": st} for k, n, v, st in (
        ("vdnet", "Visual Death Net", "0.2.9", "aktuell"), ("dbstudio", "Visual Death DB Studio", "0.8.2", "aktuell"),
        ("vds", "Visual Death Studio", "0.6.5", "aktuell"), ("art", "Visual Death Art", "0.3.1", "aktuell"),
        ("route", "Visual Death Route", "0.2.0", "aktuell"), ("mail", "Visual Death Mail", "0.15.3", "aktuell"),
        ("beat", "Visual Death BeatStudio", "0.3.0", "aktuell"), ("sec", "Visual Death Security", "", "prüft nur beim Lauf"),
        ("phone", "Visual Death Phone Agent", "0.1.0", "aktuell"))]))
    if "--bilder" in sys.argv:
        ziel = sys.argv[sys.argv.index("--bilder") + 1]
        os.makedirs(ziel, exist_ok=True)
        punkte = {"1-download-start": 90, "2-download-mitte": 600, "3-download-ende": 1020, "4-baut": 1050,
                  "5-zapzap": 1130, "6-angular": 1170, "7-vscode": 1230, "8-programme": 1272, "0-dl-95": 1026}
        for name, sek in punkte.items():
            for k in (6, 3, 0):               # drei Abfragen im Abstand: daraus rechnet die Anzeige Tempo und Restzeit
                UHR[0] = PACMAN_DAUER + sek - k
                seite.poll(); [qapp.processEvents() for _ in range(5)]
            for _ in range(80): seite.bar._tick()      # der Balken zieht sonst erst über die Zeitgeber nach
            for zeile in seite.rows.values(): zeile.anim.stop(); zeile.setFixedHeight(zeile.ziel_hoehe)    # Ausfahren zu Ende, ohne auf die Zeitgeber zu warten
            fenster.grab().save(os.path.join(ziel, name + ".png"))
        UHR[0] = PACMAN_DAUER + AUR_ENDE + LAB_DAUER + 1            # Lauf fertig: alle Abschnitte in ihren Farben
        seite.bar.set_mode("clear"); seite.render_steps(False, updates.parse_run(journal()), "success")
        for _ in range(80): seite.bar._tick()
        for zeile in seite.rows.values(): zeile.anim.stop(); zeile.setFixedHeight(zeile.ziel_hoehe)
        [qapp.processEvents() for _ in range(5)]
        fenster.grab().save(os.path.join(ziel, "9-fertig.png"))
        return 0
    start = _time.monotonic()
    def tick():
        UHR[0] = (_time.monotonic() - start) * 15
    ticker = QTimer(); ticker.timeout.connect(tick); ticker.start(100)
    poller = QTimer(); poller.timeout.connect(seite.poll); poller.start(1000)
    # SysUpdate prüft zwischendurch selbst („AUR: alles aktuell“): die Simulation muss davon unabhängig bleiben
    QTimer.singleShot(0, lambda: None)
    return qapp.exec()


if __name__ == "__main__":
    raise SystemExit(main())
