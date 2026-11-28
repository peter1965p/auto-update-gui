"""Docker über das Kommandozeilenprogramm – keine zusätzlichen Python-Pakete."""
import json
import re
import shutil
import subprocess

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]*")


def lauf(*args, zeit=25):
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=zeit)
        return r.returncode, r.stdout, r.stderr.strip()
    except FileNotFoundError:
        return 127, "", "docker ist nicht installiert"
    except subprocess.TimeoutExpired:
        return 124, "", "Docker antwortet nicht (Zeitüberschreitung)"


def zustand(vorhanden=None, run=lauf):
    """'fehlt', 'aus', 'rechte', 'ok' oder 'fehler' plus Meldung."""
    if not (shutil.which("docker") if vorhanden is None else vorhanden):
        return "fehlt", "Docker ist nicht installiert."
    code, _, fehler = run("info", "--format", "{{.ServerVersion}}")
    if code == 0:
        return "ok", "Docker läuft."
    klein = fehler.lower()
    if "permission denied" in klein:
        return "rechte", "Docker läuft, aber dein Benutzer darf nicht darauf zugreifen."
    if "cannot connect" in klein or "failed to connect" in klein or "no such file" in klein:
        return "aus", "Der Docker-Dienst läuft nicht."
    return "fehler", fehler or "Unbekannter Fehler"


def zeilen(text):
    ergebnis = []
    for z in text.splitlines():
        try:
            ergebnis.append(json.loads(z))
        except ValueError:
            pass
    return ergebnis


ANSICHTEN = {
    "Container": (("ps", "-a", "--format", "{{json .}}"), ("Names", "Image", "State", "Status", "Ports"), "Names"),
    "Images": (("images", "--format", "{{json .}}"), ("Repository", "Tag", "Size", "CreatedSince", "ID"), "ID"),
    "Volumes": (("volume", "ls", "--format", "{{json .}}"), ("Name", "Driver"), "Name"),
    "Netzwerke": (("network", "ls", "--format", "{{json .}}"), ("Name", "Driver", "Scope"), "Name"),
}


def liste(ansicht, run=lauf):
    args, spalten, kennung = ANSICHTEN[ansicht]
    code, aus, fehler = run(*args)
    if code:
        raise RuntimeError(fehler or "Docker-Abfrage fehlgeschlagen")
    return spalten, [([str(d.get(s, "")) for s in spalten], d.get(kennung, "")) for d in zeilen(aus)]


def werte():
    """Aktuelle Last je Container: {Name: "CPU · RAM"}."""
    code, aus, _ = lauf("stats", "--no-stream", "--format", "{{json .}}", zeit=40)
    return {} if code else {d.get("Name", ""): f"{d.get('CPUPerc', '')} · {d.get('MemUsage', '').split(' / ')[0]}"
                            for d in zeilen(aus)}
