"""Läuft gerade ein Laden oder Installieren? Erkennt pacman, paru, yay und makepkg – egal, wer sie gestartet hat."""
import os

PROGRAMME = ("pacman", "paru", "yay", "makepkg")
NUR_LESEN = set("silgp")   # -Ss, -Si, -Sl, -Sg, -Sp zeigen nur an


def ist_arbeit(argv):
    """argv eines Prozesses: True, wenn er Pakete lädt, baut oder installiert."""
    if not argv:
        return False
    namen = [os.path.basename(a) for a in argv[:2]]   # makepkg läuft als „bash /usr/bin/makepkg“
    programm = next((n for n in namen if n in PROGRAMME), None)
    if programm is None:
        return False
    rest = argv[namen.index(programm) + 1:]
    if "--dbpath" in rest or "-b" in rest:             # checkupdates arbeitet auf einer eigenen Kopie
        return False
    if programm == "makepkg":
        return not {"--printsrcinfo", "--packagelist"} & set(rest)   # --verifysource lädt die Quellen
    schalter = [a for a in rest if a.startswith("-") and not a.startswith("--")]
    if programm in ("paru", "yay") and not rest:       # ohne Angaben heißt: alles aktualisieren
        return True
    for a in schalter:
        if a[1:2] == "U":
            return True
        if a[1:2] == "S" and not NUR_LESEN & set(a[2:]):
            return a != "-Sy" or len(schalter) > 1
    return "--sync" in rest or "--upgrade" in rest


def laeuft(proc="/proc"):
    for eintrag in os.scandir(proc):
        if not eintrag.name.isdigit():
            continue
        try:
            with open(os.path.join(eintrag.path, "cmdline"), "rb") as f:
                argv = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        if ist_arbeit([a for a in argv if a]):
            return True
    return False
