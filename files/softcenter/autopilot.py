"""Sicherheits-Autopilot: prüft im Hintergrund Pakete mit offenen Lücken und bereitet Reparaturen vor, installiert aber nie selbst.

Pro Lauf (höchstens alle 12 Stunden, höchstens zwei Pakete, mit niedriger Priorität):
  - belegt die KI, dass die Lücken im Code schon geschlossen sind, und die App findet den Beleg im Quelltext → das Paket gilt als
    „geschlossen“ (repair.mark_closed) und verschwindet aus der Liste der Lücken
  - ist eine Lücke echt offen → die KI schreibt den Fix, die App baut und testet das Paket → „bereit“, wartet auf deine Freigabe
  - unklar oder gescheitert → wird vermerkt und erst nach einigen Tagen wieder versucht (spart das KI-Kontingent)
Installiert wird erst, wenn du den Diff gesehen und bestätigt hast (RepairDialog)."""
import json
import time
from datetime import datetime
from pathlib import Path

from . import ai, repair

STATE = Path.home() / ".local" / "share" / "visual-death-sysupdate" / "autopilot.json"
MAX_PER_RUN = 2
WAIT_DAYS = {"unklar": 7, "fehler": 3}


def _save(data, state=None):
    path = Path(state or STATE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))


def _set(pkg, entry, state=None):
    data = repair._load(state or STATE)
    data[pkg] = dict(entry, ts=time.time(), date=datetime.now().strftime("%Y-%m-%d"))
    _save(data, state)


def forget(pkg, state=None):
    data = repair._load(state or STATE)
    if data.pop(pkg, None) is not None:
        _save(data, state)


def ready(state=None, installed=None):
    """Gebaute Fixes, die auf die Freigabe warten: {Paket: Eintrag}. Nur gültig, solange das Paket und die Version noch passen."""
    installed = installed or repair.installed_version
    return {p: e for p, e in repair._load(state or STATE).items()
            if e.get("status") == "bereit" and Path(e.get("pkgfile", "")).is_file() and e.get("version") == installed(p)}


def candidates(items, state=None, installed=None, now=None):
    """Namen der Pakete, die der Autopilot jetzt prüfen soll: offen, ohne Fix, reparierbar, nicht schon bereit und nicht in der Wartezeit."""
    data, installed, now = repair._load(state or STATE), installed or repair.installed_version, now or time.time()
    res = []
    for it in items:
        if it["fix"] or not repair.eligible(dict(item=it))[0]:
            continue
        e = data.get(it["name"])
        if e and e.get("version") == installed(it["name"]):
            if e.get("status") == "bereit" and Path(e.get("pkgfile", "")).is_file():
                continue
            if e.get("status") in WAIT_DAYS and now - e.get("ts", 0) < WAIT_DAYS[e["status"]] * 86400:
                continue
        res.append(it["name"])
    return res


def run(items, tracker, log=lambda m: None, abbruch=None, anbieter=None, max_n=MAX_PER_RUN, state=None, closed=None, run_repair=None):
    """Ein Lauf. Rückgabe: {geschlossen, bereit, unklar, fehler: [Pakete], keine_ki: bool}."""
    run_repair = run_repair or repair.repair
    anbieter = anbieter or ai.waehle()
    sm = dict(geschlossen=[], bereit=[], unklar=[], fehler=[], keine_ki=False)
    if not anbieter:
        sm["keine_ki"] = True
        return sm
    for pkg in candidates(items, state)[:max_n]:
        if abbruch and abbruch():
            break
        version = repair.installed_version(pkg)
        log(f"Autopilot: prüfe {pkg}")
        try:
            res = run_repair(pkg, tracker, log, lambda s: log("» " + s), anbieter=anbieter, skip_pgp="auto", abbruch=abbruch, nice=True)
            _set(pkg, dict(status="bereit", version=res["version"], pkgfile=str(res["pkgfile"]), diff=res["diff"], source=res["source"],
                           ki=res["ki"]), state)
            sm["bereit"].append(pkg)
        except repair.Abbruch:
            break
        except repair.KeinFix as kf:
            if kf.geschlossen:
                repair.mark_closed(pkg, kf.version or version, kf.geschlossen, str(kf), kf.ki, kf.evidence, closed=closed)
            if kf.behoben:
                forget(pkg, state)
                sm["geschlossen"].append(pkg)
            else:
                _set(pkg, dict(status="unklar", version=version, msg=str(kf)[:400]), state)
                sm["unklar"].append(pkg)
        except ai.KiFehler as e:           # Anbieter nicht erreichbar oder Kontingent leer: nicht weiter Pakete verbrennen
            _set(pkg, dict(status="fehler", version=version, msg=str(e)[:400]), state)
            sm["fehler"].append(pkg)
            break
        except repair.Fehler as e:
            _set(pkg, dict(status="fehler", version=version, msg=str(e)[:400]), state)
            sm["fehler"].append(pkg)
        except Exception as e:             # nichts darf den Hintergrundlauf zum Absturz bringen
            _set(pkg, dict(status="fehler", version=version, msg=f"Unerwartet: {e}"[:400]), state)
            sm["fehler"].append(pkg)
    return sm


def summary_text(sm):
    """Kurzer Text für die Benachrichtigung, leer wenn nichts zu melden ist."""
    parts = []
    if sm["bereit"]:
        parts.append("Fix gebaut, wartet auf deine Freigabe: " + ", ".join(sm["bereit"]))
    if sm["geschlossen"]:
        parts.append("als sicher bestätigt: " + ", ".join(sm["geschlossen"]))
    return "; ".join(parts)
