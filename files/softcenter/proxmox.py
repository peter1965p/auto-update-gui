"""Proxmox VE über die API (ohne Fenster, dadurch prüfbar).

Zugang per API-Token (nie das Passwort). Ist das Zertifikat von Proxmox von einer CA signiert, der das System vertraut
(z. B. Let's Encrypt oder die eigene Heimnetz-CA), wird es normal geprüft (Kette und Hostname). Ist es selbst ausgestellt,
merkt sich das Tool beim ersten Verbinden seinen Fingerabdruck (nach Rückfrage); ändert er sich später, wird die Verbindung
abgelehnt."""
import hashlib
import http.client
import json
import re
import socket
import ssl
import urllib.parse

HOST = re.compile(r"[A-Za-z0-9.\-]+|\[[0-9A-Fa-f:]+\]")
TOKEN_ID = re.compile(r"[A-Za-z0-9_.\-]+@[A-Za-z0-9_.\-]+![A-Za-z0-9_.\-]+")
NAME = re.compile(r"[A-Za-z0-9 _.\-]{1,40}")
AKTIONEN = {"start": "start", "stop": "shutdown", "neustart": "reboot", "hart-stop": "stop"}
GRENZE_WARN = 0.85       # CPU, RAM, Platte: ab hier gelb
GRENZE_ALARM = 0.95      # ab hier rot


class ProxmoxFehler(Exception):
    pass


def _kontext(pruefen=False):
    """pruefen=True: normale Prüfung gegen die Zertifikate des Systems. Sonst ungeprüft (dann gilt der Fingerabdruck)."""
    if pruefen:
        return ssl.create_default_context()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def vertraut(host, port=8006, timeout=6):
    """True, wenn das Server-Zertifikat von einer dem System vertrauten CA stammt und zum Namen passt."""
    try:
        with socket.create_connection((host, port), timeout) as s, _kontext(True).wrap_socket(s, server_hostname=host):
            return True
    except (OSError, ssl.SSLError):
        return False


def fingerabdruck(host, port=8006, timeout=6):
    """SHA-256-Fingerabdruck des Server-Zertifikats, z. B. 'AB:CD:…' (zum Anzeigen und Merken)."""
    try:
        with socket.create_connection((host, port), timeout) as s, _kontext().wrap_socket(s, server_hostname=host) as t:
            der = t.getpeercert(True)
    except (OSError, ssl.SSLError) as e:
        raise ProxmoxFehler(f"Keine Verbindung zu {host}:{port} ({e.__class__.__name__})") from e
    h = hashlib.sha256(der).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def pruefen(host, port, token_id=None):
    fehler = []
    if not HOST.fullmatch(host or ""):
        fehler.append("Die Adresse ist ungültig (Beispiel: 192.168.178.210).")
    if not (isinstance(port, int) and 0 < port < 65536):
        fehler.append("Der Port ist ungültig (üblich: 8006).")
    if token_id is not None and not TOKEN_ID.fullmatch(token_id or ""):
        fehler.append("Die Token-ID sieht anders aus (Beispiel: root@pam!sysupdate).")
    return fehler


class Client:
    def __init__(self, host, port, token_id, secret, fingerabdruck_soll, timeout=8, verbinden=None, verbinden_vertraut=None):
        if pruefen(host, port, token_id):
            raise ProxmoxFehler(" ".join(pruefen(host, port, token_id)))
        self.host, self.port, self.token_id, self.secret = host, port, token_id, secret
        self.soll, self.timeout = (fingerabdruck_soll or "").upper(), timeout
        self._verbinden = verbinden or (lambda: http.client.HTTPSConnection(host, port, timeout=timeout, context=_kontext()))
        # Von Hand eingesetzte Verbindung (Tests): keine Vertrauensprüfung, außer sie wird mitgegeben.
        self._vertraut = verbinden_vertraut or (None if verbinden else
                                                 (lambda: http.client.HTTPSConnection(host, port, timeout=timeout, context=_kontext(True))))

    def _oeffnen(self):
        """(Verbindung, geprüft). Zuerst die normale Prüfung; scheitert nur sie am Zertifikat, gilt der Fingerabdruck."""
        if self._vertraut:
            conn = self._vertraut()
            try:
                conn.connect()
                return conn, True
            except ssl.SSLCertVerificationError:
                conn.close()
        conn = self._verbinden()
        conn.connect()
        return conn, False

    def anfrage(self, methode, pfad, daten=None):
        conn = None
        try:
            conn, geprueft = self._oeffnen()
            if not geprueft:
                der = conn.sock.getpeercert(True)
                h = hashlib.sha256(der).hexdigest().upper()
                ist = ":".join(h[i:i + 2] for i in range(0, len(h), 2))
                if not self.soll or ist != self.soll:
                    raise ProxmoxFehler("Das Zertifikat des Servers hat sich geändert. Verbinde den Server neu, wenn du das erwartest.")
            kopf = {"Authorization": f"PVEAPIToken={self.token_id}={self.secret}", "Accept": "application/json"}
            body = None
            if daten is not None:
                body = urllib.parse.urlencode(daten)
                kopf["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(methode, "/api2/json" + pfad, body=body, headers=kopf)
            r = conn.getresponse()
            roh = r.read()
        except ProxmoxFehler:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException) as e:
            raise ProxmoxFehler(f"Server antwortet nicht ({e.__class__.__name__})") from e
        finally:
            if conn:
                conn.close()
        if r.status in (401, 403):
            raise ProxmoxFehler("Zugang abgelehnt: Token oder Rechte prüfen.")
        if r.status >= 400:
            raise ProxmoxFehler(f"Proxmox meldet Fehler {r.status}.")
        try:
            return json.loads(roh)["data"]
        except (ValueError, KeyError) as e:
            raise ProxmoxFehler("Unerwartete Antwort von Proxmox.") from e

    def version(self):
        return self.anfrage("GET", "/version").get("version", "?")

    def knoten(self):
        return [n["node"] for n in self.anfrage("GET", "/nodes") if re.fullmatch(r"[A-Za-z0-9\-]+", n.get("node", ""))]

    def aktion(self, node, art, vmid, was):
        if art not in ("lxc", "qemu") or was not in AKTIONEN or not str(vmid).isdigit() or not re.fullmatch(r"[A-Za-z0-9\-]+", node):
            raise ProxmoxFehler("Ungültige Aktion.")
        return self.anfrage("POST", f"/nodes/{node}/{art}/{vmid}/status/{AKTIONEN[was]}", {})


def anteil(a, b):
    return (a / b) if b else 0.0


def zusammenfassen(client, version=None):
    """Alles, was die Seite zeigt: Knoten, Last, Gäste und die Ampel (on = ruhig, warn = Achtung, err = Alarm)."""
    node = client.knoten()[0]
    st = client.anfrage("GET", f"/nodes/{node}/status")
    gaeste = []
    for art in ("lxc", "qemu"):
        for g in client.anfrage("GET", f"/nodes/{node}/{art}"):
            gaeste.append(dict(id=int(g["vmid"]), name=g.get("name", str(g["vmid"])), art=art, laeuft=g.get("status") == "running",
                               cpu=float(g.get("cpu") or 0), ram=int(g.get("mem") or 0), ram_max=int(g.get("maxmem") or 0),
                               laufzeit=int(g.get("uptime") or 0)))
    gaeste.sort(key=lambda g: g["id"])
    mem, root = st.get("memory", {}), st.get("rootfs", {})
    werte = dict(cpu=float(st.get("cpu") or 0), ram=anteil(mem.get("used", 0), mem.get("total", 0)),
                 platte=anteil(root.get("used", 0), root.get("total", 0)))
    zustand, gruende = "on", []
    for name, w in (("CPU", werte["cpu"]), ("Arbeitsspeicher", werte["ram"]), ("Platte", werte["platte"])):
        if w >= GRENZE_ALARM:
            zustand = "err"; gruende.append(f"{name} bei {w:.0%}")
        elif w >= GRENZE_WARN:
            zustand = "err" if zustand == "err" else "warn"; gruende.append(f"{name} bei {w:.0%}")
    return dict(node=node, version=version or "", cpu=werte["cpu"], ram_benutzt=mem.get("used", 0), ram_gesamt=mem.get("total", 0),
                platte_benutzt=root.get("used", 0), platte_gesamt=root.get("total", 0), gaeste=gaeste,
                laufen=sum(1 for g in gaeste if g["laeuft"]), zustand=zustand, gruende=gruende)


def instanz_link(host, port, art, vmid):
    """Adresse der Instanz in der Proxmox-Oberfläche (Konsole des Containers oder der VM)."""
    return f"https://{host}:{port}/#v1:0:={art}%2F{int(vmid)}:4:::::::"


def oberflaeche_link(host, port):
    return f"https://{host}:{port}/"


def dauer(sekunden):
    if sekunden <= 0:
        return "aus"
    t, rest = divmod(int(sekunden), 86400)
    h, rest = divmod(rest, 3600)
    return f"{t} T {h} h" if t else f"{h} h {rest // 60} min"


def bytes_text(n):
    for grenze, einheit in ((1 << 30, "GB"), (1 << 20, "MB"), (1 << 10, "KB")):
        if n >= grenze:
            return f"{n / grenze:.1f}".replace(".", ",") + f" {einheit}"
    return f"{n} B"


# ---- gespeicherte Server (Einstellungen) und Token-Geheimnisse (Schlüsselbund)
def server_laden(cfg):
    try:
        liste = json.loads(str(cfg.value("servers", "[]")))
    except ValueError:
        return []
    return [s for s in liste if isinstance(s, dict) and not pruefen(s.get("host", ""), s.get("port", 0), s.get("token_id", ""))
            and NAME.fullmatch(s.get("name", ""))]


def server_speichern(cfg, liste):
    cfg.setValue("servers", json.dumps(liste))


def geheimnis_name(name):
    return f"proxmox:{name}"
