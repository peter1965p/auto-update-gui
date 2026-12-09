"""Seite „Wartung“: Aufräumen und Nacharbeiten nach Updates (Verwaiste, Cache, .pacnew, Dienste, Flatpak)."""
import os
import shlex
import shutil

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QPushButton

from .cockpit import Seite
from .common import Card, make_label, sh
from .pages import InfoRow

CACHE_DIR = "/var/cache/pacman/pkg"
PACNEW_CMD = ("found=0; for f in $(find /etc -xdev \\( -name '*.pacnew' -o -name '*.pacsave' \\) 2>/dev/null); do found=1; "
              "echo \"=== $f\"; base=\"${f%.pacnew}\"; base=\"${base%.pacsave}\"; "
              "if [ -f \"$base\" ]; then diff -u \"$base\" \"$f\"; else echo '(Original fehlt)'; fi; echo; done; "
              "[ $found = 0 ] && echo 'Keine .pacnew/.pacsave-Dateien.'; "
              "echo 'Einarbeiten: sudo pacdiff in einem normalen Terminal (öffnet einen Diff-Editor).'")


def gather():
    """Sammelt den Wartungsstand. Alles lokale, schnelle Abfragen."""
    orphans = sh("pacman", "-Qtdq").stdout.split()
    size = ""
    if os.path.isdir(CACHE_DIR):
        out = sh("du", "-sh", CACHE_DIR).stdout.split()
        size = out[0] if out else ""
    pacnew = sh("find", "/etc", "-xdev", "(", "-name", "*.pacnew", "-o", "-name", "*.pacsave", ")").stdout.split()
    failed = [l.split()[0] for l in sh("systemctl", "--failed", "--no-legend", "--plain").stdout.splitlines() if l.strip()]
    flatpaks = 0
    if shutil.which("flatpak"):
        flatpaks = len(sh("flatpak", "list", "--app").stdout.splitlines())
    return dict(orphans=orphans, cache_size=size, pacnew=pacnew, failed=failed, flatpaks=flatpaks,
                paccache=bool(shutil.which("paccache")))


ORPHAN_CMD = ('orphans=$(pacman -Qtdq); if [ -n "$orphans" ]; then echo "Verwaist:"; echo "$orphans"; '
              'sudo pacman -Rns $orphans; else echo "Keine verwaisten Pakete."; fi')


class MaintenancePage(Seite):
    """Vier Kacheln mit dem Stand, vier Karten mit je einer Aktion, unten „Alles aufräumen“."""

    def __init__(self, host):
        super().__init__([("verwaiste Pakete", "–", None), ("Paket-Cache", "–", "info"),
                          ("Konfigurationen (.pacnew)", "–", None), ("Dienste fehlgeschlagen", "–", None)])
        self.host = host
        self.hinweis = ("● SYSTEM IDLE", "on")
        self.karten = QGridLayout()
        self.karten.setSpacing(14)
        self.body.addLayout(self.karten, 1)
        self.neu_btn = self.aktion("Neu prüfen", self.refresh)
        self.alles_btn = self.aktion("Alles aufräumen", self.alles, haupt=True)
        self.info = None

    def _button(self, text, fn, primary=False):
        b = QPushButton(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if primary:
            b.setObjectName("primary")
        b.clicked.connect(fn)
        return b

    def alles(self):
        i = self.info or {}
        teile = []
        if i.get("orphans"):
            teile.append(ORPHAN_CMD)
        teile.append("sudo paccache -rk2" if i.get("paccache") else "sudo pacman -Sc")
        self.host.run_in_terminal(" ; ".join(teile), "Verwaiste Pakete entfernen und den Paket-Cache aufräumen?")

    def refresh(self):
        info = self.info = gather()
        while self.karten.count():
            w = self.karten.takeAt(0).widget()
            if w:
                w.deleteLater()
        h = self.host
        n, pn, nf = len(info["orphans"]), len(info["pacnew"]), len(info["failed"])
        self.kacheln[0].set(n, "verwaiste Pakete", "warn" if n else "ok")
        self.kacheln[1].set(info["cache_size"] or "–", "Paket-Cache in /var/cache", "info")
        self.kacheln[2].set(pn, "Konfigurationen (.pacnew)", "warn" if pn else "ok")
        self.kacheln[3].set(nf, "Dienste fehlgeschlagen", "err" if nf else "ok")
        sachen = n + pn + nf
        self.hinweis = (("● %d HINWEIS%s" % (sachen, "E" if sachen != 1 else ""), "err" if nf else "warn") if sachen
                        else ("● SYSTEM IDLE", "on"))
        self.alles_btn.setEnabled(bool(n or info["cache_size"]))

        orph = Card("Verwaiste Pakete")
        orph.lay.addWidget(make_label("Abhängigkeiten, die nichts mehr braucht. Entfernen spart Platz und hält das System sauber.", "hint", True))
        orph.lay.addWidget(InfoRow("✓" if not n else str(n), "ok" if not n else "warn",
                                   "Keine verwaisten Pakete" if not n else "%d verwaiste Pakete" % n,
                                   ", ".join(info["orphans"][:8]) + (" …" if n > 8 else "")))
        orph.lay.addStretch()
        if n:
            orph.lay.addWidget(self._button("Verwaiste entfernen", h.maint_orphans, True))

        cache = Card("Paket-Cache")
        cache.lay.addWidget(make_label("Heruntergeladene Pakete bleiben in %s liegen und wachsen mit der Zeit." % CACHE_DIR, "hint", True))
        cache.lay.addWidget(InfoRow("▤", "", "Größe: %s" % (info["cache_size"] or "unbekannt")))
        cache.lay.addStretch()
        if info["paccache"]:
            cache.lay.addWidget(self._button("Alte Versionen entfernen (letzte 2 behalten)", h.maint_cache_keep))
        cache.lay.addWidget(self._button("Cache leeren", h.maint_cache))

        conf = Card("Konfigurationsdateien (.pacnew)")
        conf.lay.addWidget(make_label("Neue Standard-Konfigurationen nach Updates. Sie sollten mit deinen Einstellungen abgeglichen werden.", "hint", True))
        conf.lay.addWidget(InfoRow("✓" if not pn else str(pn), "ok" if not pn else "warn",
                                   "Nichts abzugleichen" if not pn else "%d Datei(en) warten" % pn,
                                   "\n".join(info["pacnew"][:6]) + ("\n…" if pn > 6 else "")))
        conf.lay.addStretch()
        if pn:
            conf.lay.addWidget(self._button("Unterschiede anzeigen", lambda: h.run_in_terminal(PACNEW_CMD, "Unterschiede der .pacnew-Dateien anzeigen?"), True))

        svc = Card("Systemdienste")
        svc.lay.addWidget(make_label("Dienste, die nach dem Start oder einem Update fehlgeschlagen sind.", "hint", True))
        svc.lay.addWidget(InfoRow("✓" if not nf else str(nf), "ok" if not nf else "warn",
                                  "Alle Dienste laufen" if not nf else "%d fehlgeschlagen" % nf, ", ".join(info["failed"][:6])))
        if info["flatpaks"]:
            svc.lay.addWidget(InfoRow("▣", "", "%d Flatpak-Anwendungen installiert" % info["flatpaks"]))
        svc.lay.addStretch()
        if nf:
            svc.lay.addWidget(self._button("Details anzeigen", lambda: h.run_in_terminal("systemctl --failed --no-pager", "Fehlgeschlagene Dienste anzeigen?")))
        if info["flatpaks"]:
            svc.lay.addWidget(self._button("Flatpaks aktualisieren", lambda: h.run_in_terminal("flatpak update", "Flatpaks aktualisieren?")))

        for i, karte in enumerate((orph, cache, conf, svc)):
            self.karten.addWidget(karte, i // 2, i % 2)
        self.karten.setRowStretch(0, 1)
        self.karten.setRowStretch(1, 1)
