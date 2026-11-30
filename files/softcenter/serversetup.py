"""Heimserver automatisch einrichten: Proxmox VE in einer virtuellen Maschine, darin ein eigener S3-Speicher (Garage).

Läuft im Terminal-Fenster als normaler Benutzer (qemu:///session, keine root-Rechte):
    python3 -m softcenter.serversetup --speicher 200 [--s3] [--heimnetz] [--autostart]
Das Fenster (serverdialog.py) ruft dasselbe mit --gui --passwort-stdin auf und liest die @-Zeilen mit.
"""
import argparse
import getpass
import hashlib
import json
import os
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from xml.sax.saxutils import escape

ISO_NAME = "proxmox-ve_9.2-1.iso"
ISO_URL = "https://enterprise.proxmox.com/iso/" + ISO_NAME
ISO_SHA256 = "4e88fe416df9b527624a175f24c9aa07c714d3332afb1ee3dbf3879573ef2c6c"
GARAGE_URL = "https://garagehq.deuxfleurs.fr/_releases/v2.6.0/x86_64-unknown-linux-musl/garage"
GARAGE_SHA256 = "c270bd65431ca32f0b0d5df23bab71e3b64a08517fdf9037968f146ed17c51c7"

VM = "vd-proxmox"
URI = "qemu:///session"
GAST_IP = "10.0.2.15"      # Proxmox im internen Netz der VM
S3_IP = "10.0.2.20"        # Container mit dem S3-Speicher
PORT_WEB, PORT_S3 = 8006, 3900
RESERVE = 48               # GB für Proxmox selbst (System, Auslagerung, Reserve)
BUCKET = "dateien"
FEHLERMARKE = "SYSUPDATE-FEHLER"

DATEN = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "visual-death-sysupdate"
KONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "visual-death-sysupdate"


class Abbruch(Exception):
    pass


GUI = False     # dann Marken für das Fenster statt Farben und Zeilenüberschreiben


def schritte(s3):
    """Schritte in der Reihenfolge, in der sie laufen: (Marke, Anzeigetext)."""
    liste = [("pruefen", "Rechner prüfen"), ("download", "Proxmox herunterladen"),
             ("abbild", "Installationsabbild vorbereiten"), ("installation", "Proxmox installieren"),
             ("start", "Server starten")]
    return liste + ([("s3", "S3-Speicher einrichten")] if s3 else [])


# --- Texte und Dateien (ohne Nebenwirkungen, dadurch prüfbar) ---
def zeitzone(link="/etc/localtime"):
    ziel = os.path.realpath(link)
    return ziel.split("zoneinfo/", 1)[1] if "zoneinfo/" in ziel else "Europe/Berlin"


def antwortdatei(passwort_hash, tz="Europe/Berlin", mit_erststart=False):
    """answer.toml für den Proxmox-Installer. Das Passwort steht nur als Hash darin."""
    q = json.dumps      # JSON-Zeichenketten sind gültige TOML-Zeichenketten
    text = f"""[global]
keyboard = "de"
country = "de"
fqdn = "proxmox.home.arpa"
mailto = "root@localhost.invalid"
timezone = {q(tz)}
root-password-hashed = {q(passwort_hash)}
reboot-mode = "power-off"

[network]
source = "from-dhcp"

[disk-setup]
filesystem = "ext4"
disk-list = ["vda"]
lvm.maxroot = 16
lvm.swapsize = 2
"""
    if mit_erststart:
        text += '\n[first-boot]\nsource = "from-iso"\nordering = "fully-up"\n'
    return text


def s3_schluessel():
    return "GK" + secrets.token_hex(12), secrets.token_hex(32)


def erststart_skript(speicher, key_id, geheim, rpc):
    """Läuft einmal in Proxmox: legt einen Container an und richtet darin Garage ein."""
    garage_toml = f"""metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "sqlite"
replication_factor = 1
rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "{rpc}"
[s3_api]
s3_region = "garage"
api_bind_addr = "0.0.0.0:{PORT_S3}"
"""
    einheit = """[Unit]
Description=Garage S3
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/local/bin/garage -c /etc/garage.toml server
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""
    innen = f"""set -eu
G="/usr/local/bin/garage -c /etc/garage.toml"   # pct exec kennt /usr/local/bin nicht
for i in $(seq 60); do $G status >/dev/null 2>&1 && break; sleep 2; done
NODE=$($G node id -q | cut -d@ -f1)
$G layout assign -z zuhause -c {int(speicher)}G "$NODE"
$G layout apply --version 1
. /root/schluessel
$G key import --yes -n sysupdate "$KEY_ID" "$SECRET" >/dev/null
$G bucket create {BUCKET}
$G bucket allow --read --write --owner {BUCKET} --key sysupdate >/dev/null
rm -f /root/schluessel /root/einrichten.sh
"""
    return f"""#!/bin/bash
# Von Visual Death SysUpdate: eigener S3-Speicher (Garage) in einem Container
set -euo pipefail
# Das Protokoll geht zusätzlich an die serielle Schnittstelle, die der PC in eine Datei schreibt
exec > >(tee -a /var/log/sysupdate-s3.log /dev/ttyS0) 2>&1
umask 022       # strenger sperrt den Container aus seinen eigenen Verzeichnissen aus
T=$(mktemp -d)  # nur für root lesbar, hier liegen die Schlüssel
trap 'c=$?; rm -rf "$T"; [ "$c" = 0 ] || echo "{FEHLERMARKE} (Exit-Code $c)"' EXIT
nochmal() {{ for i in $(seq 30); do "$@" && return 0; sleep 10; done; return 1; }}

nochmal pveam update
VORLAGE=$(pveam available --section system | awk '/debian-13-standard_.*_amd64/ {{print $2}}' | sort -V | tail -n1)
[ -n "$VORLAGE" ]
nochmal pveam download local "$VORLAGE"
nochmal curl -fsSL -o "$T/garage" {shlex.quote(GARAGE_URL)}
echo "{GARAGE_SHA256}  $T/garage" | sha256sum -c -

cat > "$T/garage.toml" <<'ENDE'
{garage_toml}ENDE
cat > "$T/garage.service" <<'ENDE'
{einheit}ENDE
cat > "$T/einrichten.sh" <<'ENDE'
{innen}ENDE
printf 'KEY_ID=%s\\nSECRET=%s\\n' '{key_id}' '{geheim}' > "$T/schluessel"

pct create 100 "local:vztmpl/$VORLAGE" --hostname s3 --unprivileged 1 --features nesting=1 --onboot 1 \\
  --cores 2 --memory 1024 --rootfs local-lvm:{int(speicher) + 4} \\
  --net0 name=eth0,bridge=vmbr0,ip={S3_IP}/24,gw=10.0.2.2 --nameserver 10.0.2.3
pct start 100
pct push 100 "$T/garage" /usr/local/bin/garage --perms 0755
pct push 100 "$T/garage.toml" /etc/garage.toml --perms 0600
pct push 100 "$T/garage.service" /etc/systemd/system/garage.service --perms 0644
pct push 100 "$T/einrichten.sh" /root/einrichten.sh --perms 0700
pct push 100 "$T/schluessel" /root/schluessel --perms 0600
pct exec 100 -- systemctl daemon-reload
pct exec 100 -- systemctl enable --now garage.service
pct exec 100 -- bash /root/einrichten.sh
# Alles fest auf die Platte schreiben: sonst bleiben nach einem Stromausfall kurz danach leere Dateien zurück
pct exec 100 -- sync
sync
echo "S3-Speicher ist eingerichtet."
rm -f -- "$0"
"""


def vm_xml(kennung, platte, iso=None, ram=4096, kerne=2, heimnetz=False, s3=True, protokoll=None):
    adresse = "" if heimnetz else "127.0.0.1"
    weiter = [f"hostfwd=tcp:{adresse}:{PORT_WEB}-{GAST_IP}:8006"]
    if s3:
        weiter.append(f"hostfwd=tcp:{adresse}:{PORT_S3}-{S3_IP}:{PORT_S3}")
    netz = ",".join(["user", "id=vdnet", "net=10.0.2.0/24", f"dhcpstart={GAST_IP}", *weiter])
    cd = "" if iso is None else f"""
    <disk type='file' device='cdrom'>
      <driver name='qemu' type='raw'/>
      <source file='{escape(str(iso), {"'": "&apos;"})}'/>
      <target dev='sda' bus='sata'/>
      <readonly/>
    </disk>"""
    log = "" if protokoll is None else f"<log file='{escape(str(protokoll), {chr(39): '&apos;'})}' append='off'/>"
    return f"""<domain type='kvm' xmlns:qemu='http://libvirt.org/schemas/domain/qemu/1.0'>
  <name>{VM}</name>
  <uuid>{kennung}</uuid>
  <description>Heimserver von Visual Death SysUpdate</description>
  <memory unit='MiB'>{int(ram)}</memory>
  <vcpu>{int(kerne)}</vcpu>
  <os>
    <type arch='x86_64' machine='q35'>hvm</type>
    <boot dev='hd'/>
    <boot dev='cdrom'/>
  </os>
  <features><acpi/><apic/></features>
  <cpu mode='host-passthrough'/>
  <on_poweroff>destroy</on_poweroff>
  <on_reboot>restart</on_reboot>
  <devices>
    <disk type='file' device='disk'>
      <driver name='qemu' type='qcow2' discard='unmap'/>
      <source file='{escape(str(platte), {"'": "&apos;"})}'/>
      <target dev='vda' bus='virtio'/>
    </disk>{cd}
    <graphics type='vnc' port='-1' autoport='yes' listen='127.0.0.1'/>
    <video><model type='virtio'/></video>
    <serial type='pty'>{log}</serial>
    <memballoon model='virtio'/>
    <rng model='virtio'><backend model='random'>/dev/urandom</backend></rng>
  </devices>
  <qemu:commandline>
    <qemu:arg value='-netdev'/>
    <qemu:arg value='{netz}'/>
    <qemu:arg value='-device'/>
    <qemu:arg value='virtio-net-pci,netdev=vdnet,addr=0x10'/>
  </qemu:commandline>
</domain>
"""


def autostart_einheit():
    # $$ wird von systemd zu einem einfachen $
    warte = (f"virsh -c {URI} shutdown {VM} || exit 0; for i in $$(seq 100); do "
             f"virsh -c {URI} domstate {VM} | grep -q 'shut off' && exit 0; sleep 1; done")
    return f"""[Unit]
Description=Heimserver starten und beim Ausschalten sauber herunterfahren (Visual Death SysUpdate)
[Service]
Type=oneshot
RemainAfterExit=yes
Environment=LC_ALL=C
ExecStart=-/usr/bin/virsh -c {URI} start {VM}
ExecStop=/bin/sh -c "{warte}"
TimeoutStopSec=120
[Install]
WantedBy=default.target
"""


# --- Ausführen ---
def sag(text, marke=None):
    if GUI and marke:
        print(f"@SCHRITT {marke}", flush=True)
    print(f"\n== {text}" if GUI else f"\n\033[1m== {text}\033[0m", flush=True)


def lauf(*cmd, eingabe=None, still=False):
    r = subprocess.run(cmd, input=eingabe, text=True, capture_output=still)
    if r.returncode:
        raise Abbruch(f"Befehl fehlgeschlagen: {cmd[0]} (Exit-Code {r.returncode})\n{(r.stderr or '')[-600:]}")
    return r.stdout or ""


def virsh(*args):
    return subprocess.run(["virsh", "-c", URI, *args], capture_output=True, text=True,
                          env=dict(os.environ, LC_ALL="C"))


def schreibe_geheim(pfad, text):
    """Datei anlegen, die von Anfang an nur der Benutzer lesen kann."""
    pfad.unlink(missing_ok=True)
    with os.fdopen(os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(text)


def pruefsumme(pfad):
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for stueck in iter(lambda: f.read(1 << 20), b""):
            h.update(stueck)
    return h.hexdigest()


def port_frei(port, adresse="127.0.0.1"):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((adresse, port))
        except OSError:
            return False
    return True


def lan_adresse():
    """Adresse dieses Rechners im Heimnetz. Es wird nichts gesendet, nur der passende Netzausgang erfragt."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "<Adresse dieses Rechners>"


def vorpruefen(speicher, ram, s3, heimnetz):
    fehlt = [p for p in ("virsh", "qemu-system-x86_64", "qemu-img", "xorriso", "curl", "openssl") if not shutil.which(p)]
    if fehlt:
        raise Abbruch("Es fehlen Programme: " + ", ".join(fehlt) + " (Pakete: qemu-desktop libvirt libisoburn)")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise Abbruch("/dev/kvm ist nicht nutzbar: Virtualisierung im BIOS/UEFI einschalten („VT-x“ oder „SVM“).")
    r = virsh("dominfo", VM)
    if r.returncode == 0:
        raise Abbruch(f"Die virtuelle Maschine „{VM}“ gibt es schon. Es wird nichts überschrieben.")
    if virsh("list").returncode:
        raise Abbruch("libvirt antwortet nicht. Ist das Paket „libvirt“ installiert?")
    if (DATEN / f"{VM}.qcow2").exists():
        raise Abbruch(f"Die Platte {DATEN / (VM + '.qcow2')} liegt noch von einem früheren Versuch da. "
                      "Prüfe sie und lösche sie selbst, dann starte erneut.")
    for port in (PORT_WEB, PORT_S3) if s3 else (PORT_WEB,):
        if not port_frei(port, "0.0.0.0" if heimnetz else "127.0.0.1"):
            raise Abbruch(f"Port {port} ist belegt. Beende das Programm, das ihn nutzt.")
    verfuegbar = next(int(z.split()[1]) for z in open("/proc/meminfo") if z.startswith("MemAvailable:")) // 1024
    if verfuegbar < ram:
        raise Abbruch(f"Zu wenig freier Arbeitsspeicher: {verfuegbar} MB frei, {ram} MB nötig. Programme schließen.")
    # Die Platte wächst mit dem Inhalt; für die Einrichtung selbst reichen etwa 15 GB
    frei = shutil.disk_usage(DATEN).free / 1e9
    if frei < 15:
        raise Abbruch(f"Zu wenig Plattenplatz: {frei:.0f} GB frei, mindestens 15 GB nötig.")
    if frei < speicher + RESERVE:
        print(f"Hinweis: Nur {frei:.0f} GB frei. Der Server darf bis {speicher + RESERVE} GB wachsen.")


def iso_holen():
    ziel = DATEN / ISO_NAME
    if not (ziel.exists() and pruefsumme(ziel) == ISO_SHA256):
        print("Lade das Proxmox-Abbild (1,7 GB) …", flush=True)
        teil = ziel.with_suffix(".part")
        lauf("curl", "-fL", "--retry", "3", "-C", "-", "--progress-bar", "-o", str(teil), ISO_URL)
        if pruefsumme(teil) != ISO_SHA256:
            teil.unlink()
            raise Abbruch("Prüfsumme der heruntergeladenen Datei stimmt nicht. Sie wurde gelöscht.")
        teil.replace(ziel)
    print("Prüfsumme stimmt.")
    return ziel


def passwort_fehler(eins, zwei):
    """Warum dieses Passwort nicht geht – oder None."""
    if len(eins) < 8:
        return "Mindestens 8 Zeichen."
    if "\n" in eins or "\r" in eins:
        return "Keine Zeilenumbrüche."
    if eins != zwei:
        return "Die Eingaben sind verschieden."
    return None


def passwort_hash(passwort):
    return lauf("openssl", "passwd", "-6", "-stdin", eingabe=passwort + "\n", still=True).strip()


def passwort_fragen():
    print("Vergib ein Passwort für die Proxmox-Oberfläche (Benutzer „root“, mindestens 8 Zeichen).")
    for _ in range(3):
        eins = getpass.getpass("Passwort: ")
        fehler = passwort_fehler(eins, eins) or passwort_fehler(eins, getpass.getpass("Wiederholen: "))
        if not fehler:
            return passwort_hash(eins)
        print(fehler)
    raise Abbruch("Kein Passwort vergeben.")


def iso_bauen(quelle, ziel, antwort, skript=None):
    """Kopie des ISO mit Antwortdatei, wie es proxmox-auto-install-assistant macht."""
    bericht = lauf("xorriso", "-indev", str(quelle), "-report_system_area", "cmd", still=True)
    datum = next((z.split()[-1].strip("'") for z in bericht.splitlines() if z.startswith("-volume_date uuid")), "")
    if not datum:
        raise Abbruch("Das ISO ließ sich nicht lesen.")
    os.close(os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    shutil.copyfile(quelle, ziel)
    dateien = {"/auto-installer-mode.toml": 'mode = "iso"\n', "/answer.toml": antwort}
    if skript:
        dateien["/proxmox-first-boot"] = skript
    for name, inhalt in dateien.items():
        quelle_datei = ziel.parent / ("inhalt" + name.replace("/", "-"))
        schreibe_geheim(quelle_datei, inhalt)
        try:
            lauf("xorriso", "-boot_image", "any", "keep", "-volume_date", "uuid", datum,
                 "-dev", str(ziel), "-map", str(quelle_datei), name, still=True)
        finally:
            quelle_datei.unlink()


def vm_festlegen(xml):
    datei = DATEN / f"{VM}.xml"
    datei.write_text(xml)
    lauf("virsh", "-c", URI, "define", str(datei), still=True)


def warten(pruefung, minuten, text):
    start = time.monotonic()
    while time.monotonic() - start < minuten * 60:
        if pruefung():
            print()
            return True
        stand = f"{text} … {int(time.monotonic() - start) // 60} min"
        print(f"@INFO {stand}" if GUI else f"\r{stand}", end="\n" if GUI else "", flush=True)
        time.sleep(10)
    print()
    return False


def web_antwortet():
    return subprocess.run(["curl", "-ksf", "-m", "5", "-o", "/dev/null", f"https://127.0.0.1:{PORT_WEB}/"]).returncode == 0


def s3_aufruf(key_id, geheim, *args):
    """curl mit S3-Anmeldung; die Schlüssel gehen über die Standardeingabe, nicht über die Befehlszeile."""
    return subprocess.run(["curl", "-sf", "-m", "10", "-K", "-", "--aws-sigv4", "aws:amz:garage:s3",
                           "-H", "x-amz-content-sha256: UNSIGNED-PAYLOAD", *args],
                          input=f'user = "{key_id}:{geheim}"\n', capture_output=True, text=True)


def s3_pruefen(key_id, geheim):
    url = f"http://127.0.0.1:{PORT_S3}/{BUCKET}/sysupdate-test.txt"
    if s3_aufruf(key_id, geheim, "-X", "PUT", "--data-binary", "ok", url).returncode:
        return False
    gut = s3_aufruf(key_id, geheim, url).stdout == "ok"
    s3_aufruf(key_id, geheim, "-X", "DELETE", url)
    return gut


def protokoll_ende(pfad, zeilen=15):
    """Die letzten Zeilen dessen, was die Einrichtung in der VM gemeldet hat."""
    try:
        text = Path(pfad).read_text(errors="replace")
    except OSError:
        return "(kein Protokoll aus der VM)"
    sauber = "".join(c for c in text if c.isprintable() or c == "\n")     # keine Steuerzeichen ins Terminal
    return "\n".join([z for z in sauber.splitlines() if z.strip()][-zeilen:]) or "(Protokoll ist leer)"


def autostart():
    ordner = KONFIG.parent / "systemd/user"
    ordner.mkdir(parents=True, exist_ok=True)
    (ordner / "visual-death-server.service").write_text(autostart_einheit())
    lauf("systemctl", "--user", "daemon-reload")
    lauf("systemctl", "--user", "enable", "visual-death-server.service")
    if subprocess.run(["loginctl", "enable-linger"]).returncode:
        print("Hinweis: Ohne „loginctl enable-linger“ startet der Server erst, wenn du dich anmeldest.")


def einrichten(a):
    DATEN.mkdir(parents=True, exist_ok=True, mode=0o700)
    KONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
    sag("Rechner prüfen", "pruefen")
    vorpruefen(a.speicher, a.ram, a.s3, a.heimnetz)
    if a.passwort_stdin:
        eingabe = sys.stdin.readline().rstrip("\n")
        if fehler := passwort_fehler(eingabe, eingabe):
            raise Abbruch(fehler)
        hashwert = passwort_hash(eingabe)
    else:
        hashwert = passwort_fragen()
    sag("Proxmox herunterladen", "download")
    quelle = iso_holen()
    platte, fertig = DATEN / f"{VM}.qcow2", DATEN / "installation.iso"
    zugang = KONFIG / "s3-zugang.txt"
    protokoll = DATEN / "einrichtung.log"
    skript = key_id = geheim = None
    if a.s3:
        key_id, geheim = s3_schluessel()
        skript = erststart_skript(a.speicher, key_id, geheim, secrets.token_hex(32))
    kerne = max(2, min(4, (os.cpu_count() or 2) // 2))
    kennung = str(uuid.uuid4())   # gleiche Kennung, damit die zweite Festlegung dieselbe VM ändert
    angelegt = installiert = False
    try:
        sag("Installationsabbild vorbereiten", "abbild")
        iso_bauen(quelle, fertig, antwortdatei(hashwert, zeitzone(), a.s3), skript)
        print("Virtuelle Maschine anlegen", flush=True)
        lauf("qemu-img", "create", "-q", "-f", "qcow2", str(platte), f"{a.speicher + RESERVE if a.s3 else 64}G")
        angelegt = True
        vm_festlegen(vm_xml(kennung, platte, fertig, a.ram, kerne, False, a.s3))
        lauf("virsh", "-c", URI, "start", VM, still=True)
        sag("Proxmox installiert sich selbst (meist 5 bis 15 Minuten)", "installation")
        if not warten(lambda: virsh("domstate", VM).stdout.strip() == "shut off", 45, "Installation läuft"):
            raise Abbruch("Die Installation wurde nicht fertig. Den Bildschirm der VM zeigt: "
                          f"virt-viewer -c {URI} {VM}")
        # Ein Absturz schaltet die VM auch ab: eine fertige Installation hat deutlich Daten geschrieben
        if os.stat(platte).st_blocks * 512 < 1.5e9:
            raise Abbruch("Die VM hat sich ausgeschaltet, ohne Proxmox zu installieren.")
        installiert = True
    finally:
        fertig.unlink(missing_ok=True)          # enthält Passwort-Hash und S3-Schlüssel
        if angelegt and not installiert:        # halbe Installation wegräumen – nur, was dieser Lauf angelegt hat
            virsh("destroy", VM)
            virsh("undefine", VM)
            platte.unlink(missing_ok=True)
    if a.s3:
        schreibe_geheim(zugang, f"Adresse:    http://127.0.0.1:{PORT_S3}\nRegion:     garage\nBucket:     {BUCKET}\n"
                                f"Access Key: {key_id}\nSecret Key: {geheim}\n")
    sag("Server starten", "start")
    vm_festlegen(vm_xml(kennung, platte, None, a.ram, kerne, a.heimnetz, a.s3, protokoll))
    lauf("virsh", "-c", URI, "start", VM, still=True)
    if not warten(web_antwortet, 10, "Proxmox startet"):
        raise Abbruch(f"Proxmox antwortet nicht. Bildschirm der VM: virt-viewer -c {URI} {VM}")
    gemeldet = lambda: FEHLERMARKE in protokoll_ende(protokoll)
    if a.s3:
        sag("S3-Speicher einrichten", "s3")
    if a.s3 and (not warten(lambda: gemeldet() or s3_pruefen(key_id, geheim), 30, "S3-Speicher wird eingerichtet")
                 or gemeldet()):
        raise Abbruch("Der S3-Speicher antwortet nicht.\n" + protokoll_ende(protokoll)
                      + "\nVollständig in der Proxmox-Oberfläche unter „Shell“: cat /var/log/sysupdate-s3.log")
    if a.autostart:
        autostart()
    sag("Fertig – dein Heimserver läuft", "fertig")
    wo = lan_adresse() if a.heimnetz else "127.0.0.1"
    print(f"Proxmox:  https://{wo}:{PORT_WEB}  (Benutzer root, dein Passwort; die Zertifikatswarnung ist normal)")
    if a.s3:
        print(f"S3:       http://{wo}:{PORT_S3}  – getestet: Datei geschrieben, gelesen, gelöscht")
        print(f"Zugang:   {zugang}  (nur für dich lesbar)")


def main(argv=None):
    p = argparse.ArgumentParser(description="Proxmox mit S3-Speicher in einer virtuellen Maschine einrichten")
    p.add_argument("--speicher", type=int, default=200, help="Platz für Dateien in GB")
    p.add_argument("--ram", type=int, default=4096, help="Arbeitsspeicher der VM in MB")
    p.add_argument("--s3", action="store_true", help="eigenen S3-Speicher einrichten")
    p.add_argument("--heimnetz", action="store_true", help="auch für andere Geräte im Heimnetz erreichbar")
    p.add_argument("--autostart", action="store_true", help="Server beim Hochfahren starten")
    p.add_argument("--passwort-stdin", action="store_true", help="Passwort als erste Zeile der Standardeingabe")
    p.add_argument("--gui", action="store_true", help="Ausgabe für das Fenster")
    a = p.parse_args(argv)
    global GUI
    GUI = a.gui
    if os.geteuid() == 0:
        p.error("Bitte nicht als root starten.")
    if not 10 <= a.speicher <= 4000 or not 2048 <= a.ram <= 65536:
        p.error("Speicher 10–4000 GB, RAM 2048–65536 MB.")
    def beenden(*_):     # „Abbrechen“ im Fenster: wie Strg+C, damit aufgeräumt wird
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, beenden)
    try:
        einrichten(a)
    except Abbruch as e:
        print(f"@FEHLER\n✗ {e}" if GUI else f"\n\033[31m✗ {e}\033[0m")
        return 1
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
