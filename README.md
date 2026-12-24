<p align="center"><img src="files/visual-death-sysupdate.png" width="128" alt="Logo"></p>

<h1 align="center">Visual Death SysUpdate</h1>

<p align="center"><b>Software, System und Updates an einem Ort</b> für Arch Linux und Arch-Derivate.<br>
Qt6-Oberfläche, getestet auf CachyOS. Bei allem siehst du, was gerade passiert.</p>

<p align="center">
  <a href="#installation">Installation</a> ·
  <a href="#was-es-kann">Was es kann</a> ·
  <a href="#aufbau">Aufbau</a> ·
  <a href="#releases">Releases</a>
</p>

<p align="center">
  <img src="docs/screenshot-sysupdate-breit.png" width="900" alt="Visual Death SysUpdate – Updates im Dunkelmodus, mit Ablauf und Protokoll">
</p>

> Früher **SoftCenter** bzw. Auto Update GUI. Bestehende Installationen aktualisieren sich wie gewohnt.

## Auf einen Blick

| | |
|---|---|
| **Updates** | Zeitplan per systemd-Timer, auch nachts ohne Login. Optional Btrfs-Snapshot vorher, dann `pacman -Syu` und AUR. Ablaufanzeige in Echtzeit, Sicherheitsprüfung mit `arch-audit`. |
| **Software** | Suche in Repo, AUR und Flathub, kuratierte Sammlungen, Installieren und sicheres Entfernen im eingebetteten Terminal. |
| **System** | Systemübersicht, Desktop-Berater, Wartung (verwaiste Pakete, Cache, `.pacnew`, Dienste), CPU-Optimierung für CachyOS. |
| **Einrichten** | System-Assistent für Gaming, Entwicklung, Heimserver, Büro und Kreativ, Hilfe beim Umstieg von Windows, Docker-Verwaltung mit Docker-Hub-Suche und ein vollautomatischer Heimserver mit Proxmox und S3-Speicher. |
| **Betrieb** | Server-Cockpit für laufende Proxmox-Server: Knoten, Container und VMs im Blick, mit Status-Punkt, der bei Problemen auf Gelb und Rot springt. |
| **Dazu** | Pac-Man als Fortschrittsanzeige 👾, Systray mit Update-Zähler, Hell/Dunkel, Akzentfarbe, Selbst-Update über GitHub-Releases. |

<p align="center">
  <img src="docs/screenshot-software.png" width="440" alt="Software – kuratierte Sammlung">
  &nbsp;
  <img src="docs/screenshot-assistent.png" width="440" alt="System-Assistent">
</p>

## Installation

```bash
git clone --depth 1 https://github.com/peter1965p/auto-update-gui.git
cd auto-update-gui && sudo ./install.sh
```

Start: Menü → **Visual Death SysUpdate**, oder `auto-update-gui`. Entfernen: `sudo ./uninstall.sh`.

**Benötigt:** `python-pyqt6`, `git`, `curl`, `pacman-contrib` (checkupdates).
**Optional:** `snapper`, `paru` oder `yay`, `arch-audit`, `cachyos-rate-mirrors` oder `reflector`, `pacman-contrib` (`paccache`).

`install.sh` deaktiviert Tray-Applet und Timer von Cachy-Update (`arch-update`) für den aufrufenden Benutzer, aber nur, wenn vorhanden. Ohne die Root-Teile (Timer, Dienst) lässt sich die App auch nur als Software-Center nutzen; die Update-Automatik richtet `install.sh` ein.

Optionen: `--tray` (ohne Fenster starten), `--theme=dark|light`.

## Was es kann

### Updates

- **Zeitplan** per systemd-Timer: täglich, wöchentlich oder nach dem Start. Läuft auch nachts ohne Login, weckt den Rechner aus dem Standby und verhindert Standby während des Updates; verpasste Läufe werden nachgeholt.
- **Ablauf:** optional Btrfs-Snapshot (Snapper) → `pacman -Syu` → optional AUR (paru; fehlt es, wird es vorher eingerichtet) → ganz zum Schluss, auf Visual Death OS (und nur dort), die OS-Werkzeuge und alle installierten Visual-Death-Programme aus ihren GitHub-Releases (`itlab-aktualisieren` und `itlab-programme-aktualisieren`, eigene Phase „Visual-Death-Programme“; auf jedem anderen System entfällt der Schritt, SysUpdate aktualisiert dann nur das System).
- **Ablaufanzeige** mit Start, Ende und Dauer pro Schritt, aktueller Tätigkeit, Download-Fortschritt in Echtzeit (MiB, Prozent, MiB/s, Restzeit) und einem Ablaufprotokoll mit Uhrzeiten (Rohausgabe oder ausgewertet).
- **Sicherheitsprüfung** mit `arch-audit` (CVE, Schweregrad, Fix verfügbar; Warnung nur, wenn es einen Fix gibt). Die Karte zeigt die schwersten Pakete, „Alle anzeigen“ klappt die ganze Liste auf.
- **Neustart-Hinweis:** Nach Updates erkennt das Tool, ob ein Neustart sinnvoll ist (Kernel ersetzt, systemd, glibc, Treiber oder Microcode aktualisiert), zeigt unten den Knopf „System neu starten“ und meldet es einmal im Tray.
- **Mirrors:** Status und Knopf „Mirrors jetzt aktualisieren“ (`cachyos-rate-mirrors` oder `reflector`, je nach System).
- **Systray** mit Update-Zähler, Benachrichtigungen und Autostart, ersetzt Cachy-Update. Das Zahnrad dreht sich, während geladen, gebaut oder installiert wird.

<details>
<summary><b>Wenn etwas scheitert oder lange dauert</b></summary>

- **Sicherheit verstehen und beheben:** Zu jedem Paket mit bekannter Lücke zeigt das Tool, wozu es dient, ob du es selbst installiert hast, wer es braucht, ob ein Dienst läuft und ob er von außen erreichbar ist, dazu die Meldungen des Arch-Sicherheitsteams. **„Beheben“** spielt vorhandene Updates ein und schlägt sonst Maßnahmen vor, die das Risiko senken (Dienste stoppen, Pakete entfernen), jede einzeln als Schalter, nie voreingeschaltet, mit sichtbarem Befehl.
- **Reparieren statt entfernen (KI):** Für Pakete ohne Fix gibt es **„Reparieren“**. Die App holt das Paketrezept aus dem Arch-Gitlab und den Quelltext (`makepkg`, Prüfsummen und Signaturen aktiv), liest die Meldungen des Sicherheitsteams und nimmt einen verlinkten Upstream-Fix, wenn er unverändert passt. Sonst wählt eine KI die betroffenen Dateien und schreibt den Fix als Patch, der vorab probeweise angewendet wird. Gebaut wird mit den Tests des Pakets, danach siehst du den Diff. Installiert wird erst nach deiner Bestätigung, mit Snapper-Schnappschuss, in gleicher Version: Ein späterer Fix von Arch ersetzt das selbst gebaute Paket beim normalen Update. Sieht die KI die Lücke im aktuellen Code schon geschlossen, muss sie **je CVE** die Codezeilen zitieren, und **die App prüft selbst, ob sie wirklich im Quelltext stehen**; ein „wahrscheinlich behoben“ zählt nicht, nicht belegte CVEs bleiben offen. Sind alle belegt, gilt das Paket für genau diese Version und diese CVEs als „bereits geschlossen“: Es steht nicht mehr als Lücke in Liste und Tray, sondern **in Grün unter „geprüft und sicher“**, mit Begründung und „Wieder als offen führen“. Neue Version oder neue CVE macht es wieder offen. Bei großen Quelldateien wählt die KI die Stellen aus einer Funktionsliste (bei Bedarf in zwei Runden). „Reparieren“ gibt es in der Übersicht und in den Details. Bausteine, die viele Pakete brauchen (z. B. libxml2), sind erlaubt, mit Warnung und Schnappschuss; Anmeldung, Start und Paketverwaltung (pam, systemd, openssl, glibc, coreutils, pacman, curl …) sind ausgenommen. Bauabhängigkeiten installierst du selbst; die App nennt sie. `arch-audit` meldet ein repariertes Paket weiter, weil es nur Versionen vergleicht.
- **Sicherheits-Autopilot (Schalter in den Einstellungen, standardmäßig aus):** Prüft im Hintergrund, höchstens alle 12 Stunden, zwei Pakete je Lauf und mit niedriger Priorität. Belegt geschlossene Lücken landen in Grün unter „geprüft und sicher“. Ist eine Lücke echt offen, schreibt die KI den Fix, die App baut und testet das Paket und meldet im Tray: „Fix gebaut, wartet auf deine Freigabe“. **Installiert wird nie von selbst**: Du siehst den Diff und bestätigst. Unklares oder Gescheitertes wird erst nach Tagen wieder versucht, das spart Kontingent. Er nutzt dein KI-Kontingent.
- **Startet sich nach einem Update selbst neu:** Wird das Tool aktualisiert (Selbst-Update, `install.sh`, Paketverwaltung), merkt der laufende Systray das und startet sich im Hintergrund neu, sobald nichts läuft und das Fenster zu ist. Ein offenes Fenster wird nie unter den Händen weggezogen.
- **Welche KI?** Zuerst dein eigenes **Claude-Abo** (Claude Code, `claude -p` ohne Werkzeuge), dann ein **API-Schlüssel** (Anthropic oder ein OpenAI-kompatibler Dienst mit eigener Adresse und Modell), dann ein **lokales Modell** (Ollama). Ist nichts bereit, führt „KI einrichten …“ durch. Schlüssel liegen im Schlüsselbund (`secret-tool`), sonst in einer Datei, die nur du lesen kannst. Der Quelltext des Pakets geht an den gewählten Anbieter.
- **Aussetzen bis zum Folge-Update:** Scheitert ein AUR-Paket (z. B. kaputter Download beim Betreuer), bietet der fehlgeschlagene Schritt zwei Wege: „dauerhaft überspringen“ oder „aussetzen, bis ein Folge-Update kommt“. Ausgesetzte Pakete merkt sich das Tool samt Version; der nächtliche Lauf und das Visual Death SysUpdate im Hintergrund prüfen im AUR, ob es eine andere Version gibt, und nehmen das Paket dann selbst wieder auf (Meldung im Tray, „Wieder aufnehmen“ geht auch von Hand).
- **Ausnahmeliste:** Pakete, die der automatische Lauf überspringen soll (pacman und paru, `--ignore`). Am fehlgeschlagenen AUR-Schritt gibt es dazu einen Knopf „Paket künftig überspringen“.
- **Warnung vor langen Bauvorgängen:** Würde ein AUR-Update große Pakete aus dem Quelltext bauen (PHP, Chromium, Kernel, Compiler …), markiert die Updateliste sie mit ⏱ und vor dem Start fragt das Tool nach, mit Hinweis auf fertig gebaute Alternativen (Repo-Paket, Chaotic-AUR, `-bin`) und der Möglichkeit, die Pakete auszusetzen.

</details>

### Software

- **Suche** in Repo und AUR, Kategorien und **kuratierte Sammlungen** (Entwicklung, Office, Spiele …), einzeln oder komplett installierbar.
- **Flathub:** Repo-Treffer erscheinen sofort, das AUR folgt; ein eigener Filter durchsucht Flathub. Findet sich nichts, öffnet „Im Web suchen“ GitHub, Flathub oder das AUR im Browser. Nichts wird automatisch von fremden Quellen gebaut.
- **Installieren und Entfernen im eingebetteten Terminal** (Passwort- und Rückfragen funktionieren).
- **Update-Regel:** Gibt es offene Updates, fragt die App vor dem Installieren „erst aktualisieren?“ (keine Teil-Updates).
- **Sicheres Entfernen:** Vorher eine Vorschau, was alles mit entfernt würde. Wird ein Paket noch gebraucht, sagt die App, von wem. Systemkritische Pakete sind geschützt.
- **Einrichtungs-Hinweise:** Nach einer Installation bietet das Tool an, was das Paket noch braucht, etwa den Kartenleser-Dienst bei der AusweisApp, die Initialisierung von PostgreSQL/MariaDB oder das Starten von Docker, Valkey, Bluetooth oder CUPS. Nur wenn es noch nicht eingerichtet ist, mit sichtbarem Befehl.

### System und Wartung

- **Systemübersicht:** Hardware, installierte Desktops, **installierte Sammlungen**, jeweils mit „Entfernen“.
- **Desktop-Berater:** bewertet KDE, GNOME, Xfce, Hyprland & Co. nach Profil und Hardware.
- **Wartung:** verwaiste Pakete, Paket-Cache, `.pacnew`-Dateien, fehlgeschlagene Dienste, Flatpak.
- **CPU-Optimierung (CachyOS):** erkennt, welche Repo-Stufe (v3, v4, znver4) deine CPU kann, vergleicht mit den eingetragenen Repos und schlägt eine Umstellung vor, oder warnt, wenn die Stufe zu hoch ist.
- **Systemerkennung** (Arch, CachyOS, EndeavourOS, Garuda, Manjaro, BlackArch, Artix) mit Hinweisen zu Zusatzquellen.

### Einrichten

- **System-Assistent:** Gaming, Entwicklung, Heimserver, Büro und Kreativ frei kombinierbar, mit Rückfragen. Der Rechner wird geprüft (Virtualisierung, Arbeitsspeicher, Platz, Grafik) und alles **gemeinsam** gerechnet: Ampel mit Begründung, dann der sichtbare Befehl im Terminal.
- **Von Windows kommend:** „Was hatte ich dort, und was nehme ich hier?“ mit Suche und Installieren-Knopf.
- **Docker:** Einrichtung (installieren, starten, Rechte), Container, Images, Volumes, Netzwerke, Protokolle, Auslastung, Compose und Aufräumen.
- **Docker Hub:** Reiter „✦ Docker Hub“: Suche auf hub.docker.com (dorthin geht nur der Suchbegriff), Treffer mit „Installieren“ einrichten (Name, Port, Ordner, Neustart-Verhalten). Bekannte Images bringen sinnvolle Vorgaben und ein zufälliges Passwort mit. Du siehst die Compose-Datei vor dem Start; sie landet in `~/docker/<name>/compose.yaml` (nur für dich lesbar) und läuft im sichtbaren Terminal.
- **Heimserver vollautomatisch:** Proxmox VE wird geladen (Prüfsumme geprüft) und ohne Rückfragen in einer virtuellen Maschine installiert; darin entsteht auf Wunsch ein eigener S3-Speicher ([Garage](https://garagehq.deuxfleurs.fr/)). Du vergibst nur das Passwort in einem Fenster, das jeden Schritt mit Häkchen zeigt, ohne Konsole und mit watschelnden Tux-Pinguinen. Für die Einrichtung selbst sind keine root-Rechte nötig; die Oberfläche ist unter `https://127.0.0.1:8006` erreichbar (auf Wunsch auch im Heimnetz), die S3-Zugangsdaten stehen in `~/.config/visual-death-sysupdate/s3-zugang.txt`.

### Betrieb: Server-Cockpit

Sobald ein Proxmox-Server verbunden ist und geantwortet hat, erscheint in der Seitenleiste der Bereich „Betrieb“. Das Cockpit zeigt Knoten, CPU, Arbeitsspeicher, Platte sowie alle Container und VMs. Der Punkt oben pulsiert grün bei „SYSTEM IDLE“, springt auf Gelb (ab 85 %) und Rot (ab 95 % oder wenn der Server nicht antwortet). Namen führen direkt zur Instanz in der Proxmox-Oberfläche; Start, Neustart und Stopp gibt es nur nach Rückfrage.

- Zugang per **API-Token** (nie das Passwort), das Geheimnis liegt im Schlüsselbund. Für „nur ansehen“ reicht die Rolle `PVEAuditor`.
- Das Zertifikat wird beim Verbinden mit Fingerabdruck angezeigt und nach deiner Bestätigung gemerkt; ändert es sich, wird die Verbindung abgelehnt.

### Und sonst

- **Pac-Man** 👾 als Fortschrittsanzeige: bei Updates und Installationen frisst er Punkte und Geister nach dem echten Fortschritt („READY!“, „LEVEL CLEAR“, „GAME OVER“).
- Helles oder dunkles Theme, Akzentfarbe, responsives Layout (bis zu drei Spalten).
- **Selbst-Update** über GitHub-Releases (Hinweis und ein Klick, mit Passwortabfrage).
- **Über Visual Death SysUpdate:** Autorenkarte unten in der Seitenleiste (Klick öffnet Version, GitHub und Webseite).

## Aufbau

| Pfad | Zweck |
|---|---|
| `files/auto-update-gui` | Startskript (findet das Paket) |
| `files/softcenter/` | Python-Paket: `window` (Seitenleiste, Terminal), `updates`, `software`, `maintenance`, `pages` (System), `cockpit` (gemeinsame Bausteine: Kacheln, Schritte, Fußleiste), `backend`, `catalog`, `desktops`, `pacbar`, `common` (Theme, Einstellungen) |
| `files/softcenter/{assistant,blocks,windows,docker_page,dockercli,dockerhub}.py` | Assistent, Windows-Übersetzer, Docker-Verwaltung und Docker-Hub-Suche |
| `files/softcenter/{server_page,proxmox}.py` | Server-Cockpit und Proxmox-Anbindung (API-Token, Fingerabdruck) |
| `files/softcenter/{serversetup,serverdialog,tuxbar}.py` | Heimserver: Proxmox-VM und S3-Speicher einrichten, Fenster und Fortschrittsbalken |
| `files/auto-update-run` | vom systemd-Service ausgeführt: Snapshot, `pacman -Syu`, AUR |
| `files/auto-update-apply` | schreibt Konfiguration und Timer (via `pkexec`) |
| `files/auto-update-self` | holt einen Release-Tag von GitHub und installiert ihn (via `pkexec`) |
| `files/auto-update.{service,timer}` | systemd-Units |

Prüfungen: `python3 -m unittest discover -s tests`

## Releases

Die Versionsnummer steht in `files/softcenter/common.py` (`VERSION`). Neue Version veröffentlichen:

```bash
# VERSION erhöhen, committen, dann:
git tag vX.Y.Z && git push origin main vX.Y.Z
gh release create vX.Y.Z --notes "Was ist neu"
```

Das Selbst-Update vergleicht den neuesten Release-Tag mit `VERSION`.

## Herkunft

Die Software-Seiten stammen aus dem früheren Projekt *SoftCenter* (PySide6) und wurden hier auf PyQt6 übernommen.

## Unterstützen

Gefällt dir das Tool? [☕ I need a Dollar or Coffee](https://github.com/sponsors/peter1965p)

## Lizenz

MIT, siehe `LICENSE`. Eingebundene Bibliotheken (u. a. PyQt6, GPL) stehen unter ihren eigenen Lizenzen.
