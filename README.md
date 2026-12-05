<p align="center"><img src="files/visual-death-sysupdate.png" width="128" alt="Logo"></p>

# Visual Death SysUpdate

> Früher **SoftCenter** bzw. Auto Update GUI. Bestehende Installationen aktualisieren sich wie gewohnt.

**Software, System und Updates an einem Ort** für Arch Linux und Arch-Derivate (getestet auf CachyOS).
Qt6-Oberfläche mit Seitenleiste: Software finden und installieren, Installiertes sehen und sauber entfernen,
das System verwalten und automatische Updates planen – und bei allem sehen, was gerade passiert.

<p align="center">
  <img src="docs/screenshot-sysupdate.png" width="900" alt="Visual Death SysUpdate – Updates">
</p>
<p align="center">
  <img src="docs/screenshot-software.png" width="440" alt="Software – kuratierte Sammlung">
  &nbsp;
  <img src="docs/screenshot-terminal.png" width="440" alt="Installation mit Pac-Man-Fortschritt (Flathub, Repo, AUR)">
</p>

## Was es kann

### Updates
- **Zeitplan** per systemd-Timer: täglich, wöchentlich oder nach dem Start – auch nachts ohne Login,
  weckt den Rechner aus dem Standby und verhindert Standby während des Updates; verpasste Läufe werden nachgeholt.
- **Ablauf:** optional Btrfs-Snapshot (Snapper) → `pacman -Syu` → auf Visual Death Lab OS die Lab-Programme (`itlab-aktualisieren`, eigene Phase „Lab“) → optional AUR (paru; fehlt es, wird es vorher eingerichtet).
- **Ablaufanzeige** mit Start, Ende und Dauer pro Schritt, aktueller Tätigkeit, Download-Fortschritt in Echtzeit
  (MiB, Prozent, MiB/s, Restzeit) und einem Ablaufprotokoll mit Uhrzeiten (Rohausgabe oder ausgewertet).
- **Sicherheit verstehen und beheben:** Zu jedem Paket mit bekannter Lücke zeigt das Tool, wozu es dient, ob du es selbst installiert hast, wer es braucht, ob ein Dienst läuft und ob er von außen erreichbar ist, dazu die Meldungen des Arch-Sicherheitsteams. **„Beheben“** spielt vorhandene Updates ein und schlägt sonst nur Maßnahmen vor, die das Risiko senken (unnötige Dienste stoppen, unnötige Pakete entfernen) – jede einzeln zum Ankreuzen, mit sichtbarem Befehl. Es baut keine Entwicklungsstände und installiert nichts Fremdes.
- **Sicherheitsprüfung** mit `arch-audit` (CVE, Schweregrad, Fix verfügbar; Warnung nur, wenn es einen Fix gibt).
- **Aussetzen bis zum Folge-Update:** Scheitert ein AUR-Paket (z. B. kaputter Download beim Betreuer), bietet der fehlgeschlagene Schritt zwei Wege: „dauerhaft überspringen“ oder „aussetzen, bis ein Folge-Update kommt“. Ausgesetzte Pakete merkt sich das Tool samt Version; der nächtliche Lauf und das Visual Death SysUpdate im Hintergrund prüfen im AUR, ob es eine andere Version gibt, und nehmen das Paket dann selbst wieder auf (Meldung im Tray, „Wieder aufnehmen“ geht auch von Hand).
- **Ausnahmeliste:** Pakete, die der automatische Lauf überspringen soll (pacman und paru, `--ignore`). Am fehlgeschlagenen AUR-Schritt gibt es dazu einen Knopf „Paket künftig überspringen“.
- **Mirrors:** Status und Knopf „Mirrors jetzt aktualisieren“ (`cachyos-rate-mirrors` oder `reflector`, je nach System).
- **Animiertes Tray-Symbol:** Das Zahnrad dreht sich, während geladen, gebaut oder installiert wird.
- **Systray** mit Update-Zähler, Benachrichtigungen und Autostart; ersetzt Cachy-Update.

### Software
- **Suche** in Repo und AUR, Kategorien und **kuratierte Sammlungen** (Entwicklung, Office, Spiele …),
  einzeln oder komplett installierbar.
- **Installieren und Entfernen im eingebetteten Terminal** (Passwort- und Rückfragen funktionieren).
- **Update-Regel:** Gibt es offene Updates, fragt die App vor dem Installieren „erst aktualisieren?“ (keine Teil-Updates).
- **Sicheres Entfernen:** Vorher eine Vorschau, was alles mit entfernt würde. Wird ein Paket noch gebraucht, sagt die App von wem.
  Systemkritische Pakete sind geschützt.

### System und Wartung
- **Systemübersicht:** Hardware, installierte Desktops, **installierte Sammlungen** – jeweils mit „Entfernen“.
- **Desktop-Berater:** bewertet KDE, GNOME, Xfce, Hyprland & Co. nach Profil und Hardware.
- **Suche mit Flathub:** Repo-Treffer erscheinen sofort, das AUR folgt; ein eigener Filter durchsucht Flathub. Findet sich nichts, öffnet „Im Web suchen“ GitHub, Flathub oder das AUR im Browser – nichts wird automatisch von fremden Quellen gebaut.
- **CPU-Optimierung (CachyOS):** erkennt, welche Repo-Stufe (v3, v4, znver4) deine CPU kann, vergleicht mit den eingetragenen Repos und schlägt eine Umstellung vor – oder warnt, wenn die Stufe zu hoch ist.
- **Einrichtungs-Hinweise:** Nach einer Installation bietet das Tool an, was das Paket noch braucht – etwa den Kartenleser-Dienst bei der AusweisApp, die Initialisierung von PostgreSQL/MariaDB oder das Starten von Docker, Valkey, Bluetooth oder CUPS. Nur wenn es noch nicht eingerichtet ist, mit sichtbarem Befehl.
- **Über Visual Death SysUpdate:** Autorenkarte unten in der Seitenleiste (Klick öffnet Version, GitHub und Webseite).
- **Warnung vor langen Bauvorgängen:** Würde ein AUR-Update große Pakete aus dem Quelltext bauen (PHP, Chromium, Kernel, Compiler …), markiert die Updateliste sie mit ⏱ und vor dem Start fragt das Tool nach – mit Hinweis auf fertig gebaute Alternativen (Repo-Paket, Chaotic-AUR, `-bin`) und der Möglichkeit, die Pakete auszusetzen.
- **Neustart-Hinweis:** Nach Updates erkennt das Tool, ob ein Neustart sinnvoll ist (Kernel ersetzt, systemd, glibc, Treiber oder Microcode aktualisiert), zeigt unten den Knopf „System neu starten“ und meldet es einmal im Tray.
- **Wartung:** verwaiste Pakete, Paket-Cache, `.pacnew`-Dateien, fehlgeschlagene Dienste, Flatpak.
- **Systemerkennung** (Arch, CachyOS, EndeavourOS, Garuda, Manjaro, BlackArch, Artix) mit Hinweisen zu Zusatzquellen.

### Und sonst
- **Pac-Man** 👾 als Fortschrittsanzeige: bei Updates und Installationen frisst er Punkte und Geister nach dem
  echten Fortschritt („READY!“, „LEVEL CLEAR“, „GAME OVER“).
- Helles/dunkles Theme, Akzentfarbe, responsives Layout (bis zu drei Spalten).
- **Selbst-Update** über GitHub-Releases (Hinweis und ein Klick, mit Passwortabfrage).

### Einrichten

<p align="center"><img src="docs/screenshot-assistent.png" width="900" alt="Einrichtungs-Assistent"></p>

- **Assistent:** Gaming, Entwicklung, Heimserver, Büro und Kreativ frei kombinierbar, mit Rückfragen. Der Rechner wird geprüft (Virtualisierung, Arbeitsspeicher, Platz, Grafik) und alles **gemeinsam** gerechnet: Ampel mit Begründung, dann der sichtbare Befehl im Terminal.
- **Von Windows kommend:** „Was hatte ich dort, und was nehme ich hier?“ mit Suche und Installieren-Knopf.
- **Docker:** Einrichtung (installieren, starten, Rechte), Container, Images, Volumes, Netzwerke, Protokolle, Auslastung, Compose und Aufräumen.
- **Heimserver vollautomatisch:** Proxmox VE wird geladen (Prüfsumme geprüft) und ohne Rückfragen in einer virtuellen Maschine installiert; darin entsteht auf Wunsch ein eigener S3-Speicher ([Garage](https://garagehq.deuxfleurs.fr/)). Du vergibst nur das Passwort in einem Fenster, das jeden Schritt mit Häkchen zeigt – ohne Konsole, mit watschelnden Tux-Pinguinen. Für die Einrichtung selbst sind keine root-Rechte nötig; die Oberfläche ist unter `https://127.0.0.1:8006` erreichbar (auf Wunsch auch im Heimnetz), die S3-Zugangsdaten stehen in `~/.config/visual-death-sysupdate/s3-zugang.txt`.

## Installation

```bash
git clone --depth 1 https://github.com/peter1965p/auto-update-gui.git
cd auto-update-gui && sudo ./install.sh
```

Benötigt: `python-pyqt6`, `git`, `curl`, `pacman-contrib` (checkupdates); optional `snapper`, `paru`/`yay`,
`arch-audit`, `cachyos-rate-mirrors` oder `reflector`, `pacman-contrib` (`paccache`).
`install.sh` deaktiviert Tray-Applet und Timer von Cachy-Update (`arch-update`) für den aufrufenden Benutzer (nur wenn vorhanden).
Entfernen: `sudo ./uninstall.sh`. Start: Menü → **Visual Death SysUpdate**, oder `auto-update-gui`.

Ohne die Root-Teile (Timer, Dienst) lässt sich die App auch nur als Software-Center nutzen; die Update-Automatik
richtet `install.sh` ein.

## Aufbau

| Pfad | Zweck |
|---|---|
| `files/auto-update-gui` | Startskript (findet das Paket) |
| `files/softcenter/` | Python-Paket: `window` (Seitenleiste, Terminal), `updates`, `software`, `maintenance`, `pages` (System), `backend`, `catalog`, `desktops`, `pacbar`, `common` (Theme, Einstellungen) |
| `files/softcenter/{assistant,blocks,windows,docker_page,dockercli}.py` | Assistent, Windows-Übersetzer, Docker-Verwaltung |
| `files/softcenter/{serversetup,serverdialog,tuxbar}.py` | Heimserver: Proxmox-VM und S3-Speicher einrichten, Fenster und Fortschrittsbalken |
| `files/auto-update-run` | vom systemd-Service ausgeführt: Snapshot, `pacman -Syu`, AUR |
| `files/auto-update-apply` | schreibt Konfiguration und Timer (via `pkexec`) |
| `files/auto-update-self` | holt einen Release-Tag von GitHub und installiert ihn (via `pkexec`) |
| `files/auto-update.{service,timer}` | systemd-Units |

Optionen: `--tray` (ohne Fenster starten), `--theme=dark|light`.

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

Prüfungen: `python3 -m unittest discover -s tests`

## Lizenz

MIT, siehe `LICENSE`. Eingebundene Bibliotheken (u. a. PyQt6, GPL) stehen unter ihren eigenen Lizenzen.
