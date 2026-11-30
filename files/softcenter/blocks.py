"""Bausteine, Fragen und Rechnung des Einrichtungs-Assistenten (ohne Fenster, dadurch prüfbar)."""
from dataclasses import dataclass, field

GRUND_RAM = 4.0   # Desktop mit Browser
GRUND_DISK = 5


@dataclass(frozen=True)
class Wahl:
    key: str
    text: str
    pakete: tuple = ()
    aur: tuple = ()
    ram: float = 0.0
    disk: int = 0
    dienste: tuple = ()
    vorgabe: bool = False
    virtuell: bool = False


@dataclass(frozen=True)
class Frage:
    key: str
    text: str
    wahlen: tuple
    mehrfach: bool = True


BAUSTEINE = {
    "gaming": ("🎮 Gaming", (
        Frage("laden", "Woher kommen deine Spiele?", (
            Wahl("steam", "Steam", ("steam",), disk=80, vorgabe=True, ram=4),
            Wahl("heroic", "Epic, GOG, Amazon (Heroic)", ("heroic-games-launcher",), disk=40),
            Wahl("lutris", "Andere Windows-Spiele (Lutris, Wine)", ("lutris", "wine-staging", "winetricks"), disk=20))),
        Frage("extras", "Was dazu?", (
            Wahl("mango", "Anzeige für FPS und Temperaturen (MangoHud)", ("mangohud",), vorgabe=True),
            Wahl("mode", "Leistungsmodus (GameMode)", ("gamemode",), vorgabe=True),
            Wahl("discord", "Discord", ("discord",), ram=0.5),
            Wahl("obs", "Aufnehmen und streamen (OBS)", ("obs-studio",), ram=1))),
    )),
    "dev": ("🛠️ Entwicklung", (
        Frage("sprachen", "Womit programmierst du?", (
            Wahl("web", "Web (Node.js, npm)", ("nodejs", "npm"), disk=3, vorgabe=True),
            Wahl("python", "Python", ("python", "python-pip", "python-pipx"), disk=2, vorgabe=True),
            Wahl("dotnet", "C# / .NET", ("dotnet-sdk",), disk=3),
            Wahl("rust", "Rust", ("rustup",), disk=5, ram=1),
            Wahl("android", "Android", ("android-tools",), aur=("android-studio",), disk=25, ram=4))),
        Frage("editor", "Welcher Editor?", (
            Wahl("code", "Code (Open-Source-Variante)", ("code",), ram=1, disk=1, vorgabe=True),
            Wahl("vscode", "Visual Studio Code (Microsoft)", aur=("visual-studio-code-bin",), ram=1, disk=1),
            Wahl("kate", "Kate (leicht)", ("kate",))), mehrfach=False),
        Frage("werkzeug", "Werkzeuge", (
            Wahl("git", "Git und GitHub-CLI", ("git", "github-cli"), vorgabe=True),
            Wahl("docker", "Docker mit Compose", ("docker", "docker-compose", "docker-buildx"), ram=1, disk=20,
                 dienste=("docker.service",)))),
        Frage("db", "Datenbanken", (
            Wahl("pg", "PostgreSQL", ("postgresql",), ram=0.5, disk=5),
            Wahl("maria", "MariaDB", ("mariadb",), ram=0.5, disk=5),
            Wahl("sqlite", "SQLite", ("sqlite",)))),
    )),
    "server": ("🏠 Heimserver", (
        Frage("aufgaben", "Was soll der Server können?", (
            Wahl("dateien", "Dateien-Cloud (eigener S3-Speicher)", ram=0.5, vorgabe=True),
            Wahl("backup", "Sicherungen annehmen", ram=0.5),
            Wahl("filter", "Werbefilter fürs Heimnetz", ram=0.5),
            Wahl("sdb", "Datenbank-Server", ram=2, disk=20),
            Wahl("webseite", "Eigene Webseite", ram=1, disk=5))),
        Frage("speicher", "Wie viel Speicher für deine Dateien?", (
            Wahl("klein", "50 GB", disk=50), Wahl("mittel", "200 GB", disk=200, vorgabe=True),
            Wahl("gross", "1 TB", disk=1000)), mehrfach=False),
        Frage("immer", "Läuft der Rechner immer?", (
            Wahl("ja", "Ja, Tag und Nacht"), Wahl("nein", "Nein, nur wenn ich da bin", vorgabe=True)), mehrfach=False),
        Frage("weg", "Zugriff von unterwegs?", (
            Wahl("nein", "Nein, nur zu Hause", vorgabe=True),
            Wahl("tailscale", "Ja, über Tailscale", ("tailscale",), dienste=("tailscaled.service",))), mehrfach=False),
        Frage("netz", "Wer darf im Heimnetz darauf zugreifen?", (
            Wahl("pc", "Nur dieser Rechner", vorgabe=True),
            Wahl("alle", "Auch andere Geräte im Heimnetz")), mehrfach=False),
    )),
    "office": ("📄 Büro & Alltag", (
        Frage("was", "Was brauchst du?", (
            Wahl("office", "Office-Paket (LibreOffice)", ("libreoffice-fresh", "libreoffice-fresh-de"), ram=1, disk=2, vorgabe=True),
            Wahl("mail", "E-Mail (Thunderbird)", ("thunderbird", "thunderbird-i18n-de"), ram=1, disk=1, vorgabe=True),
            Wahl("druck", "Drucken", ("cups", "cups-pdf", "system-config-printer"), dienste=("cups.service",), vorgabe=True),
            Wahl("scan", "Scannen", ("sane", "simple-scan")),
            Wahl("pdf", "PDF bearbeiten", ("xournalpp",)))),
    )),
    "kreativ": ("🎬 Kreativ", (
        Frage("was", "Was willst du machen?", (
            Wahl("foto", "Fotos bearbeiten (GIMP)", ("gimp",), ram=1.5, disk=2, vorgabe=True),
            Wahl("zeichnen", "Zeichnen (Krita)", ("krita",), ram=1.5, disk=2),
            Wahl("vektor", "Logos (Inkscape)", ("inkscape",), ram=1, disk=1),
            Wahl("video", "Videos schneiden (Kdenlive)", ("kdenlive",), ram=4, disk=30),
            Wahl("ton", "Ton bearbeiten (Audacity)", ("audacity",), ram=0.5),
            Wahl("drei", "3D (Blender)", ("blender",), ram=4, disk=5))),
    )),
}
SERVER_GRUND = Wahl("grund", "Virtuelle Maschine für den Server",
                    ("qemu-desktop", "libvirt", "virt-manager", "dnsmasq", "edk2-ovmf", "libisoburn"), ram=4, disk=48,
                    dienste=("libvirtd.service",), virtuell=True)


@dataclass
class Plan:
    pakete: list = field(default_factory=list)
    aur: list = field(default_factory=list)
    dienste: list = field(default_factory=list)
    ram_server: float = 0.0
    ram_pc: float = GRUND_RAM
    disk: int = GRUND_DISK
    virtuell: bool = False
    hinweise: list = field(default_factory=list)
    server: list = field(default_factory=list)   # Argumente für die Einrichtung des Heimservers

    @property
    def ram(self):
        return self.ram_pc + self.ram_server


def vorgaben(baustein):
    return {f.key: [w.key for w in f.wahlen if w.vorgabe] for f in BAUSTEINE[baustein][1]}


def planen(auswahl, db_im_server=False):
    """auswahl: {baustein: {frage: [wahl, …]}}. Rechnet alles gemeinsam und vermeidet Doppeltes."""
    p = Plan()

    def dazu(w, server=False):
        p.pakete.extend(x for x in w.pakete if x not in p.pakete)
        p.aur.extend(x for x in w.aur if x not in p.aur)
        p.dienste.extend(x for x in w.dienste if x not in p.dienste)
        p.disk += w.disk
        p.virtuell |= w.virtuell
        if server:
            p.ram_server += w.ram

    gleichzeitig = {}
    for baustein, antworten in auswahl.items():
        server = baustein == "server"
        if server:
            dazu(SERVER_GRUND, True)
        for frage in BAUSTEINE[baustein][1]:
            for w in frage.wahlen:
                if w.key not in antworten.get(frage.key, []):
                    continue
                if baustein == "dev" and frage.key == "db" and db_im_server and "server" in auswahl and w.key != "sqlite":
                    p.ram_server += w.ram
                    p.disk += w.disk
                    p.hinweise.append(f"{w.text} läuft im Heimserver und wird nicht doppelt auf dem PC installiert.")
                    continue
                dazu(w, server)
                if not server:
                    gleichzeitig[baustein] = gleichzeitig.get(baustein, 0) + w.ram
    # Gespielt, geschnitten und programmiert wird selten gleichzeitig: es zählt der hungrigste Baustein plus ein Drittel
    if gleichzeitig:
        groesster = max(gleichzeitig.values())
        p.ram_pc += groesster + (sum(gleichzeitig.values()) - groesster) / 3
    if "server" in auswahl:
        a = auswahl["server"]
        if "ja" in a.get("immer", []):
            p.hinweise.append("Dauerbetrieb: Standby im Energiemenü ausschalten, Strombedarf beachten.")
        p.server = ["--speicher", str(next((w.disk for f in BAUSTEINE["server"][1] if f.key == "speicher"
                                            for w in f.wahlen if w.key in a.get("speicher", [])), 200))]
        if "dateien" in a.get("aufgaben", []):
            p.server.append("--s3")
        if "alle" in a.get("netz", []):
            p.server.append("--heimnetz")
        if "ja" in a.get("immer", []):
            p.server.append("--autostart")
        p.hinweise.append("Proxmox wird automatisch in einer virtuellen Maschine installiert (Download 1,7 GB). "
                          "Nach den Paketen fragt ein Fenster nur noch nach dem Passwort für die Oberfläche.")
        offen = [w.text for f in BAUSTEINE["server"][1] if f.key == "aufgaben" for w in f.wahlen
                 if w.key != "dateien" and w.key in a.get("aufgaben", [])]
        if offen:
            p.hinweise.append("Noch von Hand in Proxmox einzurichten: " + ", ".join(offen) + ".")
    if "gaming" in auswahl:
        p.hinweise.append("Steam braucht das Paketquellen-Verzeichnis „multilib“ (bei CachyOS meist schon aktiv).")
    return p


def bewerten(plan, hw):
    """hw: {threads, ram, frei, virtuell, gpus}. Gibt (Ampel, Gründe) zurück; Ampel: gut, knapp, nein."""
    stufe, gruende = 0, []

    def melde(neu, text):
        nonlocal stufe
        stufe = max(stufe, neu)
        gruende.append(("✅", "⚠️", "❌")[neu] + " " + text)

    if plan.virtuell:
        if hw["virtuell"]:
            melde(0, "Virtualisierung ist verfügbar.")
        else:
            melde(2, "Virtualisierung fehlt: im BIOS/UEFI „VT-x“ oder „SVM“ einschalten.")
    anteil = plan.ram / hw["ram"] if hw["ram"] else 9
    text = f"Arbeitsspeicher: etwa {plan.ram:.1f} GB nötig, {hw['ram']:.1f} GB da.".replace(".", ",", 2)
    melde(2 if anteil > 1.1 else 1 if anteil > 0.8 else 0, text)
    text = f"Plattenplatz: etwa {plan.disk} GB nötig, {hw['frei']:.0f} GB frei."
    melde(2 if plan.disk > hw["frei"] else 1 if plan.disk > hw["frei"] * 0.8 else 0, text)
    if plan.virtuell and hw["threads"] < 4:
        melde(1, f"Nur {hw['threads']} Rechenkerne: Der Server und du teilt sie euch.")
    if any(p in plan.pakete for p in ("steam", "blender", "kdenlive")) and hw["gpus"] and set(hw["gpus"]) <= {"intel", "other"}:
        melde(1, "Nur Onboard-Grafik: für aufwendige Spiele, 3D und Video eher schwach.")
    return ("gut", "knapp", "nein")[stufe], gruende


def befehl(plan, verfuegbar=None, helfer="paru"):
    """Shell-Befehl für das Terminal. verfuegbar: Menge bekannter Paketnamen (Unbekannte werden weggelassen)."""
    pakete = [p for p in plan.pakete if verfuegbar is None or p in verfuegbar]
    teile = []
    if pakete:
        teile.append("sudo pacman -S --needed " + " ".join(pakete))
    if plan.aur and helfer:
        teile.append(f"{helfer} -S --needed " + " ".join(plan.aur))
    for dienst in plan.dienste:
        paketlos = dienst == "docker.service" and "docker" not in pakete
        if not paketlos:
            teile.append(f"sudo systemctl enable --now {dienst}")
    return " && ".join(teile)
