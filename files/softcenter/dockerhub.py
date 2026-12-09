"""Docker Hub durchsuchen und aus einem Treffer eine Compose-Datei bauen (ohne Fenster, dadurch prüfbar).

Zum Hub geht nur der Suchbegriff. Aus dem Treffer wird eine Compose-Datei, die der Benutzer vor dem Start im Klartext sieht."""
import json
import os
import re
import secrets
import urllib.parse
import urllib.request

SUCHE = "https://hub.docker.com/v2/search/repositories/"
NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}")
IMAGE = re.compile(r"[a-z0-9][a-z0-9_.\-/]*(:[A-Za-z0-9_.-]+)?(@sha256:[0-9a-f]{64})?")
PORT = re.compile(r"(\d{1,5}):(\d{1,5})(/(tcp|udp))?")
VOLUME = re.compile(r"[^\s:\"'\\]+:/[^\s:\"'\\]+(:ro)?")
ENV = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=[^\r\n]*")
NEUSTART = ("unless-stopped", "always", "on-failure", "no")

# Bekannte Images: Port(s), Ordner, Umgebung ("{passwort}" wird durch ein zufälliges Passwort ersetzt)
BEKANNT = {
    "nginx": dict(ports=["8081:80"], volumes=["./html:/usr/share/nginx/html:ro"]),
    "postgres": dict(ports=["5432:5432"], volumes=["./daten:/var/lib/postgresql/data"], env=["POSTGRES_PASSWORD={passwort}"]),
    "mariadb": dict(ports=["3306:3306"], volumes=["./daten:/var/lib/mysql"], env=["MARIADB_ROOT_PASSWORD={passwort}"]),
    "mysql": dict(ports=["3306:3306"], volumes=["./daten:/var/lib/mysql"], env=["MYSQL_ROOT_PASSWORD={passwort}"]),
    "redis": dict(ports=["6379:6379"], volumes=["./daten:/data"]),
    "mongo": dict(ports=["27017:27017"], volumes=["./daten:/data/db"]),
    "minio/minio": dict(ports=["9000:9000", "9001:9001"], volumes=["./daten:/data"],
                        env=["MINIO_ROOT_USER=admin", "MINIO_ROOT_PASSWORD={passwort}"], befehl='server /data --console-address ":9001"'),
    "grafana/grafana": dict(ports=["3000:3000"], volumes=["./daten:/var/lib/grafana"]),
    "adguard/adguardhome": dict(ports=["3000:3000", "8053:53/udp"], volumes=["./arbeit:/opt/adguardhome/work", "./konfig:/opt/adguardhome/conf"]),
    "vaultwarden/server": dict(ports=["8082:80"], volumes=["./daten:/data"]),
    "louislam/uptime-kuma": dict(ports=["3001:3001"], volumes=["./daten:/app/data"]),
    "jellyfin/jellyfin": dict(ports=["8096:8096"], volumes=["./konfig:/config", "./medien:/media:ro"]),
    "portainer/portainer-ce": dict(ports=["9443:9443"], volumes=["./daten:/data"]),
}


def suchen(begriff, nur_offiziell=False, anzahl=15, oeffnen=urllib.request.urlopen):
    """Treffer vom Docker Hub: Liste von {name, beschreibung, sterne, downloads, offiziell}. Wirft OSError bei Netzproblemen."""
    begriff = begriff.strip()
    if len(begriff) < 2:
        return []
    abfrage = {"query": begriff, "page_size": str(anzahl)}
    if nur_offiziell:
        abfrage["is_official"] = "true"
    url = SUCHE + "?" + urllib.parse.urlencode(abfrage)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "visual-death-sysupdate"})
    with oeffnen(req, timeout=12) as r:
        daten = json.load(r)
    return auswerten(daten)


def auswerten(daten):
    treffer = []
    for d in daten.get("results", []):
        name = d.get("repo_name") or ""
        if not name or not IMAGE.fullmatch(name):
            continue
        treffer.append(dict(name=name, beschreibung=(d.get("short_description") or "").strip(), sterne=int(d.get("star_count") or 0),
                            downloads=int(d.get("pull_count") or 0), offiziell=bool(d.get("is_official"))))
    return treffer


def kurz(zahl):
    """12345 -> 12,3k · 1500000 -> 1,5M · 2400000000 -> 2,4B"""
    for grenze, zeichen in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if zahl >= grenze:
            return f"{zahl / grenze:.1f}".replace(".", ",") + zeichen
    return str(zahl)


def vorgaben(image):
    """Port, Ordner und Umgebung für ein bekanntes Image (sonst leer: das Formular fragt). Passwörter sind zufällig."""
    kern = image.split(":")[0]
    if kern.startswith("library/"):
        kern = kern[len("library/"):]
    v = BEKANNT.get(kern, {})
    env = [e.replace("{passwort}", secrets.token_urlsafe(16)) for e in v.get("env", [])]
    return dict(ports=list(v.get("ports", [])), volumes=list(v.get("volumes", [])), env=env, befehl=v.get("befehl", ""),
                bekannt=kern in BEKANNT)


def standardname(image):
    kern = image.split("/")[-1].split(":")[0].lower()
    kern = re.sub(r"[^a-z0-9_.-]", "-", kern).strip("-.")
    return kern or "container"


def pruefen(name, image, ports, volumes, env, neustart):
    """Gibt eine Liste von Fehlermeldungen zurück (leer = in Ordnung)."""
    fehler = []
    if not NAME.fullmatch(name or ""):
        fehler.append("Der Name darf nur Kleinbuchstaben, Ziffern, Punkt, Strich und Unterstrich enthalten.")
    if not IMAGE.fullmatch(image or ""):
        fehler.append("Das ist kein gültiger Image-Name.")
    for p in ports:
        m = PORT.fullmatch(p)
        if not m or not all(0 < int(x) < 65536 for x in m.groups()[:2]):
            fehler.append(f"Port „{p}“ ist ungültig (Beispiel: 8081:80).")
    for v in volumes:
        if not VOLUME.fullmatch(v):
            fehler.append(f"Ordner „{v}“ ist ungültig (Beispiel: ./html:/usr/share/nginx/html).")
    for e in env:
        if not ENV.fullmatch(e):
            fehler.append(f"Umgebung „{e}“ ist ungültig (Beispiel: NAME=wert).")
    if neustart not in NEUSTART:
        fehler.append("Ungültiges Neustart-Verhalten.")
    return fehler


def _q(text):
    """Als YAML-Text in Anführungszeichen (JSON ist gültiges YAML)."""
    return json.dumps(text, ensure_ascii=False)


def compose_text(name, image, ports=(), volumes=(), env=(), neustart="unless-stopped", befehl=""):
    fehler = pruefen(name, image, ports, volumes, env, neustart)
    if fehler:
        raise ValueError(" ".join(fehler))
    z = ["services:", f"  {name}:", f"    image: {_q(image)}", f"    container_name: {_q(name)}", f"    restart: {neustart}"]
    if befehl:
        z.append(f"    command: {_q(befehl)}")
    if ports:
        z += ["    ports:"] + [f"      - {_q(p)}" for p in ports]
    if volumes:
        z += ["    volumes:"] + [f"      - {_q(v)}" for v in volumes]
    if env:
        z += ["    environment:"] + [f"      - {_q(e)}" for e in env]
    return "\n".join(z) + "\n"


def zielordner(name, basis=None):
    """~/docker/<name>: hier liegt die Compose-Datei, relative Ordner (./daten) landen daneben."""
    return os.path.join(basis or os.path.expanduser("~/docker"), name)


def speichern(name, text, basis=None):
    """Schreibt compose.yaml (nur für den Benutzer lesbar, wegen Passwörtern) und legt Ordner an. Gibt den Pfad zurück."""
    if not NAME.fullmatch(name):
        raise ValueError("Ungültiger Name")
    ordner = zielordner(name, basis)
    os.makedirs(ordner, mode=0o700, exist_ok=True)
    pfad = os.path.join(ordner, "compose.yaml")
    fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return pfad
