#!/usr/bin/env python3
"""Neuestes Release eines GitHub-Repos – ohne die GitHub-API (60 Anfragen pro Stunde und Netzadresse ohne Anmeldung).

Aufruf:  release_abfrage.py <owner/repo> [--frisch]      Ausgabe: JSON {"tag_name", "html_url", "body"}
Reihenfolge: Weiterleitung von github.com/<repo>/releases/latest (Version), Versionsliste auf R2 (Notizen), API nur im Notfall.
Das Ergebnis bleibt 20 Minuten im Zwischenspeicher (--frisch umgeht ihn); Fehler werden nie gespeichert."""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MANIFEST = "https://vd-downloads.paeffgen.workers.dev/versionen.json"
CACHE_SEKUNDEN = 20 * 60
KENNUNG = {"User-Agent": "VisualDeathSysUpdate"}


class _KeineWeiterleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def tag_per_weiterleitung(repo: str, frist: int = 15) -> str:
    anfrage = urllib.request.Request(f"https://github.com/{repo}/releases/latest", method="HEAD", headers=KENNUNG)
    try:
        urllib.request.build_opener(_KeineWeiterleitung).open(anfrage, timeout=frist)
    except urllib.error.HTTPError as e:
        ziel = e.headers.get("Location", "") if e.code in (301, 302, 303, 307, 308) else ""
        return ziel.rsplit("/tag/", 1)[1] if "/tag/" in ziel else ""
    except OSError:
        return ""
    return ""


def _json(url: str, frist: int = 15):
    with urllib.request.urlopen(urllib.request.Request(url, headers=KENNUNG), timeout=frist) as r:
        return json.loads(r.read().decode("utf-8"))


def abfragen(repo: str, holen=_json, tag_holen=tag_per_weiterleitung) -> dict:
    """{"tag_name", "html_url", "body"} oder {} (nicht herauszufinden)."""
    tag = tag_holen(repo)
    eintrag = {}
    try:
        e = holen(MANIFEST).get(repo)
        eintrag = e if isinstance(e, dict) else {}
    except (OSError, ValueError, AttributeError):
        pass
    if tag:
        passt = eintrag.get("tag_name", "").lstrip("v") == tag.lstrip("v")
        return {"tag_name": tag, "html_url": f"https://github.com/{repo}/releases/tag/{tag}", "body": eintrag.get("body", "") if passt else ""}
    if eintrag.get("tag_name"):       # GitHub nicht erreichbar, aber die Versionsliste kennt das Release
        return {"tag_name": eintrag["tag_name"], "html_url": f"https://github.com/{repo}/releases/tag/{eintrag['tag_name']}", "body": eintrag.get("body", "")}
    try:                              # letzter Ausweg
        d = holen(f"https://api.github.com/repos/{repo}/releases/latest")
        return {"tag_name": d.get("tag_name", ""), "html_url": d.get("html_url", ""), "body": d.get("body") or ""}
    except (OSError, ValueError, AttributeError):
        return {}


def cache_datei(repo: str) -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "auto-update-gui" / f"release-{repo.replace('/', '_')}.json"


def mit_zwischenspeicher(repo: str, frisch: bool = False, jetzt=time.time, **kw) -> dict:
    datei = cache_datei(repo)
    if not frisch:
        try:
            d = json.loads(datei.read_text())
            if jetzt() - d["zeit"] <= CACHE_SEKUNDEN and d["ergebnis"].get("tag_name"):
                return d["ergebnis"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    ergebnis = abfragen(repo, **kw)
    if ergebnis.get("tag_name"):                 # Fehler nie festhalten
        try:
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_text(json.dumps({"zeit": jetzt(), "ergebnis": ergebnis}))
        except OSError:
            pass
    return ergebnis


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Aufruf: release_abfrage.py <owner/repo> [--frisch]")
    print(json.dumps(mit_zwischenspeicher(sys.argv[1], "--frisch" in sys.argv)))
