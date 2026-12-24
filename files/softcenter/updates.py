"""Seite „Updates“: Zeitplan, Ablauf, Protokoll, Sicherheitsprüfung, Mirrors, Tray und Selbst-Update."""
import html, json, math, os, re, shutil, subprocess, sys, time
from collections import Counter
from datetime import datetime as DT
from types import SimpleNamespace
from PyQt6.QtCore import (QUrl, pyqtSlot, QEasingCurve, QDateTime, QLocale, QPointF, QProcess, QRectF, QSettings, Qt, QThread, QTime,
    QTimer, QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import QDesktopServices, QAction, QColor, QFont, QIcon, QFontMetrics, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSystemTrayIcon, QTextEdit, QTimeEdit, QVBoxLayout, QWidget)
import html, json, math, os, re, shutil, subprocess, sys, time
from collections import Counter
from datetime import datetime as DT
from types import SimpleNamespace
from . import common
from .common import *
from .sysdetect import *
from .cockpit import FortschrittsBalken, KachelReihe
from . import activity, autopilot, buildinfo, reboot, repair
from .repair_ui import AutopilotWorker
from .trayanim import TrayAnimation
from .security import SecurityDialog, pkg_info as sec_info, role as sec_role

DAYS = [("Montag","Mon"),("Dienstag","Tue"),("Mittwoch","Wed"),("Donnerstag","Thu"),
        ("Freitag","Fri"),("Samstag","Sat"),("Sonntag","Sun")]
MODES = [("Täglich","daily"),("Wöchentlich","weekly"),("5 Min. nach dem Start","boot")]
STEP = re.compile(r"\((\d+)/(\d+)\) (\w+)")
PHASE = re.compile(r"\[auto-update\] Phase: (\w+)")
RESULTS = {"success": "Erfolgreich", "exit-code": "Fehlgeschlagen", "timeout": "Zeitüberschreitung",
           "signal": "Abgebrochen", "core-dump": "Abgestürzt"}

# (Schlüssel, Titel, Beschreibung)
STEPS = [
    ("snapshot", "Snapshot anlegen",
     "Btrfs-Snapshot der Root-Partition mit Snapper – zum Zurückrollen, falls ein Update Probleme macht."),
    ("pacman", "System aktualisieren",
     "pacman -Syu: Paketdatenbank synchronisieren, offizielle Pakete laden und installieren."),
    ("aur", "AUR-Pakete aktualisieren",
     "paru -Sua: AUR-Pakete bauen und installieren (ohne PKGBUILD-Prüfung). Fehlt paru, wird es vorher eingerichtet."),
    ("lab", "Visual-Death-Programme",
     "Nur auf Visual Death OS: die OS-Werkzeuge (HomeNet, Cockpit, Starter) und alle installierten Visual-Death-Programme aus ihren "
     "GitHub-Releases holen (mit Prüfsumme; laufende Programme warten bis zum nächsten Lauf)."),
]
LAB_TOOL = "/usr/local/bin/itlab-aktualisieren"
VD_TOOL = "/usr/local/bin/itlab-programme-aktualisieren"


def ist_visual_death_os(pfad="/etc/os-release") -> bool:
    """Läuft SysUpdate auf Visual Death OS? Nur dann werden auch die Visual-Death-Programme aktualisiert;
    auf jedem anderen System macht SysUpdate nur das, was es immer gemacht hat: das System aktualisieren."""
    try:
        with open(pfad) as f:
            for zeile in f:
                if zeile.startswith("ID="):
                    return zeile.split("=", 1)[1].strip().strip('"\'') == "visualdeath"
    except OSError:
        pass
    return False


VD_OS = ist_visual_death_os()
if not (VD_OS and (os.path.exists(LAB_TOOL) or os.path.exists(VD_TOOL))):   # nur auf Visual Death OS gibt es diesen Schritt
    STEPS = [x for x in STEPS if x[0] != "lab"]

SUSP_FILE = "/var/lib/auto-update/suspended"     # Paket<TAB>Version<TAB>Datum, geschrieben von auto-update-apply

def read_suspended():
    """Ausgesetzte Pakete: Liste (Paket, fehlgeschlagene Version, Datum)."""
    try:
        return [tuple((l.rstrip("\n").split("\t") + ["", ""])[:3]) for l in open(SUSP_FILE) if l.strip()]
    except OSError:
        return []

def failed_pkg_versions(r):
    """Wie failed_pkgs, aber mit der fehlgeschlagenen Version: [('pgadmin4-server', '9.19-1')]."""
    out = []
    for e in r.events:
        if e[2] != "err": continue
        m = re.search(r"nicht erstellt werden:\s*(.+)$", e[3]) or re.search(r"[Ff]ailed to build[^:]*:\s*(.+)$", e[3])
        for tok in re.split(r"[,\s]+", m.group(1).strip()) if m else []:
            name = re.sub(r"-\d[^-]*-\d+$", "", tok)
            ver = tok[len(name) + 1:] if name != tok else ""
            if name and ver and name not in [o[0] for o in out]: out.append((name, ver))
    return out

RX_PKGNAME = re.compile(r"^[A-Za-z0-9@._+-]+$")

def norm_ignore(text):
    """'a, b  c' -> 'a,b,c': nur gültige Paketnamen, ohne Doppelte (so erwartet es auto-update-apply)."""
    names = [n for n in re.split(r"[,\s;]+", text or "") if n and RX_PKGNAME.match(n)]
    return ",".join(dict.fromkeys(names))

def system_ignored():
    """Pakete, die schon in /etc/pacman.conf (IgnorePkg) ignoriert werden."""
    return [x for x in sh("pacman-conf", "IgnorePkg").stdout.split() if x]

def failed_pkgs(r):
    """Namen der AUR-Pakete, die im Lauf nicht gebaut werden konnten (aus 'Pakete konnten nicht erstellt werden: …')."""
    out = []
    for e in r.events:
        if e[2] != "err": continue
        m = re.search(r"nicht erstellt werden:\s*(.+)$", e[3]) or re.search(r"[Ff]ailed to build[^:]*:\s*(.+)$", e[3])
        for n in re.split(r"[,\s]+", m.group(1).strip()) if m else []:
            n = re.sub(r"-\d[^-]*-\d+$", "", n)           # Version und Release abschneiden
            if n and n not in out: out.append(n)
    return out

def load_conf():
    c = {"ENABLED":"0","MODE":"daily","DAY":"Mon","TIME":"04:00","SNAPSHOT":"1","IGNORE":""}
    try:
        for line in open(CONF):
            if "=" in line:
                k, v = line.strip().split("=", 1); c[k] = v
    except OSError:
        pass
    return c

# ---------------------------------------------------------------- Lauf-Protokoll auswerten
LINE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\S*\s+\S+\s+[^\s\[:]+(?:\[\d+\])?:\s?(.*)$")
PHASE_TITLES = {"snapshot": "Snapshot anlegen", "pacman": "System aktualisieren (pacman)", "aur": "AUR-Pakete aktualisieren (paru)",
                "lab": "Visual-Death-Programme aktualisieren"}
PHASE_TAGS = {"start": "Start", "snapshot": "Snap", "pacman": "pacman", "aur": "AUR", "lab": "VD"}
RX_PKG_DE = re.compile(r"^(\S+) wird (aktualisiert|installiert|neu installiert|entfernt|herabgestuft)\b")
RX_PKG_EN = re.compile(r"^(?:\(\s*\d+/\d+\)\s+)?(upgrading|installing|reinstalling|removing|downgrading) (\S+?)\.*\s*$", re.I)
EN_VERBS = {"upgrading": "aktualisiert", "installing": "installiert", "reinstalling": "neu installiert",
            "removing": "entfernt", "downgrading": "herabgestuft"}
PKG_ICON = {"aktualisiert": "↑", "installiert": "+", "neu installiert": "↻", "entfernt": "−", "herabgestuft": "↓"}
RX_DL = re.compile(r"^(\S+) wird heruntergeladen|^(?:\(\s*\d+/\d+\)\s+)?downloading (\S+?)\.*\s*$", re.I)
RX_HOOK = re.compile(r"^\(\s*(\d+)/(\d+)\)\s+(.*)$")
RX_TOTAL = re.compile(r"^(?:Pakete?|Packages?|Aur|AUR) \((\d+)\)")
RX_SIZE = re.compile(r"^(?:Gesamtgröße des Downloads|Total Download Size):\s+(.+)$")
RX_ROW = re.compile(r"^(?:aur|[\w.+-]+)/(\S+)\s+(\S+)\s+(\S+)\s+(?:-?[\d.,]+ [KMG]iB|Nein|Ja|No|Yes)")
RX_BAD = re.compile(r"^(?:==>\s*)?(?:fehler|error)\b|^curl: \(\d+\)|(?:fehlgeschlagen|failed)", re.I)
RX_BUILT = re.compile(r"^==>\s*(?:Beendete Erstellung|Finished making):\s+(\S+)")
RX_WARN = re.compile(r"^(?:warnung|warning)\b", re.I)
RX_NOTHING = re.compile(r"nichts zu tun|nothing to do", re.I)
NOISE = ("->", "  ->", "Copied:", "Updated:", "Saved:", "Building initramfs", "==> Using", "==> Starting build",
         "==> Generating", "==> Creating", "==> WARNING: Possibly missing", "pam_unix")
STAGES = [("sync", r"Paketdatenbanken werden synchronisiert|Synchronizing package databases", "Paketdatenbanken synchronisieren"),
          ("resolve", r"Abhängigkeiten werden aufgelöst|Resolving dependencies", "Abhängigkeiten auflösen"),
          ("download", r"Pakete werden empfangen|Retrieving packages", "Pakete herunterladen"),
          ("check", r"Schlüsselbund wird geprüft|Checking keyring|Paketintegrität wird geprüft|Checking package integrity", "Schlüssel und Paketintegrität prüfen"),
          ("pre", r"Pre-transaction-Hooks|pre-transaction hooks", "Pre-Transaction-Hooks ausführen"),
          ("install", r"Paketänderungen werden verarbeitet|Processing package changes", "Pakete installieren"),
          ("post", r"Post-transaction-Hooks|post-transaction hooks", "Post-Transaction-Hooks ausführen")]
STAGES = [(k, re.compile(rx, re.I), t) for k, rx, t in STAGES]

SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SEV_DE = {"critical": "kritisch", "high": "hoch", "medium": "mittel", "low": "niedrig"}

def parse_audit(out):
    """Ausgabe von: arch-audit -f '%n|%s|%v|%c|%t'  ->  Liste von Dicts (Fix verfügbar zuerst, dann nach Schwere)."""
    res = []
    for line in (out or "").splitlines():
        f = [x.strip() for x in line.split("|")]
        if len(f) < 4 or not f[0]: continue
        sev = next((k for k in SEV_RANK if k in f[1].lower()), "")
        res.append(dict(name=f[0], sev=sev, fix=f[2], cves=[c for c in re.split(r"[,\s]+", f[3]) if c], type=f[4] if len(f) > 4 else ""))
    res.sort(key=lambda a: (not a["fix"], SEV_RANK.get(a["sev"], 9), a["name"]))
    return res

AUDIT_SHORT = 3     # so viele Pakete zeigt die Karte zugeklappt (mit Fix: 5)

def closed_text(closed):
    """Grüne Zeile: Pakete, die die KI als sicher belegt hat (leer, wenn es keine gibt)."""
    if not closed: return ""
    names = ", ".join(c["item"]["name"] for c in closed[:6]) + (" …" if len(closed) > 6 else "")
    return f"✓ {len(closed)} {'Paket' if len(closed) == 1 else 'Pakete'} geprüft und sicher (laut KI-Prüfung, vom Quelltext belegt): {names}"

def ready_text(ready):
    """Zeile für gebaute Fixes, die auf die Freigabe warten (leer, wenn es keine gibt)."""
    if not ready: return ""
    return f"🛠 {len(ready)} Fix{'es' if len(ready) != 1 else ''} gebaut und getestet, wartet auf deine Freigabe: " + ", ".join(list(ready)[:6])

def audit_text(items, roles=None, expanded=False):
    """Text der Sicherheitszeile. Zugeklappt die schwersten Pakete, aufgeklappt alle."""
    if not items: return "Sicherheit (arch-audit): ✓ keine bekannten Lücken"
    fixable = [a for a in items if a["fix"]]
    n = len(items); open_ = n - len(fixable)
    if fixable:
        head = f"Sicherheit (arch-audit): ⚠ {len(fixable)} {'Paket hat' if len(fixable) == 1 else 'Pakete haben'} eine Lücke mit verfügbarem Fix – bitte aktualisieren"
        if open_: head += f"\n   (dazu {open_} ohne Fix)"
        show = fixable
    else:
        sev = Counter(a["sev"] for a in items)
        breakdown = ", ".join(f"{sev[k]} {SEV_DE[k]}" for k in ("critical", "high", "medium", "low") if sev.get(k))
        head = (f"Sicherheit (arch-audit): ℹ {n} {'Paket' if n == 1 else 'Pakete'} mit bekannten Lücken"
                + (f" ({breakdown})" if breakdown else "") + " – für keines gibt es derzeit ein Update.\n"
                "   Fixes kommen mit dem normalen Update, du wirst hier und im Tray gewarnt. Was du bis dahin selbst tun kannst "
                "(z. B. ungenutzte Pakete entfernen), zeigt „Details & Beheben“.")
        show = sorted(items, key=lambda a: (SEV_RANK.get(a["sev"], 9), a["name"]))
    limit = len(show) if expanded else (5 if fixable else AUDIT_SHORT)
    rows = []
    for a in show[:limit]:
        cve = ", ".join(a["cves"][:2]) + (f" +{len(a['cves']) - 2}" if len(a["cves"]) > 2 else "")
        rows.append(f"   {a['name']} · {SEV_DE.get(a['sev'], 'unbekannt')} · " + (f"Fix {a['fix']}" if a["fix"] else "kein Fix")
                    + (f" · {roles[a['name']]}" if roles and a["name"] in roles else (f" · {cve}" if cve else "")))
    more = len(show) - limit
    return head + "\n" + "\n".join(rows) + (f"\n   … und {more} weitere" if more > 0 else "")

def audit_collapsible(items):
    """True, wenn die Sicherheitszeile mehr Pakete hat, als zugeklappt zu sehen sind."""
    fixable = [a for a in items if a["fix"]]
    return len(fixable or items) > (5 if fixable else AUDIT_SHORT)

def journal_last_run():
    """(InvocationID, Ergebnis) des letzten Laufs aus dem Journal. Nach einem Neustart hat systemd den Zustand des
    Dienstes vergessen, das Journal kennt den Lauf aber noch."""
    out = sh("journalctl", "-u", "auto-update.service", "-o", "json", "-r", "-n", "400", "--no-pager").stdout
    inv = res = ""
    for line in out.splitlines():                       # neueste zuerst
        try: e = json.loads(line)
        except ValueError: continue
        inv = inv or e.get("_SYSTEMD_INVOCATION_ID", "")
        msg = e.get("MESSAGE", "")
        if not res and isinstance(msg, str):
            if "Failed with result" in msg:
                m = re.search(r"result '([^']+)'", msg); res = m.group(1) if m else "exit-code"
            elif "Deactivated successfully" in msg or msg.startswith("Finished"): res = "success"
        if inv and res: break
    return inv, res

def last_run_state():
    """(InvocationID, Ergebnis) – aus systemd, nach einem Neustart aus dem Journal."""
    inv = sh("systemctl", "show", "auto-update.service", "-p", "InvocationID", "--value").stdout.strip()
    res = sh("systemctl", "show", "auto-update.service", "-p", "Result", "--value").stdout.strip()
    if not inv:
        jinv, jres = journal_last_run()
        inv, res = jinv, jres or res
    return inv, res

def fmt_dur(secs):
    secs = max(0, int(secs))
    if secs < 60: return f"{secs} s"
    if secs < 3600: return f"{secs // 60} Min {secs % 60:02d} s"
    return f"{secs // 3600} Std {secs % 3600 // 60:02d} Min"

def parse_size(txt):
    """'140,98 MiB' / '1.234,5 KiB' -> Bytes"""
    m = re.match(r"([\d.,]+)\s*([KMGT]?i?B)", txt.strip())
    if not m: return 0
    num = m.group(1)
    num = num.replace(".", "").replace(",", ".") if "," in num else num
    mult = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4}.get(m.group(2), 1)
    try: return int(float(num) * mult)
    except ValueError: return 0

def fmt_size(b):
    return (f"{b / 1024 ** 3:.2f}".replace(".", ",") + " GiB") if b >= 1024 ** 3 else (f"{b / 1024 ** 2:.1f}".replace(".", ",") + " MiB")

AUR_VIOLETT = "#b57bee"   # AUR im Live-Log und in der Leiste
# Farbe je Schritt im Gesamtbalken: Snapshot grün, System orange, AUR lila, Visual-Death-Programme gelb
SEG_FARBEN = {"snapshot": "#2ecc71", "pacman": "#ff8a1f", "aur": AUR_VIOLETT, "lab": "#ffd21f"}
BASIS = 30                # Leiste nach dem Snapshot: 3 % (in Promille)
_cache_dir = []
def download_progress(since):
    """Bytes, die seit 'since' für den pacman-Lauf geladen wurden (fertige + wachsende .part-Dateien) und die Namen der aktiven Downloads.
    pacman lädt mit DownloadUser=alpm in einen Unterordner 'download-…' des Caches und verschiebt erst nach der Download-Phase;
    dieser Ordner wird vom Lauf-Skript lesbar gemacht (sonst bliebe der Fortschritt bei 0)."""
    if not _cache_dir:
        out = sh("pacman-conf", "CacheDir").stdout.split()
        _cache_dir.append(out[0] if out else "/var/cache/pacman/pkg/")
    total, active = 0, []

    def zaehlen(pfad):
        nonlocal total
        for e in os.scandir(pfad):
            if ".pkg.tar" not in e.name or e.name.endswith(".sig"): continue
            st = e.stat()
            # fertige Dateien tragen den Zeitstempel des Servers: maßgeblich ist, wann sie hier angelegt oder verschoben wurden
            if max(st.st_mtime, st.st_ctime) >= since:
                total += st.st_size
                if e.name.endswith(".part"): active.append(e.name.split(".pkg.tar")[0].rsplit("-", 3)[0])

    try:
        for e in os.scandir(_cache_dir[0]):
            if e.is_dir(follow_symlinks=False) and e.name.startswith("download-"):
                try:
                    if max(e.stat().st_mtime, e.stat().st_ctime) >= since: zaehlen(e.path)
                except OSError: pass  # Ordner (noch) nicht lesbar
        zaehlen(_cache_dir[0])
    except OSError:
        pass
    return total, active

def aur_activity(since):
    """Fortschritt des AUR-Schritts aus dem paru-Cache: fertig gebaute Pakete und wachsende Quell-Downloads (.part).
    paru/makepkg schreiben beim Laden und Bauen oft minutenlang nichts ins Journal."""
    base = os.path.expanduser("~/.cache/paru/clone")
    built, parts = set(), []
    try:
        for d in os.scandir(base):
            if not d.is_dir(): continue
            try: entries = list(os.scandir(d.path))
            except OSError: continue
            for e in entries:
                if not e.is_file(follow_symlinks=False): continue
                st = e.stat()
                if st.st_mtime < since: continue
                if e.name.endswith(".part"): parts.append((d.name, e.name[:-5], st.st_size))
                elif ".pkg.tar" in e.name and not e.name.endswith(".sig") and "-debug-" not in e.name: built.add(d.name)
    except OSError:
        pass
    return sorted(built), parts

_QUELLEN = {}      # Dateiname -> Gesamtgröße in Bytes (0 = wird noch ermittelt, -1 = unbekannt)

def aur_quell_url(name):
    """Adresse, die makepkg gerade für „<name>.part“ per curl lädt (aus der Prozessliste), sonst None."""
    ziel = (name + ".part").encode()
    try: pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError: return None
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f: args = f.read().split(b"\0")
        except OSError: continue
        if args and os.path.basename(args[0].decode(errors="replace")) == "curl" and ziel in args:
            urls = [x.decode(errors="replace") for x in args if x.startswith((b"http://", b"https://"))]
            if urls: return urls[-1]
    return None

def quell_groesse(name, url_von=None, holen=None):
    """Gesamtgröße der gerade geladenen AUR-Quelle. Beim ersten Aufruf läuft die Abfrage (HEAD) im Hintergrund,
    bis dahin None; das Ergebnis wird gemerkt, die Anzeige blockiert nie."""
    if name in _QUELLEN: return _QUELLEN[name] if _QUELLEN[name] > 0 else None
    url = (url_von or aur_quell_url)(name)
    if not url: return None
    _QUELLEN[name] = 0
    def lauf():
        try:
            if holen: groesse = holen(url)
            else:
                import urllib.request
                with urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": "auto-update-gui"}), timeout=15) as a:
                    groesse = int(a.headers.get("Content-Length") or 0)
            _QUELLEN[name] = groesse if groesse > 0 else -1
        except Exception: _QUELLEN[name] = -1
    import threading; threading.Thread(target=lauf, daemon=True).start()
    return None

def aur_plan_anzahl(r):
    """Wie viele AUR-Pakete der laufende Lauf bearbeitet: die größte Zahl aus „(2/4) Herunterladen: …“ im Journal (0 = unbekannt)."""
    n = 0
    for _dt, ph, msg in r.raw:
        if ph == "aur":
            m = re.search(r"\((\d+)/(\d+)\)\s+(?:Herunterladen|Downloading)", msg)
            if m: n = max(n, int(m.group(2)))
    return n

def vd_fehlertext(status):
    """Kurzer, verständlicher Text für einen Fehler der Programmprüfung (der volle Text steht im Tooltip)."""
    s = status.lower()
    if "403" in s or "rate limit" in s: return "GitHub: zu viele Anfragen – später wieder"
    if any(w in s for w in ("urlopen", "timed out", "name or service", "network", "http error", "ssl", "connection")): return "Nicht erreichbar"
    if "eigene änderungen" in s: return "Eigene Änderungen – nicht angefasst"
    return "Fehler – Details im Tooltip"

def aur_baut():
    """Paket, das makepkg gerade baut (Arbeitsverzeichnis des laufenden makepkg im paru-Cache), sonst None."""
    try: pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError: return None
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f: args = f.read().split(b"\0")
            if not any(os.path.basename(x.decode(errors="replace")) == "makepkg" for x in args[:3]): continue
            pfad = os.readlink(f"/proc/{pid}/cwd")
        except OSError: continue
        if "/clone/" in pfad: return pfad.split("/clone/", 1)[1].split("/", 1)[0]
    return None

def aur_live_text(built, total, part, speed, gesamt, baut=None):
    """Text und Anteil (0..1, oder None) des AUR-Schritts: Paket, Prozent, Größe, Tempo, Restzeit."""
    bits, frac = [], None
    if part:
        pk, fn, sz = part
        if gesamt:
            frac = min(1.0, sz / gesamt)
            eta = f" · noch ca. {fmt_dur((gesamt - sz) / speed)}" if speed > 1024 and sz < gesamt else ""
            bits.append(f"{pk}: lädt Quellen {int(frac * 100)}\u00a0% · {fmt_size(sz)} von {fmt_size(gesamt)}"
                        + (f" · {fmt_size(speed)}/s" if speed > 1024 else "") + eta)
        else:
            bits.append(f"{pk}: lädt Quellen {fmt_size(sz)}" + (f" · {fmt_size(speed)}/s" if speed > 1024 else ""))
    elif baut:
        bits.append(f"{baut}: baut das Paket (kompilieren, packen) …")
    if total: bits.append(f"{len(built)} von {total} gebaut")
    if built: bits.append("fertig: " + ", ".join(built[:3]) + (" …" if len(built) > 3 else ""))
    return " · ".join(bits), frac

def new_counter():
    return SimpleNamespace(total=0, dl=0, inst=0, stage=None, last_dl="", last_pkg="", hook="", size="",
                           verbs=Counter(), nothing=False, rows=[], last_info="", events=0, stage_at={}, size_bytes=0, dl_live="", built=[])

def parse_run(raw):
    """Wertet das Journal eines Update-Laufs (short-iso) aus: Phasen, Zeiten, Ereignisse, Zähler."""
    r = SimpleNamespace(phases=[], start={}, end={}, done=None, events=[], raw=[], first=None, last=None,
                        c={k: new_counter() for k in ("start", "snapshot", "pacman", "aur")})
    phase = "start"
    def ev(dt, kind, text): r.events.append((dt, phase, kind, text)); r.c[phase].events += 1
    for line in raw.splitlines():
        m = LINE.match(line)
        if not m: continue
        dt = DT.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S"); msg = m.group(2).strip()
        if not msg.strip(): continue
        r.first = r.first or dt; r.last = dt
        pm = PHASE.search(msg)
        if pm:
            if phase in r.start: r.end[phase] = dt
            if pm.group(1) == "done":
                if phase == "aur" and not r.c["aur"].rows and not r.c["aur"].nothing and r.c["aur"].events == 0:
                    r.events.append((dt, "aur", "ok", "✓ Im AUR sind derzeit keine Updates vorhanden"))
                r.done = dt; r.events.append((dt, "done", "phase", "■ Update beendet")); continue   # Zeilen danach gehören noch zum letzten Schritt
            phase = pm.group(1); r.phases.append(phase); r.start[phase] = dt
            r.c.setdefault(phase, new_counter())
            r.events.append((dt, phase, "phase", "▶ " + PHASE_TITLES.get(phase, phase))); continue
        r.raw.append((dt, phase, msg))
        if msg.startswith(("[auto-update] Ausnahmeliste", "[auto-update] Ausgesetzt", "[auto-update] Folge-Update")): r.events.append((dt, phase, "info", "ℹ " + msg[14:])); continue
        c = r.c.get(phase) or r.c["start"]
        if msg.startswith(NOISE) or "[J/n]" in msg or "[Y/n]" in msg: continue
        st = next(((k, t) for k, rx, t in STAGES if rx.search(msg)), None) if phase == "pacman" else None
        if st:
            if c.stage != st[0]:
                c.stage = st[0]; c.stage_at[st[0]] = dt; extra = ""
                if st[0] == "download" and c.total: extra = f" ({c.total} Pakete{', ' + c.size if c.size else ''})"
                ev(dt, "stage", f"▸ {st[1]}{extra}")
            continue
        mt = RX_TOTAL.match(msg)
        if mt: c.total = int(mt.group(1)); continue
        ms = RX_SIZE.match(msg)
        if ms: c.size = ms.group(1).strip(); c.size_bytes = parse_size(c.size); continue
        mr = RX_ROW.match(msg)
        if mr:
            c.rows.append(mr.groups()); ev(dt, "plan", f"• {mr.group(1)}  {mr.group(2)} → {mr.group(3)}"); continue
        mp = RX_PKG_DE.match(msg)
        if mp: name, verb = mp.groups()
        else:
            me = RX_PKG_EN.match(msg)
            name, verb = (me.group(2), EN_VERBS[me.group(1).lower()]) if me else (None, None)
        if name:
            c.inst += 1; c.last_pkg = name; c.verbs[verb] += 1
            ev(dt, "pkg", f"{PKG_ICON.get(verb, '•')} {name} wird {verb}"); continue
        md = RX_DL.match(msg)
        if md:
            name = md.group(1) or md.group(2)
            if c.stage == "download": c.dl += 1; c.last_dl = name; ev(dt, "dl", f"⬇ {name}")
            else: ev(dt, "dl", f"⬇ {name}  (Paketdatenbank)")
            continue
        mb = RX_BUILT.match(msg)
        if mb and phase == "aur": c.built.append(mb.group(1))
        if RX_NOTHING.search(msg):
            c.nothing = True
            ev(dt, "ok", "✓ Im AUR sind derzeit keine Updates vorhanden" if phase == "aur" else "✓ Nichts zu tun – das System ist aktuell"); continue
        if RX_BAD.search(msg): ev(dt, "err", "✕ " + msg[:200]); continue
        if RX_WARN.search(msg): ev(dt, "warn", "⚠ " + msg[:200]); continue
        mh = RX_HOOK.match(msg)
        if mh and phase == "pacman" and not mh.group(3).startswith(("Herunterladen", "Downloading")):
            c.hook = f"{mh.group(1)}/{mh.group(2)} {mh.group(3)}"; ev(dt, "hook", f"⚙ ({mh.group(1)}/{mh.group(2)}) {mh.group(3)[:150]}"); continue
        if msg.startswith("==> ") and phase == "pacman":
            if msg[4:].startswith(("INFO", "WARNING", "ERROR", "root:")): ev(dt, "info", "ℹ " + msg[4:][:160])
            continue
        if phase == "aur":
            t = msg[4:] if msg.startswith("==> ") else msg.lstrip(": ").strip() if msg.startswith("::") else msg
            if mh or msg.startswith(("==>", "::")) or re.match(r"^[\w.+-]+: ", msg) or msg.endswith(("…", "...")):
                c.last_info = t[:140]; ev(dt, "aur", "📦 " + t[:160])
            continue
        if msg.startswith("::"):
            ev(dt, "info", "ℹ " + msg.lstrip(": ").strip()[:160])
    return r

def run_summary(r, ph):
    """Kurzfassung eines abgeschlossenen Schritts."""
    c = r.c[ph]
    if ph == "snapshot": return "Snapshot angelegt"
    if ph == "pacman":
        if c.nothing and not c.inst: return "System ist aktuell – nichts zu aktualisieren"
        parts = [f"{n} {v}" for v, n in c.verbs.items()]
        return f"{c.inst} {'Paket' if c.inst == 1 else 'Pakete'}: " + ", ".join(parts) if parts else ""
    if ph == "aur":
        if c.nothing and not c.rows: return "Im AUR sind derzeit keine Updates vorhanden"
        if c.rows: return f"{len(c.rows)} Paket(e): " + ", ".join(f"{n} {o}→{v}" for n, o, v in c.rows[:4]) + (" …" if len(c.rows) > 4 else "")
        return "Im AUR sind derzeit keine Updates vorhanden"
    return ""

def fail_text(r, ph):
    """Warum ist ein Schritt fehlgeschlagen? Teilerfolg (z. B. '2 von 3 gebaut') plus erste und letzte Fehlermeldung."""
    errs = [e[3].lstrip("✕ ").strip() for e in r.events if e[1] == ph and e[2] == "err"]
    c = r.c[ph]
    lines = []
    if ph == "aur" and c.rows: lines.append(f"{len(c.built)} von {len(c.rows)} AUR-Paketen gebaut")
    uniq = list(dict.fromkeys(errs))
    for e in ([uniq[0], uniq[-1]] if len(uniq) > 1 else uniq):
        lines.append("✕ " + e[:170])
    return "\n".join(lines) if lines else "mit Fehlern beendet – siehe Protokoll"

def run_activity(r, ph):
    """Was passiert gerade in diesem Schritt (für laufende Schritte)."""
    c = r.c[ph]
    if ph == "snapshot": return "Snapper legt einen Snapshot an …"
    if ph == "pacman":
        t = c.total
        return {"sync": "Paketdatenbanken werden synchronisiert …",
                "resolve": "Abhängigkeiten werden aufgelöst …",
                "download": c.dl_live or f"Lade herunter {c.dl}/{t}" + (f" · {c.last_dl}" if c.last_dl else ""),
                "check": "Schlüssel und Paketintegrität werden geprüft …",
                "pre": "Pre-Transaction-Hooks …", "post": f"Post-Transaction-Hooks · {c.hook}",
                "install": f"Installiere {c.inst}/{t}" + (f" · {c.last_pkg}" if c.last_pkg else "")}.get(c.stage, "Starte pacman …")
    if ph == "aur":
        return c.dl_live or c.last_info or "Starte paru …"
    return ""

def timeline_html(r, raw_mode=False):
    col = {"snapshot": theme["warn"], "pacman": theme["accent"], "aur": AUR_VIOLETT, "lab": theme["accent"], "start": theme["muted"], "done": theme["ok"]}
    kcol = {"err": theme["err"], "warn": theme["warn"], "ok": theme["ok"], "dl": theme["muted"], "plan": theme["muted"], "hook": theme["muted"]}
    rows = []
    items = [(dt, ph, "raw", msg) for dt, ph, msg in r.raw] if raw_mode else r.events
    for dt, ph, kind, text in items[-500:]:
        tag = PHASE_TAGS.get(ph, ph)
        txt = html.escape(text).replace(" ", "&nbsp;") if raw_mode else html.escape(text)
        style = f"color:{kcol[kind]}" if kind in kcol else ("font-weight:bold" if kind in ("phase", "stage") else "")
        rows.append(f'<span style="color:{theme["muted"]}">{dt:%H:%M:%S}</span>&nbsp;&nbsp;'
                    f'<span style="color:{col.get(ph, theme["muted"])}">{tag.ljust(6).replace(" ", "&nbsp;")}</span>&nbsp;'
                    f'<span style="{style}">{txt}</span>')
    return "<br>".join(rows) or f'<span style="color:{theme["muted"]}">Noch keine Ereignisse.</span>'


class StepRow(QFrame):
    """Ein Schritt des Ablaufs als Chip: Rund-Zeichen, Titel, Zustand; Details nur beim aktiven oder fehlgeschlagenen Schritt."""
    DETAIL_ZEILEN = 3      # so viele Zeilen Detailtext sind eingeplant, mehr wird abgeschnitten
    _hoehen = {}

    @classmethod
    def reserve_hoehe_cached(cls):
        if "voll" not in cls._hoehen: cls._hoehen["voll"] = cls._messen(True)
        return cls._hoehen["voll"]

    @classmethod
    def kompakt_hoehe_cached(cls):
        if "klein" not in cls._hoehen: cls._hoehen["klein"] = cls._messen(False)
        return cls._hoehen["klein"]

    @classmethod
    def _messen(cls, voll):
        """Höhe einer Probekachel (mit oder ohne vollem Detailtext), ohne selbst Höhen anzufordern."""
        probe = cls.__new__(cls); QFrame.__init__(probe)
        probe.setObjectName("schritt")
        lay = QHBoxLayout(probe); lay.setContentsMargins(12, 10, 14, 10); lay.setSpacing(10)
        lay.addWidget(PunktBadge("1"), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout(); col.setSpacing(1)
        col.addWidget(make_label("x", "rowTitle")); col.addWidget(make_label("Wartet", "stState"))
        if voll:
            d = make_label("\n".join(["Zeile"] * cls.DETAIL_ZEILEN), "detail", True); col.addWidget(d)
        lay.addLayout(col, 1)
        probe.ensurePolished()
        h = probe.sizeHint().height() + (4 if voll else 0)
        probe.deleteLater()
        return h

    def fahre(self, auf, animiert=True):
        """Kachel auf die volle Höhe ausfahren (Schritt ist dran) oder auf die kleine Höhe einfahren."""
        ziel = self.voll if auf else self.klein
        if ziel == self.ziel_hoehe: return
        self.ziel_hoehe = ziel
        self.anim.stop()
        if not animiert or not self.isVisible():
            self.setFixedHeight(ziel); return
        self.anim.setStartValue(self.height()); self.anim.setEndValue(ziel); self.anim.start()
    def __init__(self, num, title, desc):
        super().__init__()
        self.setObjectName("schritt"); self.num = str(num)
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 10, 14, 10); lay.setSpacing(10)
        self.badge = PunktBadge(self.num)
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout(); col.setSpacing(1)
        col.addWidget(make_label(title, "rowTitle"))
        self.state = make_label("", "stState"); col.addWidget(self.state)
        self.detail = make_label("", "detail", True); self.detail.hide(); col.addWidget(self.detail)
        self.detail.setMaximumHeight(self.DETAIL_ZEILEN * QFontMetrics(self.detail.font()).lineSpacing() + 2)   # nie höher als reserviert
        self.actbox = QVBoxLayout(); self.actbox.setSpacing(6); col.addLayout(self.actbox)       # z. B. "Paket aussetzen"
        self.acts = []
        lay.addLayout(col, 1)
        self.setToolTip(desc)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.voll, self.klein = StepRow.reserve_hoehe_cached(), StepRow.kompakt_hoehe_cached()
        self.ziel_hoehe = self.klein; self.setFixedHeight(self.klein)
        self.anim = QVariantAnimation(self); self.anim.setDuration(240); self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(lambda v: self.setFixedHeight(int(v)))

    def set(self, state, text, detail=""):
        glyph = {"done": "✓", "failed": "✕", "off": "–", "active": "●"}.get(state, self.num)
        self.badge.setText(glyph); set_state(self.badge, state)
        self.state.setText(text); set_state(self.state, state)
        show = bool(detail) and state in ("active", "failed")
        self.detail.setText(detail if show else ""); self.detail.setVisible(show); set_state(self.detail, state)
        if detail and not show: self.setToolTip(detail)
        set_state(self, state)
        self.clear_actions()
        self.setEnabled(state != "off")
        self.fahre(state in ("active", "failed"))      # erst wenn der Schritt dran ist, fährt seine Kachel auf

    def clear_actions(self):
        for b in self.acts:
            b.setParent(None); b.deleteLater()      # sofort lösen, sonst bleibt der alte Knopf bis zum nächsten Zeichnen stehen
        self.acts = []

    def set_actions(self, actions):
        """actions: Liste (Text, Funktion). Die Knöpfe stehen untereinander unter dem Zustand."""
        self.clear_actions()
        for text, fn in actions:
            b = QPushButton(text); b.clicked.connect(fn); b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self.actbox.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft); self.acts.append(b)


class ScheduleDialog(QDialog):
    """Zeitplan, Optionen und Status in einem Fenster (die Karten gehören der Updates-Seite, hier liegen sie nur)."""
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setObjectName("root"); self.setWindowTitle("Zeitplan & Status"); self.setMinimumWidth(820)
        lay = QVBoxLayout(self); lay.setContentsMargins(20, 18, 20, 16); lay.setSpacing(14)
        lay.addWidget(make_label("Zeitplan & Status", "h1"))
        cols = QHBoxLayout(); cols.setSpacing(14)
        cols.addWidget(page.card_set, 1)
        cols.addWidget(page.card_status, 1)
        lay.addLayout(cols)
        row = QHBoxLayout(); lay.addLayout(row)
        self.hinweis = make_label("", "muted"); row.addWidget(self.hinweis, 1)
        self.apply_btn = QPushButton("Anwenden"); self.apply_btn.setObjectName("primary"); self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(page.apply); row.addWidget(self.apply_btn)
        b = QPushButton("Fertig"); b.clicked.connect(self.accept); row.addWidget(b)


class SystemDialog(QDialog):
    """Zeigt das erkannte System, aktive Repos und mögliche Zusatzquellen (nur Info, trägt nichts automatisch ein)."""
    def __init__(self, win):
        super().__init__(win)
        si = win.sys
        self.setObjectName("root"); self.setWindowTitle("System & Quellen"); self.resize(660, 720)
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame); outer.addWidget(sc)
        body = QWidget(); sc.setWidget(body)
        lay = QVBoxLayout(body); lay.setContentsMargins(20, 18, 20, 16); lay.setSpacing(14)
        lay.addWidget(make_label("System & Quellen", "h1"))

        nm, desc = DISTROS.get(si.kind, (si.name, "Kein Arch-System erkannt – dieses Tool braucht pacman und systemd." if si.kind == "foreign"
                                         else "Unbekanntes Arch-Derivat – das Tool läuft auf Arch-Basis (pacman)."))
        c = Card("Dein System"); lay.addWidget(c)
        c.lay.addWidget(make_label(f"{si.name}  ·  erkannt als: {nm}", "rowTitle"))
        c.lay.addWidget(make_label(desc, "desc", True))
        g = QGridLayout(); g.setHorizontalSpacing(14); g.setVerticalSpacing(6); g.setColumnStretch(1, 1); c.lay.addLayout(g)
        mb = win.mir
        rows = [("Kernel", os.uname().release), ("Repositories", ", ".join(si.repos) or "–"),
                ("CPU-Stufe", f"x86-64-v{si.cpu}" + ("  (v3-Pakete möglich)" if si.cpu >= 3 else "  (v3-Pakete laufen nicht)")),
                ("Mirror-Werkzeug", mb[2] if mb else "keines gefunden")]
        for i, (k, v) in enumerate(rows):
            g.addWidget(make_label(k, "muted"), i, 0, Qt.AlignmentFlag.AlignTop); g.addWidget(make_label(v, wrap=True), i, 1)

        c = Card("Was sich dazu nutzen lässt"); lay.addWidget(c)
        c.lay.addWidget(make_label("Zusatzquellen sind optional. Jede fremde Quelle vergrößert die Angriffsfläche: nur einrichten, wenn "
                                   "du sie brauchst und nur nach der offiziellen Anleitung. Das Tool trägt nichts automatisch ein.", "desc", True))
        for key, title, text, url in SOURCES:
            c.lay.addWidget(separator())
            st, label = source_state(si, key)
            c.lay.addWidget(make_label(title, "rowTitle")); c.lay.addWidget(make_label(text, "desc", True))
            lb = make_label(label, "detail", True); set_state(lb, {"ok": "done", "warn": "failed", "no": "failed"}.get(st, "idle"))
            c.lay.addWidget(lb)
            if st != "no":
                b = QPushButton("Anleitung öffnen"); b.clicked.connect(lambda _, u=url: subprocess.Popen(["xdg-open", u]))
                c.lay.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)

        c = Card("Wechsel zu einem anderen Arch-System"); lay.addWidget(c)
        c.lay.addWidget(make_label("Alle diese Systeme teilen pacman, PKGBUILDs und das AUR. Ein Umbau im laufenden Betrieb ist aber riskant: "
                                   "eine Neuinstallation ist fast immer sauberer.", "desc", True))
        for k, (n, d) in DISTROS.items():
            if k == si.kind: continue
            c.lay.addWidget(make_label(f"<b>{n}</b> – {d}", wrap=True))
        row = QHBoxLayout(); lay.addLayout(row); row.addStretch()
        b = QPushButton("Fertig"); b.setObjectName("primary"); b.clicked.connect(self.accept); row.addWidget(b)

class SettingsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setObjectName("root"); self.setWindowTitle("Einstellungen"); self.setMinimumWidth(540)
        lay = QVBoxLayout(self); lay.setContentsMargins(20, 18, 20, 16); lay.setSpacing(14)
        lay.addWidget(make_label("Einstellungen", "h1"))

        c = Card("Design"); lay.addWidget(c)
        g = QGridLayout(); g.setHorizontalSpacing(14); g.setVerticalSpacing(10); g.setColumnStretch(1, 1); c.lay.addLayout(g)
        self.theme_box = QComboBox()
        for n, v in THEMES: self.theme_box.addItem(n, v)
        self.theme_box.setCurrentIndex(max(0, self.theme_box.findData(str(cfg.value("theme", "system")))))
        self.accent_box = QComboBox()
        for n, v in ACCENTS:
            pm = QPixmap(16, 16); pm.fill(QColor(common.ORIG_PAL.color(QPalette.ColorRole.Highlight) if v == "system" else QColor(v)))
            self.accent_box.addItem(QIcon(pm), n, v)
        self.accent_box.setCurrentIndex(max(0, self.accent_box.findData(str(cfg.value("accent", "system")))))
        g.addWidget(make_label("Farbschema", "muted"), 0, 0); g.addWidget(self.theme_box, 0, 1)
        g.addWidget(make_label("Akzentfarbe", "muted"), 1, 0); g.addWidget(self.accent_box, 1, 1)
        c.lay.addWidget(make_label("Änderungen werden sofort übernommen.", "desc"))
        self.theme_box.currentIndexChanged.connect(self.design_changed)
        self.accent_box.currentIndexChanged.connect(self.design_changed)

        c = Card("Verhalten"); lay.addWidget(c)
        g = QGridLayout(); g.setHorizontalSpacing(14); g.setColumnStretch(1, 1); c.lay.addLayout(g)
        self.interval_box = QComboBox()
        for n, v in INTERVALS: self.interval_box.addItem(n, v)
        self.interval_box.setCurrentIndex(max(0, self.interval_box.findData(int(cfg.value("interval", 3)))))
        g.addWidget(make_label("Auf verfügbare Updates prüfen", "muted"), 0, 0); g.addWidget(self.interval_box, 0, 1)
        self.interval_box.currentIndexChanged.connect(lambda *_: (cfg.setValue("interval", self.interval_box.currentData()), win.apply_cfg()))
        c.lay.addWidget(separator())
        for key, default, title, desc in (
                ("audit", True, "Auf Sicherheitslücken prüfen", "Gleicht installierte Pakete mit der Arch-Sicherheitsdatenbank ab (arch-audit, braucht Internet)."),
                ("autopilot", False, "Sicherheits-Autopilot", "Prüft Pakete mit Lücken im Hintergrund mit einer KI (höchstens 2 Pakete alle 12 Stunden, mit niedriger Priorität): Belegt Geschlossenes, baut Fixes vor. Installiert wird nur nach deiner Freigabe. Nutzt dein KI-Kontingent."),
                ("notify", True, "Benachrichtigungen anzeigen", "Hinweis im Systray bei neuen Updates und nach einem Lauf."),
                ("selfcheck", True, "Nach neuen Tool-Versionen suchen", "Fragt alle 12 Stunden GitHub nach einem neuen Release dieses Tools.")):
            r = OptionRow(title, desc); r.toggle.setChecked(flag(key, default))
            r.toggle.toggled.connect(lambda on, k=key: (cfg.setValue(k, on), win.apply_cfg()))
            c.lay.addWidget(r)
        r = OptionRow("Beim Anmelden im Systray starten", "Das Tool startet unsichtbar im Systray und prüft im Hintergrund.")
        r.toggle.setChecked(autostart_enabled()); r.toggle.toggled.connect(set_autostart); c.lay.addWidget(r)

        c = Card("Info"); lay.addWidget(c)
        c.lay.addWidget(make_label(f"Visual Death SysUpdate · Version {VERSION}"))
        link = make_label(f'<a href="https://github.com/{REPO}" style="color:{theme["accent"]}">github.com/{REPO}</a>')
        link.setOpenExternalLinks(True); c.lay.addWidget(link)
        row = QHBoxLayout(); c.lay.addLayout(row)
        sb_ = QPushButton("System && Quellen …"); sb_.clicked.connect(win.open_system); row.addWidget(sb_)
        self.chk_btn = QPushButton("Jetzt nach Tool-Update suchen"); self.chk_btn.clicked.connect(self.check_tool)
        row.addWidget(self.chk_btn)
        self.inst_btn = QPushButton("Jetzt installieren"); self.inst_btn.setObjectName("primary"); self.inst_btn.hide()
        self.inst_btn.clicked.connect(win.self_update); row.addWidget(self.inst_btn); row.addStretch()
        self.chk_msg = make_label("", "desc", True); c.lay.addWidget(self.chk_msg)
        win.ver_cb = self.show_result            # Ergebnis der Prüfung hier im Dialog anzeigen
        self.finished.connect(lambda *_: setattr(win, "ver_cb", None))

        row = QHBoxLayout(); lay.addLayout(row); row.addStretch()
        b = QPushButton("Fertig"); b.setObjectName("primary"); b.clicked.connect(self.accept); row.addWidget(b)
        self.setFixedHeight(self.layout().totalHeightForWidth(540) if self.layout().hasHeightForWidth() else self.sizeHint().height())

    def check_tool(self):
        self.chk_btn.setEnabled(False); self.chk_btn.setText("Suche …"); self.inst_btn.hide()
        self.chk_msg.setText("Frage GitHub nach der neuesten Version …")
        self.win.check_self_update(True)
        if not self.win.selfproc: self.show_result("Prüfung nicht möglich.", False)   # Prüfung lief nicht an

    def show_result(self, text, new=False):
        self.chk_btn.setEnabled(True); self.chk_btn.setText("Jetzt nach Tool-Update suchen")
        self.chk_msg.setText(text); self.inst_btn.setVisible(new)

    def design_changed(self, *_):
        cfg.setValue("theme", self.theme_box.currentData()); cfg.setValue("accent", self.accent_box.currentData())
        apply_theme(self.win.app); self.win.update_tray_badge()

# ---------------------------------------------------------------- Hauptfenster

class UpdatesPage(QWidget):
    """Die frühere Hauptansicht der Update-App, jetzt eine Seite im Programmfenster."""
    header_changed = pyqtSignal(str, str, str)   # Untertitel, Pill-Text, Pill-Zustand
    badge_changed = pyqtSignal(int)              # Anzahl verfügbarer Updates (für die Seitenleiste)

    def __init__(self, app, host):
        super().__init__()
        self.app = app
        self.host = host
        self.setObjectName("content")
        self.was_active = False
        self.ticks = 0
        self.conf = load_conf()
        self.saved = None
        self.last = None           # (log, result) des letzten Laufs
        self.procs = {}
        self.counts = {}
        self.notified = 0
        self.selfproc = None
        self.mir_running = False
        self.suspproc = None; self.susp_cur = {}
        self.manual = False
        self.ver_cb = None
        self.upd_tag = self.upd_url = ""
        self.notified_ver = ""

        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        body = QWidget(); body.setObjectName("content"); outer.addWidget(body, 1)      # Cockpit: die Seite scrollt nicht
        lay = QVBoxLayout(body); lay.setContentsMargins(0, 0, 0, 6); lay.setSpacing(14)

        # Die Kopfzeile zeigt das Hauptfenster; hier liegen nur die Werte (siehe header_changed)
        self.subtitle = make_label(""); self.pill = make_label("", "pill")

        # Hinweis auf neue Tool-Version
        self.upd_card = Card(); self.upd_card.hide(); lay.addWidget(self.upd_card)
        self.upd_title = make_label("", "cardTitle"); self.upd_card.lay.addWidget(self.upd_title)
        self.upd_notes = make_label("", "desc", True); self.upd_card.lay.addWidget(self.upd_notes)
        urow = QHBoxLayout(); self.upd_card.lay.addLayout(urow)
        self.upd_btn = QPushButton("Jetzt aktualisieren"); self.upd_btn.setObjectName("primary")
        self.upd_btn.clicked.connect(self.self_update); urow.addWidget(self.upd_btn)
        b = QPushButton("Release ansehen"); b.clicked.connect(lambda: subprocess.Popen(["xdg-open", self.upd_url])); urow.addWidget(b)
        urow.addStretch()

        # Kacheln: das Wichtigste in vier Zahlen
        self.kacheln = KachelReihe([("Updates verfügbar", "–", None), ("Sicherheitslücken", "–", None),
                                    ("geprüft und sicher", "0", "ok"), ("nächster Lauf", "–", "info")])
        lay.addWidget(self.kacheln)

        # Karte: Zeitplan & Optionen
        self.card_set = c = Card("Einstellungen")
        self.opt_enable = OptionRow("Automatische Updates aktivieren",
                                    "Das System aktualisiert sich selbstständig im Hintergrund nach dem Zeitplan unten.")
        c.lay.addWidget(self.opt_enable)
        c.lay.addWidget(separator())
        grid = QGridLayout(); grid.setHorizontalSpacing(14); grid.setVerticalSpacing(8)
        self.mode = QComboBox(); [self.mode.addItem(n, v) for n, v in MODES]
        self.day = QComboBox(); [self.day.addItem(n, v) for n, v in DAYS]
        self.time = QTimeEdit(); self.time.setDisplayFormat("HH:mm")
        self.time.setFixedWidth(100)
        self.day_l, self.time_l = make_label("Wochentag", "muted"), make_label("Uhrzeit", "muted")
        grid.addWidget(make_label("Intervall", "muted"), 0, 0); grid.addWidget(self.mode, 0, 1)
        grid.addWidget(self.day_l, 1, 0); grid.addWidget(self.day, 1, 1)
        grid.addWidget(self.time_l, 2, 0); grid.addWidget(self.time, 2, 1, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(1, 1)
        c.lay.addLayout(grid)
        self.summary = make_label("", "desc", True); c.lay.addWidget(self.summary)
        c.lay.addWidget(separator())
        self.opt_snap = OptionRow("Vorher Btrfs-Snapshot anlegen",
                                  "Legt vor jedem Update mit Snapper einen Wiederherstellungspunkt an.")
        c.lay.addWidget(self.opt_snap)
        self.opt_aur = OptionRow("AUR-Pakete mitaktualisieren",
                                 "⚠ Risiko: erlaubt passwortloses 'sudo pacman' und überspringt die PKGBUILD-Prüfung.",
                                 "Erlaubt deinem Benutzer passwortloses 'sudo pacman' und überspringt die PKGBUILD-Prüfung.\n"
                                 "Ein kompromittiertes AUR-Paket würde ungeprüft installiert.")
        c.lay.addWidget(self.opt_aur)
        self.enable, self.snap, self.aur = self.opt_enable.toggle, self.opt_snap.toggle, self.opt_aur.toggle
        c.lay.addWidget(separator())
        c.lay.addWidget(make_label("Beim automatischen Update überspringen", "rowTitle"))
        self.ignore = QLineEdit(); self.ignore.setPlaceholderText("Paketnamen, durch Komma getrennt – z. B. pgadmin4-server")
        c.lay.addWidget(self.ignore)
        self.ignore_info = make_label("", "desc", True); c.lay.addWidget(self.ignore_info)
        self.susp_lay = QVBoxLayout(); self.susp_lay.setSpacing(6); c.lay.addLayout(self.susp_lay)      # ausgesetzte Pakete
        c.lay.addStretch()      # Inhalt oben halten, auch wenn die rechte Spalte höher ist

        # Karte: Status
        self.card_status = c = Card("Status")
        sg = QGridLayout(); sg.setHorizontalSpacing(14); sg.setVerticalSpacing(6); c.lay.addLayout(sg)
        self.st_next, self.st_last = make_label("–", wrap=True), make_label("–", wrap=True)
        sg.addWidget(make_label("Nächster Lauf", "muted"), 0, 0, Qt.AlignmentFlag.AlignTop); sg.addWidget(self.st_next, 0, 1)
        sg.addWidget(make_label("Letzter Lauf", "muted"), 1, 0, Qt.AlignmentFlag.AlignTop); sg.addWidget(self.st_last, 1, 1)
        self.st_ver = make_label(f"{VERSION}", wrap=True)
        sg.addWidget(make_label("Tool-Version", "muted"), 2, 0, Qt.AlignmentFlag.AlignTop); sg.addWidget(self.st_ver, 2, 1)
        self.sys = detect_system(); self.mir = mirror_backend(self.sys.kind)
        self.st_sys = make_label(f"{self.sys.name}", wrap=True)
        sysbtn = QPushButton("Details && Vorschläge"); sysbtn.setObjectName("flat"); sysbtn.clicked.connect(self.open_system)
        sg.addWidget(make_label("System", "muted"), 3, 0, Qt.AlignmentFlag.AlignTop)
        sgs = QHBoxLayout(); sgs.addWidget(self.st_sys); sgs.addWidget(sysbtn); sgs.addStretch(); sg.addLayout(sgs, 3, 1)
        self.st_mir = make_label("–", wrap=True)
        sg.addWidget(make_label("Mirrors", "muted"), 4, 0, Qt.AlignmentFlag.AlignTop); sg.addWidget(self.st_mir, 4, 1)
        self.mirbtn = QPushButton("Mirrors jetzt aktualisieren"); self.mirbtn.clicked.connect(self.mirrors_now)
        self.mirbtn.setToolTip("Bewertet die schnellsten Mirrors neu (je nach System cachyos-rate-mirrors oder reflector, dauert 1–2 Minuten).\n"
                               "Die alten Listen bleiben als *-backup in /etc/pacman.d erhalten.")
        sg.addWidget(self.mirbtn, 5, 1, Qt.AlignmentFlag.AlignLeft)
        sg.setColumnStretch(1, 1); c.lay.addStretch()

        self.sched = ScheduleDialog(self)

        # Karte: Ablauf – Schritte als Chips, darunter der Fortschrittsbalken
        self.flow_title = make_label("", "muted")
        self.card_flow = c = Card("Ablauf eines Updates", self.flow_title)
        self.rows = {}
        steps = QHBoxLayout(); steps.setSpacing(10); steps.setContentsMargins(0, 0, 0, 0)
        # Feste Höhe für den Ablauf: so hoch wie die größte Kachel (AUR mit vollem Detailtext). Die Karte bleibt immer so hoch;
        # jede Kachel ist klein, bis ihr Schritt dran ist, dann fährt sie auf diese Höhe auf (und danach wieder ein).
        hoehe = StepRow.reserve_hoehe_cached()
        for i, (key, title, desc) in enumerate(STEPS, 1):
            self.rows[key] = StepRow(i, title, desc); steps.addWidget(self.rows[key], 1, Qt.AlignmentFlag.AlignTop)
        steps_box = QWidget(); steps_box.setLayout(steps); steps_box.setFixedHeight(hoehe + 6); c.lay.addWidget(steps_box)      # +6: Luft zum Balken
        self.bar = FortschrittsBalken(); c.lay.addWidget(self.bar)
        brow = QHBoxLayout(); c.lay.addLayout(brow)
        self.live = make_label("", "mono", False); self.live.hide(); brow.addWidget(self.live, 1)
        self.live.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)      # lange Zeile wird gekürzt, wächst nicht in die Höhe
        self.live.setMinimumHeight(QFontMetrics(self.live.font()).lineSpacing() + 2)
        sp = self.live.sizePolicy(); sp.setRetainSizeWhenHidden(True); self.live.setSizePolicy(sp)      # Platz bleibt, wenn kein Update läuft
        self.pct = make_label("", "kachelZahl"); self.pct.setStyleSheet("font-size: 16px;"); self.pct.hide(); brow.addWidget(self.pct)
        self.cur_run = None; self.dl_hist = []; self._live_text = ""; self._spin = 0
        self.spinner = QTimer(self); self.spinner.timeout.connect(self.spin_tick); self.spinner.start(110)
        lay.addWidget(c)

        # Karte: Visual-Death-Programme. Auf Visual Death OS die Liste aller installierten Programme, auf jedem anderen System
        # nur ein Hinweis: dort aktualisiert SysUpdate wie immer ausschließlich das System.
        self.vd_chip = make_label("● VISUAL DEATH OS ERKANNT" if VD_OS else "○ KEIN VISUAL DEATH OS", "pill")
        set_state(self.vd_chip, "run" if VD_OS else "off")
        self.card_vd = c = Card("Visual-Death-Programme auf diesem Rechner", self.vd_chip)
        self.vd_liste = QVBoxLayout(); self.vd_liste.setSpacing(6); c.lay.addLayout(self.vd_liste)
        self.vd_hinweis = make_label("Wird geprüft …" if VD_OS else
                                     "SysUpdate erkennt: kein Visual Death OS auf diesem Rechner. Es aktualisiert nur das System, so wie bisher. "
                                     "Visual-Death-Programme werden hier nicht angefasst.", "desc", True)
        c.lay.addWidget(self.vd_hinweis)
        self.vd_proc = None
        lay.addWidget(c)

        # Karte: Live-Log (scrollt nur in sich selbst)
        self.rawbtn = QPushButton("Rohausgabe"); self.rawbtn.setObjectName("flat"); self.rawbtn.setCheckable(True)
        self.rawbtn.setToolTip("Alle Zeilen unverändert (an) oder ausgewertete Ereignisse mit Symbolen (aus)")
        self.rawbtn.setChecked(flag("rawview", True))      # Standard: Rohausgabe, Auswahl wird gemerkt
        self.rawbtn.toggled.connect(lambda on: (cfg.setValue("rawview", on), self.refresh_liveview()))
        self.card_log = c = Card("Live-Log", self.rawbtn)
        self.liveview = QTextEdit(); self.liveview.setReadOnly(True); self.liveview.setMinimumHeight(120)
        self.liveview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.liveview.setFont(QFont("monospace", 9)); c.lay.addWidget(self.liveview, 1)

        # Karte: Verfügbare Updates
        self.card_upd = c = Card("Updates und Sicherheit")
        self.repolabel = make_label("System (pacman): nicht geprüft", wrap=True)
        self.aurlabel = make_label("AUR: nicht geprüft", wrap=True)
        self.auditlabel = make_label("Sicherheit (arch-audit): nicht geprüft", wrap=True); self.audit = []; self.audit_closed = []; self.audit_ready = {}; self.ap_thread = None
        self.audit_expanded = False; self.audit_roles = {}
        self.auditmore = QPushButton(); self.auditmore.setObjectName("flat"); self.auditmore.setVisible(False)
        self.auditmore.setCursor(Qt.CursorShape.PointingHandCursor); self.auditmore.clicked.connect(self.toggle_audit)
        self.auditok = make_label("", wrap=True); self.auditok.setStyleSheet(f"color: {theme['ok']};"); self.auditok.setVisible(False)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame); sc.setStyleSheet("QScrollArea { background: transparent; }")
        inner = QWidget(); inner.setStyleSheet("background: transparent;"); il = QVBoxLayout(inner); il.setContentsMargins(0, 0, 6, 0); il.setSpacing(10)
        for w in (self.repolabel, self.aurlabel, self.auditlabel, self.auditok): il.addWidget(w)
        il.addWidget(self.auditmore, 0, Qt.AlignmentFlag.AlignLeft); il.addStretch()
        sc.setWidget(inner); c.lay.addWidget(sc, 1)
        arow = QHBoxLayout(); c.lay.addLayout(arow)
        self.checkbtn = QPushButton("Jetzt prüfen"); self.checkbtn.clicked.connect(self.check_updates); arow.addWidget(self.checkbtn)
        self.aurbtn = QPushButton("AUR im Terminal installieren"); self.aurbtn.clicked.connect(self.install_aur)
        self.aurbtn.setEnabled(False); arow.addWidget(self.aurbtn); arow.addStretch()
        self.secbtn = QPushButton("Sicherheit: Details && Beheben …"); self.secbtn.setEnabled(False)
        self.secbtn.setToolTip("Erklärt jedes betroffene Paket (wozu, wer braucht es, läuft ein Dienst) und zeigt, was sich beheben lässt.")
        self.secbtn.clicked.connect(self.open_security); c.lay.addWidget(self.secbtn, 0, Qt.AlignmentFlag.AlignLeft)

        row = QHBoxLayout(); row.setSpacing(14); row.addWidget(self.card_upd, 5); row.addWidget(self.card_log, 8)
        lay.addLayout(row, 1)

        # Fußleiste
        foot = QFrame(); foot.setObjectName("content"); outer.addWidget(foot)
        fl = QHBoxLayout(foot); fl.setContentsMargins(22, 8, 22, 16); fl.setSpacing(8)
        b = QPushButton("Schließen"); b.setObjectName("flat"); b.setToolTip("Fenster schließen, das Tool läuft im Systray weiter")
        b.clicked.connect(lambda: self.host.hide()); fl.addWidget(b); self.foot, self.closebtn = foot, b
        self.schedbtn = QPushButton("⚙  Zeitplan && Status"); self.schedbtn.setObjectName("flat")
        self.schedbtn.setToolTip("Zeitplan, Snapshot, AUR und Ausnahmen einstellen; Status von Mirrors und System")
        self.schedbtn.clicked.connect(self.open_schedule); fl.addWidget(self.schedbtn)
        self.feedback = make_label("", "muted"); self.feedback.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred); fl.addWidget(self.feedback, 1)
        self.spendebtn = QPushButton("☕  I need a Dollar or Coffee"); self.spendebtn.setObjectName("spende")
        self.spendebtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spendebtn.setToolTip("Gefällt dir das Tool? Spendier einen Kaffee. Öffnet den Browser.")
        self.spendebtn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.spendebtn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SPENDEN_URL)))
        fl.addWidget(self.spendebtn)
        self.rebootbtn = QPushButton("↻  System neu starten"); self.rebootbtn.setObjectName("danger"); self.rebootbtn.hide()
        self.rebootbtn.clicked.connect(self.ask_reboot); self.rebootbtn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        fl.addWidget(self.rebootbtn)
        b = self.logbtn = QPushButton("Log anzeigen"); b.clicked.connect(self.show_log); b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed); fl.addWidget(b)
        b = self.runbtn = QPushButton("Jetzt ausführen"); b.setObjectName("primary"); b.clicked.connect(self.run_now); b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed); fl.addWidget(b)
        self.applybtn = QPushButton("Anwenden"); self.applybtn.hide()
        self.applybtn.clicked.connect(self.apply); self.applybtn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed); fl.addWidget(self.applybtn)

        # Systray
        self.tray = QSystemTrayIcon(app_icon(), self)
        menu = QMenu()
        def add(text, fn):
            a = QAction(text, menu); a.triggered.connect(fn); menu.addAction(a); return a
        add("Öffnen", self.show_window)
        menu.addSeparator()
        add("Auf Systemupdates prüfen", lambda: self.check_updates(True))
        add("Jetzt aktualisieren", self.run_now)
        menu.addSeparator()
        add("Nach Tool-Update suchen", lambda: self.check_self_update(True))
        self.act_upd = add("", self.self_update); self.act_upd.setVisible(False)   # nur bei neuer Version
        add("Einstellungen", self.open_settings)
        menu.addSeparator()
        add("Verlassen", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.show_window() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.setToolTip("Visual Death SysUpdate")
        self.tray.show()
        self.tray.messageClicked.connect(self.show_window)
        self._menu = menu

        for w in (self.mode, self.day):
            w.currentIndexChanged.connect(self.changed)
        self.time.timeChanged.connect(self.changed)
        for t in (self.enable, self.snap, self.aur):
            t.toggled.connect(self.changed)
        self.ignore.textChanged.connect(self.changed)
        self.load()
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(2000)
        self.dreher = TrayAnimation(self.tray, app_icon(), self.update_tray_badge, self)
        self.wache = QTimer(self); self.wache.timeout.connect(self.watch_activity); self.wache.start(1000)
        self.checker = QTimer(self); self.checker.timeout.connect(lambda: self.check_updates(True)); self.checker.start(int(cfg.value("interval", 3)) * 3600 * 1000)
        QTimer.singleShot(8000, lambda: self.check_updates(True))
        self.rtimer = QTimer(self); self.rtimer.timeout.connect(self.refresh_reboot); self.rtimer.start(60_000)
        self.restarter = QTimer(self); self.restarter.timeout.connect(self.restart_if_updated); self.restarter.start(60_000)
        QTimer.singleShot(4000, self.refresh_reboot)
        self.vchecker = QTimer(self); self.vchecker.timeout.connect(self.check_self_update); self.vchecker.start(12 * 3600 * 1000)
        QTimer.singleShot(20000, self.check_self_update)
        self.apply_cfg()
        self.poll()

    # ---- Fenster
    NOTIF = ("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications")

    def notify(self, title, text, icon=QSystemTrayIcon.MessageIcon.Information):
        """Desktop-Meldung mit „Öffnen“-Aktion. Qt's messageClicked kommt auf vielen Desktops (z. B. KDE) nie an –
        deshalb direkt über D-Bus senden und die ActionInvoked-Antwort selbst auswerten."""
        if not flag("notify"): return
        try:
            from PyQt6.QtCore import QMetaType
            from PyQt6.QtDBus import QDBus, QDBusArgument, QDBusConnection, QDBusMessage
            bus = QDBusConnection.sessionBus()
            if not bus.isConnected(): raise RuntimeError("kein D-Bus")
            if getattr(self, "_notif_ids", None) is None:
                self._notif_ids = set()
                bus.connect(self.NOTIF_SERVICE, self.NOTIF[1], self.NOTIF[2], "ActionInvoked", "us", self._notif_action)
            msg = QDBusMessage.createMethodCall(*self.NOTIF, "Notify")
            # D-Bus verlangt genaue Typen: replaces_id = uint32, actions = string-Liste
            msg.setArguments(["Visual Death SysUpdate", QDBusArgument(0, QMetaType.Type.UInt.value), "visual-death-sysupdate", title, text,
                              QDBusArgument(["default", "Öffnen"], QMetaType.Type.QStringList.value), {}, 10000])
            reply = bus.call(msg, QDBus.CallMode.Block, 1500)
            if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments(): raise RuntimeError("keine Antwort")
            self._notif_ids.add(int(reply.arguments()[0]))
        except Exception:
            self.tray.showMessage(title, text, icon)

    NOTIF_SERVICE = "org.freedesktop.Notifications"

    @pyqtSlot("uint", "QString")
    def _notif_action(self, nid, key):
        if nid in getattr(self, "_notif_ids", ()) and key == "default":
            self._notif_ids.discard(nid)
            self.show_window()

    def apply_cfg(self):
        self.auditlabel.setVisible(flag("audit", True))
        if not flag("audit", True): self.auditmore.setVisible(False)
        self.checker.start(int(cfg.value("interval", 3)) * 3600 * 1000)
        if flag("selfcheck"): self.vchecker.start(12 * 3600 * 1000)
        else: self.vchecker.stop()

    def open_system(self):
        SystemDialog(self).exec()

    def open_settings(self):
        SettingsDialog(self).exec()

    def show_window(self):
        self.host.bring_to_front()
        self.host.go_to(("updates", ""))

    def quit(self):
        # Tray-Icon sofort entfernen, Timer/Prozesse stoppen, notfalls hart beenden
        self.tray.setVisible(False)
        for t in (self.timer, self.checker, self.vchecker, self.spinner, self.restarter): t.stop()
        if self.ap_thread:        # Hintergrundlauf sauber beenden (bricht laufende Bauten ab)
            self.ap_worker.cancel = True; self.ap_thread.quit(); self.ap_thread.wait(8000)
        for p in list(self.procs.values()) + [self.selfproc, self.aurproc if hasattr(self, "aurproc") else None]:
            if p: p.kill(); p.waitForFinished(500)
        self.app.quit()
        QTimer.singleShot(1500, lambda: os._exit(0))

    def reflow(self):
        """Cockpit: feste Anordnung, nichts umzuordnen (Platzhalter für ältere Aufrufe)."""

    def open_schedule(self):
        self.sched.show(); self.sched.raise_(); self.sched.activateWindow()

    def fit_footer(self):
        """Fußleiste an die Breite anpassen: erst wird der Kaffee-Knopf kurz, dann verschwindet er, dann werden alle
        Beschriftungen kurz. Der Neustart-Knopf hat Vorrang und wird nie abgeschnitten."""
        if not hasattr(self, "applybtn"):
            return
        spende = SPENDEN_URL.startswith("https://")
        voll = ("☕  I need a Dollar or Coffee", "↻  System neu starten", "Log anzeigen", "Jetzt ausführen")
        kurz = ("☕", "↻  Neustart", "Log", "Ausführen")
        stufen = ((voll[0], voll[1:]), (kurz[0], voll[1:]), (None, voll[1:]), (kurz[0], kurz[1:]), (None, kurz[1:]))
        rand = self.foot.layout().contentsMargins()
        platz = self.width() - rand.left() - rand.right()
        for kaffee, (neustart, log, lauf) in stufen:
            self.rebootbtn.setText(neustart); self.logbtn.setText(log); self.runbtn.setText(lauf)
            self.schedbtn.setText("⚙  Zeitplan && Status" if kaffee == voll[0] else "⚙")
            self.spendebtn.setText(kaffee or kurz[0]); self.spendebtn.setVisible(spende and kaffee is not None)
            knoepfe = [k for k in (self.closebtn, self.schedbtn, self.spendebtn, self.rebootbtn, self.logbtn, self.runbtn, self.applybtn)
                       if not k.isHidden()]
            for k in knoepfe:
                k.ensurePolished()
            if sum(k.sizeHint().width() for k in knoepfe) + self.foot.layout().spacing() * (len(knoepfe) + 1) <= platz:
                break

    def resizeEvent(self, e):
        self.fit_footer()
        super().resizeEvent(e); self.reflow()

    def set_live(self, show=True):
        """Das Protokoll ist im Cockpit immer sichtbar."""
        self.refresh_liveview()

    def spin_tick(self):
        """Kleiner Spinner vor der Statuszeile: zeigt, dass das Tool lebt, auch wenn pacman gerade nichts ausgibt."""
        self.pct.setVisible(False)       # das Prozent steht jetzt im Balken selbst
        if not self.live.isVisible(): return
        self._spin = (self._spin + 1) % 10
        self.live.setText("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[self._spin] + "  " + self._live_text)

    def refresh_liveview(self):
        sb = self.liveview.verticalScrollBar(); at_end = sb.value() >= sb.maximum() - 4; pos = sb.value()
        h = f'<span style="color:{theme["muted"]}">Noch kein Lauf aufgezeichnet.</span>' if self.cur_run is None \
            else timeline_html(self.cur_run, self.rawbtn.isChecked())
        if h == getattr(self, "_lv_html", None): return      # unverändert: nicht neu setzen (Scroll/Auswahl erhalten)
        self._lv_html = h; self.liveview.setHtml(h)
        sb.setValue(sb.maximum() if at_end else pos)

    # ---- Einstellungen
    def ui_state(self):
        return (self.enable.isChecked(), self.mode.currentData(), self.day.currentData(),
                self.time.time().toString("HH:mm"), self.snap.isChecked(), self.aur.isChecked(), norm_ignore(self.ignore.text()))

    def refresh_ignore_info(self):
        sysign = system_ignored()
        self.ignore_info.setText("Diese Pakete aktualisieren weder pacman noch paru im automatischen Lauf, bis du sie hier entfernst."
                                 + (f"\nZusätzlich in /etc/pacman.conf (IgnorePkg) eingetragen: {', '.join(sysign)}" if sysign else ""))

    def load(self):
        c = self.conf = load_conf()
        for w in (self.mode, self.day, self.time, self.enable, self.snap, self.aur, self.ignore): w.blockSignals(True)
        self.ignore.setText(", ".join(n for n in c.get("IGNORE", "").split(",") if n)); self.refresh_ignore_info()
        self.refresh_suspended()
        self.enable.setChecked(sh("systemctl", "is-enabled", "auto-update.timer").stdout.strip() == "enabled")
        self.mode.setCurrentIndex(max(0, self.mode.findData(c["MODE"])))
        self.day.setCurrentIndex(max(0, self.day.findData(c["DAY"])))
        self.time.setTime(QTime.fromString(c["TIME"], "HH:mm"))
        self.snap.setChecked(c["SNAPSHOT"] == "1")
        self.aur.setChecked(c.get("AUR") == "1")
        for w in (self.mode, self.day, self.time, self.enable, self.snap, self.aur, self.ignore): w.blockSignals(False)
        self.saved = self.ui_state()
        self.changed(); self.refresh_status(); self.load_last()

    def changed(self, *_):
        on = self.enable.isChecked(); m = self.mode.currentData()
        for w in (self.mode, self.snap, self.aur, self.ignore): w.setEnabled(on)
        self.day.setEnabled(on and m == "weekly"); self.time.setEnabled(on and m != "boot")
        self.day_l.setEnabled(self.day.isEnabled()); self.time_l.setEnabled(self.time.isEnabled())
        t = self.time.time().toString("HH:mm")
        if not on: s = "Automatische Updates sind ausgeschaltet."
        elif m == "daily": s = f"Das System wird jeden Tag um {t} Uhr aktualisiert."
        elif m == "weekly": s = f"Das System wird jeden {self.day.currentText()} um {t} Uhr aktualisiert."
        else: s = "Das System wird 5 Minuten nach jedem Start aktualisiert."
        self.summary.setText(s)
        dirty = self.saved is not None and self.ui_state() != self.saved
        self.applybtn.setEnabled(dirty); self.applybtn.setVisible(dirty); self.fit_footer()
        self.sched.apply_btn.setEnabled(dirty); self.sched.hinweis.setText("● Ungespeichert" if dirty else "")
        self.feedback.setText("● Ungespeichert" if dirty else self.feedback.text() if self.feedback.property("keep") else "")
        self.refresh_header()
        self.render_steps(self.was_active, self.cur_run if self.was_active else (self.last[0] if self.last else None), None if self.was_active or not self.last else self.last[1])

    # ---- Anzeige
    def hinweise(self):
        """Dinge, die Aufmerksamkeit brauchen: Neustart empfohlen, Sicherheitslücken mit Fix, fehlgeschlagener Lauf."""
        h = []
        if getattr(self, "reboot_reasons", None): h.append("Neustart empfohlen")
        fix = [a for a in self.audit if a["fix"]]
        if fix: h.append(f"{len(fix)} Sicherheits-Fix" + ("es" if len(fix) > 1 else ""))
        return h

    def refresh_header(self, running=None):
        running = self.was_active if running is None else running
        failed = bool(self.last) and self.last[1] not in (None, "success") and not running
        if running:
            self.pill.setText("● UPDATE LÄUFT"); set_state(self.pill, "run"); self.subtitle.setText("Das System wird gerade aktualisiert")
        elif failed:
            self.pill.setText("● LETZTER LAUF FEHLGESCHLAGEN"); set_state(self.pill, "err")
            self.subtitle.setText(self.schedule_text(self.saved) if self.saved and self.saved[0] else "Keine automatischen Updates geplant")
        elif self.hinweise():
            self.pill.setText("● ACHTUNG: " + ", ".join(self.hinweise()).upper()); set_state(self.pill, "warn")
            self.subtitle.setText(self.schedule_text(self.saved) if self.saved and self.saved[0] else "Keine automatischen Updates geplant")
        elif self.saved and self.saved[0]:
            self.pill.setText("● SYSTEM IDLE"); set_state(self.pill, "on")
            self.subtitle.setText(self.schedule_text(self.saved))
        else:
            self.pill.setText("AUTO-UPDATE AUS"); set_state(self.pill, "off"); self.subtitle.setText("Keine automatischen Updates geplant")
        self.header_changed.emit(self.subtitle.text(), self.pill.text(), self.pill.property("state") or "off")

    def schedule_text(self, s):
        _, m, d, t, *_ = s
        if m == "daily": return f"Täglich um {t} Uhr"
        if m == "weekly": return f"Jeden {dict((v, n) for n, v in DAYS)[d]} um {t} Uhr"
        return "5 Min. nach dem Systemstart"

    def refresh_status(self):
        mode = self.conf.get("MODE")
        nxt = parse_ts(sh("systemctl", "show", "auto-update.timer", "-p", "NextElapseUSecRealtime", "--value").stdout)
        self.next_run = nxt
        if self.saved and not self.saved[0]: self.st_next.setText("– (deaktiviert)")
        elif nxt: self.st_next.setText(f"{fmt_dt(nxt)}  ({fmt_delta(QDateTime.currentDateTime().secsTo(nxt))})")
        elif mode == "boot": self.st_next.setText("5 Minuten nach dem nächsten Systemstart")
        else: self.st_next.setText("–")
        ts = parse_ts(sh("systemctl", "show", "auto-update.service", "-p", "ExecMainExitTimestamp", "--value").stdout)
        _inv, res = last_run_state()
        if not ts:       # nach einem Neustart kennt systemd den Zeitpunkt nicht mehr -> aus dem Journal lesen
            run = self.fetch_run(); t = run.done or run.last
            if t: ts = QDateTime.fromSecsSinceEpoch(int(t.timestamp()))
        if ts:
            ok = res == "success"
            self.st_last.setText(f"{fmt_dt(ts)}\n{'✓' if ok else '✕'} {RESULTS.get(res, res or '–')}")
        else:
            self.st_last.setText("Noch nie ausgeführt")
        self.refresh_mirrors(); self.refresh_kacheln()

    def fetch_run(self):
        """Journal des aktuellen/letzten Laufs holen und auswerten (None, wenn es keinen gibt)."""
        inv, _res = last_run_state()
        raw = sh("journalctl", f"_SYSTEMD_INVOCATION_ID={inv}", "-o", "short-iso", "--no-pager").stdout if inv else ""
        r = parse_run(raw)
        # Ältere Läufe: paru lief in einer eigenen Login-Session (anderes Journal-Feld) -> Zeilen nachladen
        if "aur" in r.phases and r.c["aur"].events <= 1:
            since = r.start["aur"].strftime("%Y-%m-%d %H:%M:%S")
            cmd = ["journalctl", "--since", since, "-o", "short-iso", "--no-pager", f"_UID={os.getuid()}", "SYSLOG_IDENTIFIER=systemd-inhibit"]
            if r.done: cmd[3:3] = ["--until", DT.fromtimestamp(r.done.timestamp() + 3).strftime("%Y-%m-%d %H:%M:%S")]   # +3 s: die letzte Zeile liegt oft in derselben Sekunde
            extra = sh(*cmd).stdout
            if extra.strip():
                lines = list(dict.fromkeys(l for l in (raw + "\n" + extra).splitlines() if l.strip()))   # ohne Doppelte
                lines.sort(key=lambda l: l[:19])
                r = parse_run("\n".join(lines))
        return r

    def refresh_mirrors(self):
        """Mirror-Stand: Alter der Mirrorlist und nächste automatische Bewertung (Timer des Mirror-Werkzeugs)."""
        if not self.mir:
            self.st_mir.setText("kein Mirror-Dienst gefunden" + (" (Manjaro: pacman-mirrors nutzen)" if self.sys.kind == "manjaro"
                                else " – z. B. 'sudo pacman -S reflector'"))
            self.mirbtn.setEnabled(False); return
        svc, tim, name = self.mir
        try: mt = os.path.getmtime("/etc/pacman.d/mirrorlist"); age = (time.time() - mt) / 86400; when = DT.fromtimestamp(mt)
        except OSError: self.st_mir.setText("keine Mirrorlist gefunden"); self.mirbtn.setEnabled(False); return
        if self.mir_running: self.st_mir.setText("wird gerade neu bewertet …"); return
        days = int(age)
        txt = f"zuletzt bewertet: {when:%d.%m.%Y %H:%M} ({'heute' if days == 0 else 'vor 1 Tag' if days == 1 else f'vor {days} Tagen'})"
        if sh("systemctl", "is-enabled", tim).stdout.strip() == "enabled":
            nxt = parse_ts(sh("systemctl", "show", tim, "-p", "NextElapseUSecRealtime", "--value").stdout)
            txt += f"\nautomatisch wieder: {nxt.toString('dd.MM.yyyy')}" if nxt else f"\nautomatische Bewertung aktiv ({name})"
        else:
            txt += "\nautomatische Bewertung ist aus" + (" – Mirrors sind veraltet" if days > 45 else "")
        self.st_mir.setText(txt); self.mirbtn.setEnabled(True)

    def mirrors_now(self):
        if self.mir_running or not self.mir: return
        svc, tim, name = self.mir
        extra = "" if name == "cachyos-rate-mirrors" else "\n\nHinweis: reflector überschreibt die Mirrorlist; ich lege vorher eine Sicherung mirrorlist-backup an."
        if QMessageBox.question(self, "Mirrors aktualisieren", f"Die schnellsten Mirrors mit {name} neu bewerten?\n\n"
                                f"Das dauert ein bis zwei Minuten. Die bisherigen Listen bleiben als *-backup in /etc/pacman.d erhalten.{extra}") \
                != QMessageBox.StandardButton.Yes: return
        if name == "cachyos-rate-mirrors": r = sh("pkexec", "/usr/bin/systemctl", "start", "--no-block", svc)
        else: r = sh("pkexec", "/bin/sh", "-c", f"cp -a /etc/pacman.d/mirrorlist /etc/pacman.d/mirrorlist-backup && /usr/bin/systemctl start --no-block {svc}")
        if r.returncode: QMessageBox.warning(self, "Fehler", r.stderr or "Abgebrochen"); return
        self.mir_running = True; self.mirbtn.setEnabled(False); self.mirbtn.setText("Bewerte Mirrors …"); self.refresh_mirrors()

    def mirrors_finished(self):
        res = sh("systemctl", "show", self.mir[0], "-p", "Result", "--value").stdout.strip()
        self.mir_running = False; self.mirbtn.setText("Mirrors jetzt aktualisieren"); self.refresh_mirrors()
        ok = res == "success"
        self.flash("✓ Mirrors aktualisiert" if ok else f"✕ Mirror-Bewertung fehlgeschlagen ({res})", 8000)
        self.notify("Mirrors", "Mirrors wurden neu bewertet." if ok else f"Mirror-Bewertung fehlgeschlagen ({res}).",
                    QSystemTrayIcon.MessageIcon.Information if ok else QSystemTrayIcon.MessageIcon.Warning)

    def aktive_schritte(self):
        enabled = {"snapshot": self.conf.get("SNAPSHOT", "1") == "1", "pacman": True, "lab": True, "aur": self.conf.get("AUR") == "1"}
        return [k for k, _, _ in STEPS if enabled.get(k, True)]

    def bar_abschnitte(self, r, cur):
        """Gesamtbalken: je Schritt ein Abschnitt in seiner Farbe. Fertige sind voll, der laufende füllt sich nach seinem Stand."""
        keys = self.aktive_schritte()
        if cur not in keys: self.bar.set_segmente([], []); return
        i_cur = keys.index(cur)
        wert = None if self.bar.indeterminate() else max(0.0, min(1.0, (self.bar.val - self.bar.lo) / (self.bar.hi - self.bar.lo)))
        anteile = [1.0 if i < i_cur else (wert or 0.0) if i == i_cur else 0.0 for i in range(len(keys))]
        self.bar.set_segmente([SEG_FARBEN[k] for k in keys], anteile, i_cur,
                              wert is None or (cur == "aur" and getattr(self, "_baut_jetzt", False)))

    def render_steps(self, running, r, result=None):
        """Zeigt den Ablauf: live (running), letzter Lauf (result) oder Vorschau."""
        have = r is not None and bool(r.phases)
        keys = [k for k, _, _ in STEPS]
        info = {}; now = DT.now()
        enabled = {"snapshot": self.conf.get("SNAPSHOT", "1") == "1", "pacman": True, "lab": True, "aur": self.conf.get("AUR") == "1"}
        def times(k):
            a = r.start.get(k); b = r.end.get(k) or (r.done if r.done else None)
            return a, b
        self.bar.set_mode("run" if running else ("over" if result not in (None, "success") and have else
                                                 "clear" if have and result is not None else "ready"))
        if not running:       # Lauf fertig: alle Abschnitte in ihren Farben, sonst ein einfacher Balken
            ak = [k for k in keys if enabled.get(k, True)]
            self.bar.set_segmente([SEG_FARBEN[k] for k in ak], [1.0] * len(ak), -1, False) if self.bar.mode == "clear" else self.bar.set_segmente([], [])
        if running and r is not None:
            cur = r.phases[-1] if r.phases else next((k for k in keys if enabled[k]), "pacman")
            self.flow_title.setText(f"Läuft seit {r.first:%H:%M:%S} · {fmt_dur((now - r.first).total_seconds())}" if r.first else "Läuft gerade")
            for k in keys:
                a, b = times(k)
                if k in r.phases and k != cur:
                    info[k] = ("done", f"Fertig · {fmt_dur((b - a).total_seconds())}" if a and b else "Fertig",
                               f"{a:%H:%M:%S} – {b:%H:%M:%S} · {run_summary(r, k)}".rstrip(" ·") if a and b else "")
                elif k == cur:
                    el = fmt_dur((now - a).total_seconds()) if a else ""
                    info[k] = ("active", f"Läuft · {el}" if el else "Läuft …", (f"seit {a:%H:%M:%S} · " if a else "") + run_activity(r, k))
                elif not enabled[k] and k not in r.phases: info[k] = ("off", "Übersprungen", "")
                else: info[k] = ("idle", "Wartet", "")
        elif have and result is not None:
            fail = result != "success"
            bad = next((k for k in r.phases if any(e[1] == k and e[2] == "err" for e in r.events)), r.phases[-1]) if fail else None
            end = r.done or r.last
            self.flow_title.setText(f"Letzter Lauf · {r.first:%d.%m. %H:%M} · {fmt_dur((end - r.first).total_seconds())}")
            for k in keys:
                a, b = times(k)
                if k not in r.phases: info[k] = ("off", "Nicht ausgeführt", ""); continue
                dur = f" · {fmt_dur((b - a).total_seconds())}" if a and b else ""
                span = f"{a:%H:%M:%S} – {b:%H:%M:%S} · " if a and b else ""
                info[k] = ("failed", "Fehler" + dur, span.rstrip(" ·") + "\n" + fail_text(r, k)) if k == bad else \
                          ("done", "Fertig" + dur, (span + run_summary(r, k)).rstrip(" ·"))
        else:
            self.flow_title.setText("Geplanter Ablauf")
            on = self.enable.isChecked()
            for k in keys:
                en = {"snapshot": self.snap.isChecked(), "pacman": True, "lab": True, "aur": self.aur.isChecked()}[k]
                info[k] = ("idle", "Geplant", "") if on and en else ("off", "Aus", "")
        for k, (st, text, detail) in info.items(): self.rows[k].set(st, text, detail)
        if have and not running and result not in (None, "success") and info.get("aur", ("",))[0] == "failed":
            skip = set(norm_ignore(self.ignore.text()).split(",")) | {p[0] for p in read_suspended()}
            pairs = [(n, v) for n, v in failed_pkg_versions(r) if n not in skip]
            if pairs:
                names = [n for n, _v in pairs]; label = ", ".join(names[:2])
                self.rows["aur"].set_actions([
                    (f"„{label}“ aussetzen, bis ein Folge-Update kommt", lambda _=False, p=pairs: self.suspend_pkgs(p)),
                    (f"„{label}“ dauerhaft überspringen", lambda _=False, n=names: self.add_ignore(n))])

    def suspend_pkgs(self, pairs):
        """Pakete aussetzen: Das Tool merkt sich die fehlgeschlagene Version und versucht es wieder, sobald es eine andere gibt."""
        args = ["pkexec", "/usr/local/bin/auto-update-apply", "suspend"] + [x for p in pairs for x in p]
        r = sh(*args)
        if r.returncode: QMessageBox.warning(self, "Fehler", r.stderr or "Abgebrochen"); return
        self.flash("✓ Ausgesetzt – das Tool prüft selbst, ob ein Folge-Update erscheint", 8000)
        self.refresh_suspended(); self.check_suspended(); self.changed()

    def resume_pkgs(self, names):
        r = sh("pkexec", "/usr/local/bin/auto-update-apply", "resume", *names)
        if r.returncode: QMessageBox.warning(self, "Fehler", r.stderr or "Abgebrochen"); return
        self.flash("✓ Wieder aufgenommen – wird beim nächsten Lauf versucht", 8000)
        self.refresh_suspended(); self.changed()

    def refresh_suspended(self):
        """Liste der ausgesetzten Pakete in den Einstellungen (mit Stand des Betreuers, falls schon geprüft)."""
        while self.susp_lay.count():
            w = self.susp_lay.takeAt(0).widget()
            if w: w.setParent(None); w.deleteLater()
        items = read_suspended()
        if not items: return
        self.susp_lay.addWidget(make_label("Ausgesetzt – wartet auf Folge-Update", "rowTitle"))
        for pkg, ver, date in items:
            cur = self.susp_cur.get(pkg)
            state = ("prüfe …" if cur is None else
                     f"✓ Folge-Update da: {cur} – wird beim nächsten Lauf versucht" if cur != ver else f"wartet (im AUR weiter {cur})")
            row = QWidget(); rl = QVBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
            rl.addWidget(make_label(f"{pkg} · {ver} schlug fehl (seit {date})\n{state}", "desc", True))
            btn = QPushButton("Wieder aufnehmen"); btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _=False, n=pkg: self.resume_pkgs([n]))
            rl.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
            self.susp_lay.addWidget(row)

    def check_suspended(self):
        """Fragt das AUR (im Hintergrund), ob für ausgesetzte Pakete eine andere Version erschienen ist."""
        items = read_suspended()
        if not items or self.suspproc: return
        url = "https://aur.archlinux.org/rpc/v5/info?" + "&".join("arg[]=" + p[0] for p in items)
        p = self.suspproc = QProcess(self)
        p.finished.connect(lambda code, _s: self.susp_checked(code, bytes(p.readAllStandardOutput()).decode()))
        p.start("curl", ["-g", "-fsS", "-m", "15", url])

    def susp_checked(self, code, out):
        self.suspproc = None
        try: res = json.loads(out)["results"] if code == 0 else []
        except (ValueError, KeyError): res = []
        old = dict(self.susp_cur)
        self.susp_cur = {r["Name"]: r["Version"] for r in res}
        failed = {p[0]: p[1] for p in read_suspended()}
        for n, cur in self.susp_cur.items():
            if n in failed and cur != failed[n] and old.get(n) != cur:
                self.notify("Folge-Update gefunden", f"{n}: {failed[n]} → {cur}. Es wird beim nächsten Lauf automatisch versucht.",
                            QSystemTrayIcon.MessageIcon.Information)
        self.refresh_suspended()

    def add_ignore(self, names):
        """Pakete in die Ausnahmeliste eintragen (gespeichert wird mit 'Anwenden')."""
        cur = [n for n in norm_ignore(self.ignore.text()).split(",") if n]
        self.ignore.setText(", ".join(cur + [n for n in names if n not in cur]))
        self.flash("Eingetragen – mit „Anwenden“ speichern", 8000)

    def load_last(self):
        _inv, res = last_run_state()
        r = self.fetch_run()
        self.last = (r, res)
        if not self.was_active:
            self.cur_run = r if r.phases else None
            self.render_steps(False, r, res); self.refresh_liveview()

    def poll(self, force=False):
        if self.mir_running and sh("systemctl", "is-active", self.mir[0]).stdout.strip() not in ("active", "activating"):
            self.mirrors_finished()
        active = sh("systemctl", "is-active", "auto-update.service").stdout.strip() in ("active", "activating")
        if active:
            r = self.fetch_run(); self.cur_run = r
            if not self.was_active: self.conf = load_conf(); self.refresh_header(True); self.dl_hist = []
            self.bar.set_mode("run"); self.live.show()
            cur = r.phases[-1] if r.phases else None
            c = r.c[cur] if cur else None
            progressing = False
            if cur == "pacman" and c.stage == "download" and c.size_bytes:
                # pacman schreibt beim Download nichts ins Journal -> Fortschritt aus dem Paket-Cache lesen
                got, active = download_progress(c.stage_at["download"].timestamp() - 3)
                nowt = time.monotonic(); self.dl_hist = [(t, b) for t, b in self.dl_hist if nowt - t < 12] + [(nowt, got)]
                (t0, b0) = self.dl_hist[0]; speed = (got - b0) / (nowt - t0) if nowt - t0 >= 2 else 0
                progressing = speed > 0 or got > b0
                pct = min(100, int(got * 100 / c.size_bytes))
                eta = f" · noch ca. {fmt_dur((c.size_bytes - got) / speed)}" if speed > 1024 and got < c.size_bytes else ""
                c.dl_live = (f"Lade herunter {fmt_size(got)} / {c.size} ({pct} %)"
                             + (f" · {fmt_size(speed)}/s" if speed > 1024 else "") + eta
                             + (f" · lädt: {', '.join(active[:3])}{' …' if len(active) > 3 else ''}" if active else "")
                             if got else f"Verbindung zum Server … ({c.total} Pakete, {c.size})")
                self.bar.setRange(0, 1000); self.bar.setValue(BASIS + (1000 - BASIS) * min(got, c.size_bytes) // c.size_bytes)
                self.bar.set_farbe(theme["warn"] if got else theme["ok"])
            elif cur == "pacman" and c.total and c.stage == "install":
                self.bar.setRange(0, 1000); self.bar.setValue(BASIS + (1000 - BASIS) * min(c.inst, c.total) // c.total)
                self.bar.set_farbe(theme["warn"])
            elif cur == "aur" and r.start.get("aur"):
                # AUR: fertig gebaute Pakete zählen (Pac-Man frisst pro Paket) und wachsende Quell-Downloads anzeigen
                built, parts = aur_activity(r.start["aur"].timestamp() - 3)
                total = len(c.rows) or aur_plan_anzahl(r) or self.counts.get("aur", 0)   # paru nennt den Plan mit --noconfirm nicht: dann zählen die Herunterladen-Zeilen, zuletzt die Vorabprüfung
                psize = sum(sz for _d, _f, sz in parts)
                nowt = time.monotonic(); self.dl_hist = [(t, b) for t, b in self.dl_hist if nowt - t < 15] + [(nowt, psize)]
                (t0, b0) = self.dl_hist[0]; speed = (psize - b0) / (nowt - t0) if nowt - t0 >= 3 else 0
                progressing = bool(parts) and (speed > 0 or psize > b0)
                part = parts[0] if parts else None
                baut = None if part else aur_baut()
                self._baut_jetzt = bool(baut)
                progressing = progressing or bool(baut)        # solange makepkg arbeitet, ist „letzte Ausgabe vor …“ kein Warnzeichen
                c.dl_live, frac = aur_live_text(built, total, part, speed, quell_groesse(part[1]) if part else None, baut)
                # Der Balken zeigt dieselbe Zahl wie der Text: beim Laden den Anteil der gerade geladenen Quelle. Wo es keinen
                # Wert gibt (Bauen, Quelle ohne Größe), läuft der gleichmäßige Streifen – gebaut wird je Paket unterschiedlich lang.
                if total:
                    self.bar.setRange(0, 1000); self.bar.setValue(int(1000 * min(len(built) + (frac or 0), total) / total))
                else:
                    self.bar.setRange(0, 0)
                self.bar.set_farbe(AUR_VIOLETT)
            elif cur == "snapshot":
                self.bar.setRange(0, 1000); self.bar.setValue(0); self.bar.set_farbe(theme["ok"])
            elif cur == "pacman" and c.stage in (None, "", "sync", "resolve", "download"):
                # Snapshot steht, pacman bereitet vor: 3 % in Grün, bis die ersten Bytes kommen
                self.bar.setRange(0, 1000); self.bar.setValue(BASIS); self.bar.set_farbe(theme["ok"])
            elif cur == "pacman" and c.stage in ("check", "pre", "post"):
                self.bar.setRange(0, 1000); self.bar.setValue(1000); self.bar.set_farbe(theme["warn"])
            else:
                self.bar.setRange(0, 0); self.bar.set_farbe(None)  # unbestimmt
            if not ((cur == "pacman" and c.stage == "download") or cur == "aur"): self.dl_hist = []
            self.bar_abschnitte(r, cur)
            self.render_steps(True, r)
            act = run_activity(r, cur) if cur else "Starte …"
            age = (DT.now() - r.last).total_seconds() if r.last else 0
            quiet = f"  ·  letzte Ausgabe vor {fmt_dur(age)}" if age >= 10 and not progressing else ""
            self._live_text = f"{PHASE_TAGS.get(cur, 'Start')}: {act}{quiet}"
            self.refresh_liveview()
            self.tray.setToolTip(f"Update läuft – {PHASE_TAGS.get(cur, 'Start')}: {act}"[:120]); self.spin_tick()
        elif self.was_active:
            self.live.hide()
            self.was_active = False          # vor load_last(), sonst wird die Schritt-Anzeige nicht aktualisiert
            self.load_last(); self.refresh_status()
            ok = self.last[1] == "success"
            self.refresh_header(False)
            self.notify("Automatische Updates", "Update abgeschlossen." if ok else f"Update fehlgeschlagen ({self.last[1]}).",
                                  QSystemTrayIcon.MessageIcon.Information if ok else QSystemTrayIcon.MessageIcon.Warning)
            QTimer.singleShot(5000, lambda: self.check_updates(True))
            self.cur_run = self.last[0] if self.last[0].phases else None; self.refresh_liveview()
        self.was_active = active
        self.ticks += 1
        if not active and self.ticks % 15 == 0: self.refresh_status()

    def flash(self, text, ms=4000):
        self.feedback.setProperty("keep", True); self.feedback.setText(text)
        def clear():
            self.feedback.setProperty("keep", False); self.changed()
        QTimer.singleShot(ms, clear)

    # ---- Aktionen
    def apply(self):
        aur = self.aur.isChecked() and self.enable.isChecked()
        args = ["pkexec", "/usr/local/bin/auto-update-apply", "1" if self.enable.isChecked() else "0",
                self.mode.currentData(), self.day.currentData(), self.time.time().toString("HH:mm"),
                "1" if self.snap.isChecked() else "0", "1" if aur else "0", norm_ignore(self.ignore.text())]
        if aur and QMessageBox.warning(
                self, "AUR automatisch", "Damit darf dein Benutzer ohne Passwort 'sudo pacman' ausführen, und AUR-Pakete "
                "werden ohne PKGBUILD-Prüfung gebaut.\n\nWirklich aktivieren?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        r = sh(*args)
        if r.returncode: QMessageBox.warning(self, "Fehler", r.stderr or "Abgebrochen")
        self.load()
        if not r.returncode: self.flash("✓ Einstellungen gespeichert")

    def refresh_reboot(self):
        """Knopf „System neu starten“ zeigen, sobald ein Neustart sinnvoll ist (Kernel ersetzt, systemd/glibc/Treiber aktualisiert)."""
        self.reboot_reasons = reboot.reboot_reasons()
        self.rebootbtn.setVisible(bool(self.reboot_reasons))
        self.fit_footer()
        self.rebootbtn.setToolTip("\n".join(self.reboot_reasons))
        key = "|".join(self.reboot_reasons)
        if self.reboot_reasons and key != getattr(self, "notified_reboot", "") and not self.was_active:
            self.notify("Neustart empfohlen", self.reboot_reasons[0] + ". Klick zum Öffnen.", QSystemTrayIcon.MessageIcon.Warning)
        self.notified_reboot = key

    def ask_reboot(self):
        box = QMessageBox(self); box.setIcon(QMessageBox.Icon.Question); box.setWindowTitle("System neu starten")
        box.setText("Ein Neustart ist sinnvoll:\n\n%s\n\nSpeichere vorher deine Arbeit. Alle Programme werden beendet."
                    % "\n".join("• " + x for x in self.reboot_reasons))
        go = box.addButton("Jetzt neu starten", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Später", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not go: return
        r = sh("systemctl", "reboot")           # eine lokale, aktive Sitzung darf das ohne Passwort
        if r.returncode:
            r = sh("pkexec", "/usr/bin/systemctl", "reboot")
        if r.returncode: QMessageBox.warning(self, "Fehler", r.stderr or "Neustart nicht möglich")

    def heavy_note(self):
        """Zeile unter der AUR-Liste: Welche Pakete bauen lange, und wie lange ungefähr?"""
        if not getattr(self, "heavy", None): return ""
        level = max(h[1] for h in self.heavy)
        return "\n⏱ Bauen lange: %s – %s (aus dem Quelltext)" % (", ".join(h[0] for h in self.heavy), buildinfo.duration_text(level))

    def ask_heavy(self):
        """Vor einem AUR-Update mit langen Bauvorgängen fragen. Rückgabe: 'go', 'skip' oder None (abbrechen)."""
        if not getattr(self, "heavy", None): return "go"
        level = max(h[1] for h in self.heavy)
        box = QMessageBox(self); box.setIcon(QMessageBox.Icon.Question); box.setWindowTitle("Das dauert")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)       # fragt pacman und das AUR nach fertigen Alternativen
        try: alts = {h[0]: buildinfo.alternatives(h[0]) for h in self.heavy}
        finally: QApplication.restoreOverrideCursor()
        lines = []
        for h in self.heavy:
            lines.append("• %s – %s" % (h[0], h[2]))
            lines += ["    ➜ " + a for a in alts[h[0]]]
        box.setText("Diese AUR-Pakete werden aus dem Quelltext gebaut:\n\n%s\n\nDas dauert %s und lastet alle Kerne aus."
                    % ("\n".join(lines), buildinfo.duration_text(level))
                    + ("" if any(alts.values()) else "\n\nEine fertig gebaute Version habe ich nicht gefunden."))
        go = box.addButton("Trotzdem aktualisieren", QMessageBox.ButtonRole.AcceptRole)
        skip = box.addButton("Ohne diese Pakete", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return "go" if box.clickedButton() is go else "skip" if box.clickedButton() is skip else None

    def run_now(self):
        choice = self.ask_heavy()
        if choice is None: return
        if choice == "skip":      # dauerhaft auf die Ausnahmeliste, bis du sie wieder entfernst
            names = [h[0] for h in self.heavy]
            self.ignore.setText(norm_ignore(",".join([self.ignore.text()] + names)))
            self.apply()
            if not all(n in self.conf.get("IGNORE", "") for n in names): return
        elif not getattr(self, "heavy", None) and QMessageBox.question(
                self, "Update", "Update jetzt im Hintergrund starten?") != QMessageBox.StandardButton.Yes:
            return
        r = sh("pkexec", "/usr/bin/systemctl", "start", "--no-block", "auto-update.service")
        if r.returncode: QMessageBox.warning(self, "Fehler", r.stderr or "Abgebrochen")
        self.poll()

    def check_updates(self, silent=False):
        if self.procs: return
        self.vd_pruefen()
        self.check_suspended()          # nebenbei: gibt es für ausgesetzte Pakete ein Folge-Update?
        self.checkbtn.setEnabled(False); self.checkbtn.setText("Prüfe …")
        self.repolabel.setText("System (pacman): prüfe …"); self.aurlabel.setText("AUR: prüfe …")
        checks = [("repo", "checkupdates", []), ("aur", "paru", ["-Qua"])]
        if flag("audit", True):
            self.auditlabel.setText("Sicherheit (arch-audit): prüfe …"); self.auditmore.setVisible(False)
            checks.append(("audit", "arch-audit", ["-f", "%n|%s|%v|%c|%t"]))
        for name, cmd, args in checks:
            if not shutil.which(cmd):
                self.done_check(name, None, None); continue
            p = QProcess(self); self.procs[name] = p
            p.finished.connect(lambda code, _s, n=name: self.done_check(n, code, bytes(self.procs[n].readAllStandardOutput()).decode(),
                                                                       bytes(self.procs[n].readAllStandardError()).decode()))
            p.start(cmd, args)

    VD_STATUS = {"neu": ("Update bereit", "warn"), "fertig": ("Aktualisiert", "ok"), "aktuell": ("Aktuell", "muted"),
                 "läuft – später": ("Läuft – kommt später", "warn"), "kein Release": ("Kein Release", "muted"),
                 "prüft nur beim Lauf": ("Wird beim Lauf geprüft", "muted")}

    def vd_pruefen(self):
        """Fragt itlab-programme-aktualisieren, welche Visual-Death-Programme hier installiert sind und ob es Neues gibt."""
        if not VD_OS or not os.path.exists(VD_TOOL) or self.vd_proc: return
        p = self.vd_proc = QProcess(self)
        p.finished.connect(lambda code, _s: self.vd_fertig(code, bytes(p.readAllStandardOutput()).decode()))
        p.start(VD_TOOL, ["--pruefen", "--json"])

    def vd_fertig(self, code, out):
        self.vd_proc = None
        try: daten = json.loads(out.strip().splitlines()[-1]) if code == 0 and out.strip() else None
        except ValueError: daten = None
        while self.vd_liste.count():
            w = self.vd_liste.takeAt(0).widget()
            if w: w.deleteLater()
        if daten is None:
            self.vd_hinweis.setText("Die Programme konnten gerade nicht geprüft werden."); self.vd_hinweis.show(); return
        sichtbar = [e for e in daten if e["status"] != "nicht installiert"]
        neu = sum(1 for e in sichtbar if e["status"] == "neu")
        self.vd_hinweis.setText(("Keine Visual-Death-Programme gefunden." if not sichtbar else
                                 f"{neu} Programm(e) mit Update – SysUpdate holt sie beim nächsten Lauf." if neu else
                                 "Alles aktuell. Neue Versionen holt SysUpdate beim nächsten Lauf von selbst."))
        raster = QGridLayout(); raster.setHorizontalSpacing(36); raster.setVerticalSpacing(6)
        for i, e in enumerate(sichtbar):
            zeile = QWidget(); zeile.setMinimumHeight(22); z = QHBoxLayout(zeile); z.setContentsMargins(0, 0, 0, 0); z.setSpacing(12)
            z.addWidget(make_label(e["name"]), 1)
            ver = f"{e['alt']} → {e['neu']}" if e["status"] in ("neu", "fertig") and e["alt"] != e["neu"] else (e["alt"] or "–")
            z.addWidget(make_label(ver, "muted"))
            text, farbe = self.VD_STATUS.get(e["status"], (vd_fehlertext(e["status"]), "warn" if e["status"].startswith("Fehler") else "err"))
            chip = make_label(text); chip.setToolTip(e["status"] if e["status"].startswith("Fehler") else ""); chip.setStyleSheet(f"color: {theme.get(farbe, theme['muted'])}; font-weight: 600;"); chip.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            chip.setMinimumWidth(150)
            z.addWidget(chip)
            raster.addWidget(zeile, i // 2, i % 2)
        raster.setColumnStretch(0, 1); raster.setColumnStretch(1, 1)
        holder = QWidget(); holder.setLayout(raster); self.vd_liste.addWidget(holder)

    def open_security(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)       # die Bewertung fragt pacman und systemd ab
        try: dlg = SecurityDialog(self, self.audit, self.audit_closed, self.audit_ready)
        finally: QApplication.restoreOverrideCursor()
        dlg.exec()

    def show_audit(self):
        """Setzt Text und „Alle anzeigen“-Knopf der Sicherheitszeile je nach Zustand."""
        text = audit_text(self.audit, self.audit_roles, self.audit_expanded)
        if self.audit_closed and not self.audit: text = text.replace("✓ keine bekannten Lücken", "✓ keine offenen Lücken")
        if self.audit_ready: text += "\n" + ready_text(self.audit_ready)
        self.auditlabel.setText(text)
        self.auditok.setText(closed_text(self.audit_closed)); self.auditok.setVisible(bool(self.audit_closed))
        more = audit_collapsible(self.audit)
        self.auditmore.setVisible(more)
        self.auditmore.setText("Weniger anzeigen ▴" if self.audit_expanded else f"Alle {len(self.audit)} anzeigen ▾")
        self.audit_ok_seen = True; self.refresh_kacheln()

    def maybe_autopilot(self):
        """Startet höchstens alle 12 Stunden einen Lauf des Sicherheits-Autopiloten, wenn er eingeschaltet ist und der Rechner ruhig ist."""
        if not flag("autopilot", False) or self.ap_thread or getattr(self, "was_active", False) or not self.audit: return
        if time.time() - float(cfg.value("autopilot_last", 0) or 0) < 12 * 3600: return
        if not autopilot.candidates(self.audit): return
        cfg.setValue("autopilot_last", time.time())
        self.ap_thread = QThread(self)
        self.ap_worker = AutopilotWorker(list(self.audit))
        self.ap_worker.moveToThread(self.ap_thread)
        self.ap_thread.started.connect(self.ap_worker.run)
        self.ap_worker.done.connect(self.done_autopilot)
        self.ap_thread.start()

    def done_autopilot(self, sm):
        if self.ap_thread: self.ap_thread.quit(); self.ap_thread.wait(3000); self.ap_thread = None
        text = autopilot.summary_text(sm)
        if text and flag("notify", True):
            self.notify("Sicherheits-Autopilot", text + ". Klick zum Öffnen.", QSystemTrayIcon.MessageIcon.Information)
        if sm["geschlossen"] or sm["bereit"]: self.check_updates(True)     # Liste neu aufbauen: Geschlossenes verschwindet, Bereites erscheint

    def toggle_audit(self):
        self.audit_expanded = not self.audit_expanded
        self.show_audit()

    def done_audit(self, code, out, err):
        self.auditmore.setVisible(False)
        if code is None:
            self.audit = []; self.secbtn.setEnabled(False); self.auditlabel.setText("Sicherheit: arch-audit fehlt  →  sudo pacman -S arch-audit"); return
        items = parse_audit(out)
        if code not in (0, 1) or (not items and err.strip()):
            self.audit = []; self.secbtn.setEnabled(False); self.auditlabel.setText("Sicherheit (arch-audit): Prüfung fehlgeschlagen – keine Verbindung zu security.archlinux.org?"); return
        self.audit, self.audit_closed = repair.split_closed(items)
        self.audit_ready = autopilot.ready()      # was die KI belegt als geschlossen kennt, ist keine offene Lücke mehr
        items = self.audit
        self.audit_roles = {}
        for a in items[:30]:      # kurze Erklärung ("wozu") für die Zeilen der Karte, auch für die aufgeklappten
            info = sec_info(a["name"]); n = len(info["required"])
            self.audit_roles[a["name"]] = sec_role(a["name"], info) + (f" ({n} brauchen es)" if n else "")
        self.show_audit(); self.secbtn.setEnabled(bool(items or self.audit_closed))
        self.maybe_autopilot()

    def done_check(self, name, code, out, err=""):
        self.procs.pop(name, None)
        if name == "audit": self.done_audit(code, out, err)
        else:
            lines = [l for l in (out or "").splitlines() if l.strip()]
            ign = {n for n in self.conf.get("IGNORE", "").split(",") if n} | set(system_ignored()) | {p[0] for p in read_suspended()}
            skipped = lambda l: "[ignoriert]" in l or "[ignored]" in l or l.split()[0] in ign
            active = [l for l in lines if not skipped(l)]
            n_skip = len(lines) - len(active)
            lines = [l if not skipped(l) or "[ignor" in l else l + "  [übersprungen]" for l in lines]
            self.heavy = buildinfo.heavy_in(active) if name == "aur" else getattr(self, "heavy", [])
            if name == "aur":
                hv = {h[0] for h in self.heavy}
                lines = [l + "  ⏱ baut lange" if l in active and l.split()[0] in hv else l for l in lines]
            label = self.repolabel if name == "repo" else self.aurlabel
            title = "System (pacman)" if name == "repo" else "AUR"
            if code is None:
                label.setText(f"{title}: Werkzeug fehlt ({'pacman-contrib' if name == 'repo' else 'paru'})")
            elif code not in (0, 1, 2) or (name == "repo" and code == 1):
                label.setText(f"{title}: Prüfung fehlgeschlagen")
            elif active:
                label.setText(f"{title}: {len(active)} verfügbar" + (f" ({n_skip} übersprungen)" if n_skip else "") + "\n"
                              + "\n".join(f"   {l}" for l in lines[:8]) + ("\n   …" if len(lines) > 8 else "")
                              + (self.heavy_note() if name == "aur" else ""))
            elif lines:
                label.setText(f"{title}: ✓ alles aktuell ({n_skip} übersprungen)\n" + "\n".join(f"   {l}" for l in lines[:4]))
            else:
                label.setText(f"{title}: ✓ alles aktuell")
            if code in (0, 2): self.counts[name] = len(active)
            else: self.counts.pop(name, None)
            if name == "aur": self.aurbtn.setEnabled(bool(active))
        if not self.procs:
            self.checkbtn.setEnabled(True); self.checkbtn.setText("Jetzt prüfen")
            self.update_tray_badge()

    def refresh_kacheln(self):
        """Füllt die vier Kacheln aus dem, was die Seite schon weiß."""
        k = self.kacheln
        if self.counts:
            n = sum(self.counts.values())
            k[0].set(n, f"Updates · {self.counts.get('repo', 0)} System · {self.counts.get('aur', 0)} AUR", "accent" if n else "ok")
        else:
            k[0].set("–", "Updates · noch nicht geprüft", None)
        sev = Counter(a.get("sev", "") for a in self.audit)
        hoch = sev.get("critical", 0) + sev.get("high", 0)
        if self.audit:
            k[1].set(len(self.audit), f"Sicherheitslücken · {hoch} hoch · {sev.get('medium', 0)} mittel", "err" if hoch else "warn")
        else:
            k[1].set(0 if hasattr(self, "audit_ok_seen") else "–", "Sicherheitslücken", "ok" if hasattr(self, "audit_ok_seen") else None)
        namen = sorted(c["item"]["name"] for c in self.audit_closed)
        k[2].set(len(self.audit_closed), "geprüft und sicher" + (": " + ", ".join(namen[:3]) if namen else ""), "ok")
        txt = self.st_next.text()
        if self.saved and not self.saved[0]: k[3].set("aus", "nächster Lauf · Automatik ist aus", None)
        elif getattr(self, "next_run", None): k[3].set(self.next_run.toString("dd.MM. HH:mm"), "nächster Lauf · " + self.schedule_text(self.saved).lower() if self.saved else "nächster Lauf", "info")
        else: k[3].set("–", "nächster Lauf · " + (txt.split("\n")[0] if txt and txt != "–" else "unbekannt"), None)

    def watch_activity(self):
        self.dreher.setzen(self.was_active or activity.laeuft())

    def update_tray_badge(self):
        n = sum(self.counts.values())
        self.badge_changed.emit(n)
        base = app_icon()
        if n:
            pm = base.pixmap(64, 64)
            p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(theme["err"])); p.drawEllipse(QRectF(28, 0, 36, 36))
            p.setPen(QColor("white")); f = QFont(); f.setBold(True); f.setPixelSize(22 if n < 100 else 17); p.setFont(f)
            p.drawText(QRectF(28, 0, 36, 36), Qt.AlignmentFlag.AlignCenter, str(n)); p.end()
            self.tray.setIcon(QIcon(pm))
            parts = [f"{self.counts.get('repo', 0)} System", f"{self.counts.get('aur', 0)} AUR"]
            self.tray.setToolTip(f"{n} Updates verfügbar ({', '.join(parts)})")
            if n != self.notified and not self.was_active:
                self.notify("Updates verfügbar", f"{n} Updates warten ({', '.join(parts)}). Klick zum Öffnen.",
                                      QSystemTrayIcon.MessageIcon.Information)
        else:
            self.tray.setIcon(base); self.tray.setToolTip("Visual Death SysUpdate – alles aktuell")
        self.notified = n
        self.refresh_kacheln(); self.refresh_header()
        fixable = [a for a in self.audit if a["fix"]]
        if fixable:
            self.tray.setToolTip(self.tray.toolTip() + f"\n⚠ {len(fixable)} Paket(e) mit Sicherheitslücke und verfügbarem Fix")
            key = ",".join(a["name"] for a in fixable)
            if key != getattr(self, "notified_sec", "") and not self.was_active:
                top = fixable[0]
                self.notify("Sicherheitslücken", f"{len(fixable)} Paket(e) mit bekannter Lücke haben ein Update, z. B. {top['name']} "
                            f"({SEV_DE.get(top['sev'], 'unbekannt')}). Klick zum Öffnen.", QSystemTrayIcon.MessageIcon.Warning)
            self.notified_sec = key
        else:
            self.notified_sec = ""

    # ---- Selbst-Update des Tools (GitHub-Releases)
    def check_self_update(self, force=False):
        if self.selfproc:
            if force is True and self.ver_cb: self.ver_cb("Eine Prüfung läuft bereits …", False)
            return
        if not (force is True or flag("selfcheck")): return
        self.manual = force is True
        p = self.selfproc = QProcess(self)
        p.finished.connect(lambda code, _s: self.self_check_done(code, bytes(p.readAllStandardOutput()).decode()))
        # Ohne GitHub-API (60 Anfragen/Stunde): Weiterleitung + Versionsliste, 20 Minuten Zwischenspeicher (siehe release_abfrage.py)
        p.start(sys.executable or "python3", [os.path.join(os.path.dirname(os.path.abspath(__file__)), "release_abfrage.py"), REPO] + (["--frisch"] if force is True else []))

    def self_check_done(self, code, out):
        self.selfproc = None
        try:
            d = json.loads(out) if code == 0 else {}
        except ValueError:
            d = {}
        tag = d.get("tag_name", "")
        manual, self.manual = self.manual, False
        if not tag:
            self.st_ver.setText(f"{VERSION} (Update-Prüfung nicht möglich)")
            if self.ver_cb: self.ver_cb("✕ Prüfung nicht möglich – keine Verbindung zu GitHub oder noch kein Release.", False)
            if manual: self.tray.showMessage("Tool-Update", "Prüfung nicht möglich (keine Verbindung zu GitHub?).", QSystemTrayIcon.MessageIcon.Warning)
            return
        if vtuple(tag) > vtuple(VERSION):
            self.upd_tag, self.upd_url = tag, d.get("html_url", f"https://github.com/{REPO}/releases")
            self.upd_title.setText(f"🎉 Neue Version {tag} verfügbar (installiert: {VERSION})")
            notes = (d.get("body") or "").strip()
            self.upd_notes.setText(notes[:400] + ("…" if len(notes) > 400 else "") or "Keine Versionshinweise.")
            self.upd_card.show()
            self.act_upd.setText(f"⬆ Tool auf {tag} aktualisieren"); self.act_upd.setVisible(True)
            if self.ver_cb: self.ver_cb(f"🎉 Neue Version {tag} verfügbar (installiert: {VERSION}).", True)
            self.st_ver.setText(f"{VERSION} → {tag} verfügbar")
            if self.notified_ver != tag:
                self.notified_ver = tag
                self.notify("Neue Version von Visual Death SysUpdate", f"{tag} ist verfügbar. Klick zum Öffnen.",
                                      QSystemTrayIcon.MessageIcon.Information)
        else:
            self.upd_card.hide(); self.act_upd.setVisible(False); self.st_ver.setText(f"{VERSION} (aktuell)")
            if self.ver_cb: self.ver_cb(f"✓ Du hast die aktuelle Version ({VERSION}).", False)
            if manual: self.tray.showMessage("Tool-Update", f"Du nutzt die aktuelle Version {VERSION}.", QSystemTrayIcon.MessageIcon.Information)

    def self_update(self):
        if self.selfproc or not self.upd_tag: return
        if QMessageBox.question(self, "Tool aktualisieren", f"Version {self.upd_tag} von GitHub holen und installieren?\n"
                                "Das Fenster startet danach neu.") != QMessageBox.StandardButton.Yes:
            return
        self.upd_btn.setEnabled(False); self.upd_btn.setText("Installiere …")
        p = self.selfproc = QProcess(self)
        p.finished.connect(lambda code, _s: self.self_update_done(code, bytes(p.readAllStandardError()).decode()))
        p.start("pkexec", ["/usr/local/bin/auto-update-self", self.upd_tag])

    def restart_app(self):
        """Startet die App neu, mit Fenster oder nur im Systray, wie sie gerade läuft."""
        self.tray.hide()
        os.execv(sys.executable, [sys.executable, "/usr/local/bin/auto-update-gui"] + ([] if self.isVisible() else ["--tray"]))

    def restart_if_updated(self):
        """Wurde das Tool auf der Platte aktualisiert (egal wie), startet es sich im Hintergrund neu, damit ein Systray nicht mit altem Code
        weiterläuft. Nur wenn nichts läuft und das Fenster zu ist; ein offenes Fenster wird nie unter den Händen weggezogen."""
        disk = disk_version()
        if not disk or vtuple(disk) <= vtuple(VERSION): return
        busy = (self.procs or self.selfproc or self.ap_thread or getattr(self, "was_active", False) or self.isVisible()
                or any(w.isVisible() for w in QApplication.topLevelWidgets() if isinstance(w, QDialog)))
        if not busy: self.restart_app()

    def self_update_done(self, code, err):
        self.selfproc = None
        if code:
            self.upd_btn.setEnabled(True); self.upd_btn.setText("Jetzt aktualisieren")
            QMessageBox.warning(self, "Update fehlgeschlagen", err.strip() or "Abgebrochen"); return
        self.restart_app()

    def install_aur(self):
        choice = self.ask_heavy()
        if choice is None: return
        extra = " --ignore " + ",".join(h[0] for h in self.heavy) if choice == "skip" else ""
        for term, flag in (("konsole", "-e"), ("kitty", ""), ("alacritty", "-e")):
            if shutil.which(term):
                cmd = [term] + ([flag] if flag else []) + ["bash", "-c", "paru -Sua%s; echo; read -p 'Fertig, Enter zum Schließen'" % extra]
                subprocess.Popen(cmd)
                return
        QMessageBox.warning(self, "Fehler", "Kein Terminal gefunden.")

    def show_log(self):
        d = QDialog(self); d.setWindowTitle("Update-Log"); d.resize(860, 520)
        v = QVBoxLayout(d); t = QPlainTextEdit(); t.setReadOnly(True); v.addWidget(t)
        r = self.fetch_run()      # derselbe Weg wie das Ablaufprotokoll: Dienst-Journal plus paru-Zeilen aus der Benutzer-Session
        text = "\n".join(f"{dt:%d.%m. %H:%M:%S}  {PHASE_TAGS.get(ph, ph):6} {msg}" for dt, ph, msg in r.raw)
        t.setPlainText(text or sh("journalctl", "-u", "auto-update.service", "-n", "400", "--no-pager").stdout or "Keine Einträge.")
        t.verticalScrollBar().setValue(t.verticalScrollBar().maximum())
        d.exec()
