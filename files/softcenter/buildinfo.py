"""Welche AUR-Pakete werden beim Update aus dem Quelltext gebaut – und wie lange dauert das ungefähr?"""
import os
import re

# (Muster, Stufe, Hinweis); Stufe 2 = sehr lang, 1 = lang. Fertig gebaute Pakete (-bin, -appimage) zählen nicht.
HEAVY = [
    (r"^(ungoogled-)?chromium", 2, "Browser aus dem Quelltext"),
    (r"^qt[56]-webengine|^electron[0-9]*$|^webkit2?gtk|^firefox.*-(git|hg)$", 2, "Browser-Engine aus dem Quelltext"),
    (r"^(llvm|clang|rust|gcc|ghc|go-src|dotnet-)", 2, "Compiler aus dem Quelltext"),
    (r"^linux(-(zen|lts|hardened|mainline|git|xanmod[a-z0-9-]*|cachyos[a-z0-9-]*))?$", 2, "Kernel aus dem Quelltext"),
    (r"^(libreoffice[a-z-]*|onlyoffice|wine[a-z-]*|blender|krita|kdenlive)(-git)?$", 1, "großes Programm aus dem Quelltext"),
    (r"^php[0-9]*(-.+)?$", 1, "PHP wird neu kompiliert"),
    (r"^(nodejs(-lts-[a-z]+)?|python[0-9]*|ruby|perl|qt[56]-base|qt[56]-declarative|mesa|ffmpeg|opencv|boost|gtk[34])(-git)?$", 1,
     "große Bibliothek aus dem Quelltext"),
]
BINARY = re.compile(r"(-bin|-appimage|-binary|-prebuilt)$")


def classify(name):
    """Rückgabe (stufe, hinweis) für Pakete, die beim Update lange bauen, sonst None."""
    if BINARY.search(name):
        return None
    for rx, level, why in HEAVY:
        if re.search(rx, name):
            return level, why
    return None


def heavy_in(lines):
    """Aus Zeilen 'name alt -> neu' die schweren Pakete: Liste (name, stufe, hinweis)."""
    out = []
    for l in lines:
        parts = l.split()
        if parts and (c := classify(parts[0])):
            out.append((parts[0], c[0], c[1]))
    return out


def duration_text(level, threads=None):
    threads = threads or os.cpu_count() or 1
    base = "oft über 30 Minuten" if level >= 2 else "oft 10 bis 30 Minuten"
    return "%s bei %d Kernen" % (base, threads)


def alternatives(name, run=None, aur_info=None):
    """Fertig gebaute Alternativen zu einem AUR-Paket, das sonst kompiliert würde. Rückgabe: Liste von Texten.
    run(cmd-Liste) -> (Exit-Code, Ausgabe); aur_info(namen) -> vorhandene AUR-Namen (für Tests austauschbar)."""
    import json
    import subprocess
    import urllib.request
    if run is None:
        def run(cmd):
            r = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
            return r.returncode, r.stdout
    if aur_info is None:
        def aur_info(names):
            try:
                url = "https://aur.archlinux.org/rpc/v5/info?" + "&".join("arg[]=" + n for n in names)
                with urllib.request.urlopen(url, timeout=6) as r:
                    return {p["Name"] for p in json.load(r).get("results", [])}
            except Exception:
                return set()
    out = []
    base = re.sub(r"[0-9]+$", "", name)
    if base and base != name:  # php85 -> php: gleiche Software, im Repo vorgebaut
        code, text = run(["pacman", "-Si", base])
        if code == 0:
            ver = next((l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("Version")), "")
            out.append("Im Repo gibt es „%s“ %s fertig gebaut (sudo pacman -S %s)." % (base, ver, base))
    code, text = run(["pacman-conf", "--repo-list"])
    if code == 0 and "chaotic-aur" in text.split():
        c, _ = run(["pacman", "-Si", "chaotic-aur/" + name])
        if c == 0:
            out.append("In Chaotic-AUR gibt es „%s“ vorgebaut (sudo pacman -S chaotic-aur/%s)." % (name, name))
    if not BINARY.search(name) and (name + "-bin") in aur_info([name + "-bin"]):
        out.append("Im AUR gibt es „%s-bin“ (fertige Binärdatei, kein Kompilieren)." % name)
    return out
