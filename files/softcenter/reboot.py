"""Erkennt, ob nach Updates ein Neustart nötig ist (Kernel, systemd, glibc, Treiber …)."""
import os
import re
import time
from datetime import datetime

PACMAN_LOG = "/var/log/pacman.log"
# Pakete, deren Update erst nach einem Neustart vollständig wirkt
CRITICAL = re.compile(r"^(?!.*-(headers|docs)$)(linux(-(zen|lts|hardened|mainline|xanmod[a-z0-9-]*|cachyos[a-z0-9-]*))?|linux-firmware[a-z-]*|systemd|glibc|"
                      r"nvidia[a-z0-9-]*|intel-ucode|amd-ucode|cryptsetup|dbus|dbus-broker|mkinitcpio|grub)$")
ALPM = re.compile(r"^\[(\d{4}-\d\d-\d\dT[\d:]+[+-]\d{4})\] \[ALPM\] (?:upgraded|installed|downgraded|reinstalled) (\S+) ")


def boot_time(uptime=None, now=None):
    """Startzeitpunkt des Rechners als Unix-Zeit."""
    if uptime is None:
        try: uptime = float(open("/proc/uptime").read().split()[0])
        except (OSError, ValueError): return None
    return (time.time() if now is None else now) - uptime


def reboot_reasons(log=PACMAN_LOG, boot=None, release=None, modules_dir="/usr/lib/modules", log_lines=None):
    """Liste von Gründen, warum ein Neustart sinnvoll ist (leer = nicht nötig).
    1) Der laufende Kernel hat kein Modulverzeichnis mehr -> er wurde ersetzt.
    2) Seit dem Start wurden kritische Pakete aktualisiert."""
    reasons = []
    release = os.uname().release if release is None else release
    if release and not os.path.isdir(os.path.join(modules_dir, release)):
        reasons.append("Der Kernel wurde aktualisiert (läuft: %s)" % release)
    boot = boot_time() if boot is None else boot
    if boot is None:
        return reasons
    if log_lines is None:
        try:
            with open(log, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 600_000))
                log_lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            log_lines = []
    seen = []
    for line in log_lines:
        m = ALPM.match(line)
        if not m or not CRITICAL.match(m.group(2)):
            continue
        try:
            ts = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S%z").timestamp()
        except ValueError:
            continue
        if ts > boot and m.group(2) not in seen:
            seen.append(m.group(2))
    if seen and not reasons:
        reasons.append("Seit dem Start aktualisiert: %s" % ", ".join(seen[:6]) + (" …" if len(seen) > 6 else ""))
    elif seen:
        reasons.append("Außerdem: %s" % ", ".join(seen[:6]) + (" …" if len(seen) > 6 else ""))
    return reasons
