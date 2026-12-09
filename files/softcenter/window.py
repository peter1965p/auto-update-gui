"""Hauptfenster: Seitenleiste mit Bereichen, Kopfzeile und die Seiten (Updates, Software, Wartung, System)."""
import html
import shlex

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                             QStackedWidget, QVBoxLayout, QWidget)

from . import backend, common, cockpit, hints, system_info
from .about import AuthorCard
from .catalog import CURATED, GROUPS
from .common import app_icon, apply_theme, cfg, make_label, set_state, theme
from .assistant import AssistantPage
from .docker_page import DockerPage
from .server_page import ServerDialog, ServerPage, gesehen
from .maintenance import MaintenancePage
from .pages import AdvisorPage, OverviewPage
from .software import SoftwarePage
from .terminal_dialog import TerminalDialog
from .updates import UpdatesPage
from .windows import WindowsPage

APP_NAME = "Visual Death SysUpdate"
PAGE_UPDATES, PAGE_SOFTWARE, PAGE_MAINT, PAGE_OVERVIEW, PAGE_ADVISOR, PAGE_ASSIST, PAGE_WINDOWS, PAGE_DOCKER, PAGE_SERVER = range(9)


class PageHeader(QWidget):
    """Icon, Titel, Untertitel, Status-Pill und Hell/Dunkel-Schalter über jeder Seite."""

    def __init__(self):
        super().__init__()
        self.icon = QLabel()
        self.icon.setObjectName("headerIcon")
        self.icon.setFixedSize(44, 44)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = make_label("", "pageTitle")
        self.subtitle = make_label("", "pageSubtitle")
        self.pill = make_label("", "pill")
        self.pill.setMinimumWidth(120)
        self.pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pill.setVisible(False)
        self.pill_rest = ""
        self.pulse_state = "on"
        self.pulse = QTimer(self)
        self.pulse.setInterval(50)
        self.pulse.timeout.connect(self.pulse_tick)
        self.theme_btn = QPushButton()
        self.theme_btn.setObjectName("flat")
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        row.addWidget(self.icon)
        row.addLayout(texts, 1)
        row.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.theme_btn)

    def set(self, icon, title, subtitle, pill=None, state="on"):
        self.icon.setText(icon)
        self.title.setText(title)
        self.subtitle.setText(subtitle)
        self.pill.setVisible(bool(pill))
        self.pulse_state = state
        if pill:
            set_state(self.pill, state)
            if state in cockpit.PUNKT and pill.startswith("●"):
                self.pill_rest = html.escape(pill[1:])
                self.pulse.start()
                self.pulse_tick()
            else:
                self.pulse.stop()
                self.pill.setText(pill)
        else:
            self.pulse.stop()

    def pulse_tick(self):
        """Der Punkt im Status-Chip pulsiert: grün (alles ruhig), gelb (Achtung), rot (Alarm). Der Text bleibt ruhig."""
        c = cockpit.punkt_farbe(self.pulse_state)
        if c:
            self.pill.setText(f'<span style="color:{c}">●</span>{self.pill_rest}')


class MainWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("root")
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1320, 820)
        self.setMinimumSize(1180, 700)
        self._sysinfo = None
        self._upd_header = ("", "", "off")
        self._build_ui()
        self.updates.refresh_header()
        self.nav.setCurrentRow(self._row_of(("updates", "")))
        app.aboutToQuit.connect(self.software.shutdown)

    # --- Aufbau ---
    def _build_ui(self):
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(240)
        # Kopf: Logo links, daneben der Name zweizeilig und linksbündig
        logo = QWidget()
        logo.setStyleSheet("background: transparent;")
        kopf = QHBoxLayout(logo)
        kopf.setContentsMargins(14, 16, 10, 8)
        kopf.setSpacing(10)
        wappen = QLabel()  # Logo
        wappen.setPixmap(app_icon().pixmap(48, 48))
        name = QLabel("Visual Death\nSysUpdate")
        name.setObjectName("logo")
        kopf.addWidget(wappen)
        kopf.addWidget(name, 1)
        sub = QLabel("Software · System · Updates")
        sub.setObjectName("logoSub")
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._add_section("Updates & System")
        self.nav_updates = self._add_item("Updates", ("updates", ""))
        self._add_item("Installiert", ("installed", ""))
        self._add_item("Wartung", ("maintenance", ""))
        self._add_item("Systemübersicht", ("overview", ""))
        self._add_item("Desktop-Berater", ("advisor", ""))
        self._add_section("Einrichten")
        self._add_item("System-Assistent", ("assistant", ""))
        self._add_item("Von Windows kommend", ("windows", ""))
        self._add_item("Docker", ("docker", ""))
        self.server_abschnitt = None
        self.nav_verbinden = None        # „Server verbinden …“ nur, solange noch kein Server bekannt ist
        self._add_section("Entdecken")
        self._add_item("Software & Pakete", ("group", "Alle Kategorien"))
        self.nav.currentItemChanged.connect(self.on_nav_changed)

        settings_btn = QPushButton("⚙  Einstellungen")
        settings_btn.setObjectName("flat")
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.clicked.connect(lambda: self.updates.open_settings())
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 0, 12)
        side.setSpacing(0)
        side.addWidget(logo)
        side.addWidget(sub)
        side.addWidget(self.nav, 1)
        side.addWidget(settings_btn)
        side.addWidget(AuthorCard())

        content = QWidget()
        content.setObjectName("content")
        self.header = PageHeader()
        self.header.theme_btn.clicked.connect(self.toggle_theme)
        self._update_theme_btn()

        self.updates = UpdatesPage(self.app, self)
        self.software = SoftwarePage(self)
        self.maint = MaintenancePage(self)
        self.overview = OverviewPage(self)
        self.advisor = AdvisorPage()
        self.advisor.install_requested.connect(lambda cmd, q: self.run_in_terminal(cmd, q, install=True))
        self.stack = QStackedWidget()
        self.assist = AssistantPage(self)
        self.windows = WindowsPage(self)
        self.docker = DockerPage(self)
        self.server = ServerPage(self)
        self.server.zustand_geaendert.connect(self.server_zustand)
        for page in (self.updates, self.software, self.maint, self.overview, self.advisor, self.assist, self.windows,
                     self.docker, self.server):
            self.stack.addWidget(page)
        self.updates.header_changed.connect(self.on_updates_header)
        self.updates.badge_changed.connect(self.on_badge)

        c = QVBoxLayout(content)
        c.setContentsMargins(28, 22, 28, 12)
        c.setSpacing(16)
        c.addWidget(self.header)
        c.addWidget(self.stack, 1)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(sidebar)
        root.addWidget(content, 1)
        self.server_menue()

    def server_menue(self):
        """Das Server-Cockpit gibt es nur, wenn ein Server wirklich geantwortet hat."""
        da = self.server_abschnitt is not None
        if not gesehen() and self.nav_verbinden is None:
            zeile = next(i for i in range(self.nav.count()) if self.nav.item(i).text() == "ENTDECKEN")
            self.nav_verbinden = QListWidgetItem("Server verbinden …")
            self.nav_verbinden.setData(Qt.ItemDataRole.UserRole, ("serververbinden", ""))
            self.nav_verbinden.setSizeHint(QSize(0, 36))
            self.nav.insertItem(zeile, self.nav_verbinden)
        elif gesehen() and self.nav_verbinden is not None:
            self.nav.takeItem(self.nav.row(self.nav_verbinden))
            self.nav_verbinden = None
        if gesehen() and not da:
            zeile = next(i for i in range(self.nav.count()) if self.nav.item(i).text() == "ENTDECKEN")
            kopf = QListWidgetItem("BETRIEB")
            kopf.setFlags(Qt.ItemFlag.NoItemFlags)
            f = kopf.font()
            f.setPointSize(8)
            f.setBold(True)
            kopf.setFont(f)
            kopf.setSizeHint(QSize(0, 34))
            eintrag = QListWidgetItem("Server-Cockpit")
            eintrag.setData(Qt.ItemDataRole.UserRole, ("server", ""))
            eintrag.setSizeHint(QSize(0, 36))
            self.nav.insertItem(zeile, kopf)
            self.nav.insertItem(zeile + 1, eintrag)
            self.server_abschnitt = (kopf, eintrag)
        elif not gesehen() and da:
            if self.nav.currentItem() is self.server_abschnitt[1]:
                self.nav.setCurrentItem(self.nav_updates)
            for it in self.server_abschnitt:
                self.nav.takeItem(self.nav.row(it))
            self.server_abschnitt = None

    def server_verbunden(self, _name):
        self.server_menue()

    def server_zustand(self, text, zustand, _laufen, _alle):
        if self.stack.currentIndex() == PAGE_SERVER:
            self.header.set("▦", "Server-Cockpit", "Proxmox: Knoten, Container und VMs im Blick", text, zustand)
        if self.server_abschnitt:
            self.server_abschnitt[1].setText("Server-Cockpit" + (" ●" if zustand in ("warn", "err") else ""))

    def _add_section(self, text):
        it = QListWidgetItem(text.upper())
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        f = it.font()
        f.setPointSize(8)
        f.setBold(True)
        it.setFont(f)
        it.setSizeHint(QSize(0, 34))
        self.nav.addItem(it)

    def _add_item(self, text, data):
        it = QListWidgetItem(text)
        it.setData(Qt.ItemDataRole.UserRole, data)
        it.setSizeHint(QSize(0, 36))
        self.nav.addItem(it)
        return it

    def _row_of(self, data):
        for i in range(self.nav.count()):
            if self.nav.item(i).data(Qt.ItemDataRole.UserRole) == data:
                return i
        return 1

    # --- Fenster / Tray ---
    def bring_to_front(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):  # X schließt nur ins Systray
        if self.updates.tray.isVisible():
            event.ignore()
            self.hide()
        else:
            event.accept()

    def changeEvent(self, event):
        # Beim Zurückkehren ins Fenster den Installiert-Stand neu prüfen (z. B. nach einer Installation im Terminal)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.software.refresh_installed()
        super().changeEvent(event)

    # --- Theme ---
    def _update_theme_btn(self):
        self.header.theme_btn.setText("☀ Hell" if theme.get("dark") else "☾ Dunkel")

    def toggle_theme(self):
        cfg.setValue("theme", "light" if theme.get("dark") else "dark")
        apply_theme(self.app)
        self.updates.update_tray_badge()
        self._update_theme_btn()

    # --- Navigation ---
    def on_nav_changed(self, item, _prev):
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            return
        kind, name = item.data(Qt.ItemDataRole.UserRole)
        if kind == "serververbinden":
            # Dialog öffnen, danach zurück zur vorherigen Seite (oder ins Cockpit, wenn es geklappt hat)
            zurueck = _prev
            d = ServerDialog(self)
            d.verbunden.connect(self.server_verbunden)
            d.exec()
            if gesehen() and self.server_abschnitt:
                self.nav.setCurrentItem(self.server_abschnitt[1])
            else:
                self.nav.setCurrentItem(zurueck if zurueck is not None else self.nav_updates)
            return
        if kind == "updates":
            self.stack.setCurrentIndex(PAGE_UPDATES)
            self.show_updates_header()
        elif kind == "maintenance":
            self.maint.refresh()
            self.header.set("✚", "Wartung", "Aufräumen und Nacharbeiten nach Updates", *self.maint.hinweis)
            self.stack.setCurrentIndex(PAGE_MAINT)
        elif kind == "assistant":
            self.header.set("✦", "System-Assistent", "Gaming, Entwicklung, Server, Proxmox & Co. ankreuzen, Rechner prüfen – dann einrichten")
            self.stack.setCurrentIndex(PAGE_ASSIST)
        elif kind == "windows":
            self.header.set("⊞", "Von Windows kommend", "Was du kennst – und was du hier dafür nimmst")
            self.stack.setCurrentIndex(PAGE_WINDOWS)
        elif kind == "docker":
            self.header.set("🐳", "Docker", "Container, Images, Volumes, Netzwerke, Compose und Docker Hub", *self.docker.hinweis)
            self.docker.laden()
            self.stack.setCurrentIndex(PAGE_DOCKER)
        elif kind == "server":
            self.header.set("▦", "Server-Cockpit", "Proxmox: Knoten, Container und VMs im Blick", *self.server.hinweis)
            self.stack.setCurrentIndex(PAGE_SERVER)
        elif kind in ("overview", "advisor"):
            self.show_system_page(kind)
        else:
            self.open_software(kind, name)

    def open_software(self, kind, name):
        """Software-Seite in einer Ansicht öffnen: Kategorie (group), Sammlung (profile) oder Installiert (installed)."""
        icons = {"group": "▦", "profile": "★", "installed": "✓"}
        subtitle = {"group": "Suchen, ankreuzen, gemeinsam installieren – aus Repo, AUR und Flathub",
                    "profile": "Kuratierte Auswahl – einzeln oder komplett installieren",
                    "installed": "Alle Pakete auf diesem System"}[kind]
        titel = "Software & Pakete" if (kind == "group" and name == "Alle Kategorien") else (name or "Installierte Pakete")
        self.header.set(icons[kind], titel, subtitle)
        self.stack.setCurrentIndex(PAGE_SOFTWARE)
        self.software.show_view(kind, name)

    def docker_hinweis(self):
        if self.stack.currentIndex() == PAGE_DOCKER:
            self.header.set("🐳", "Docker", "Container, Images, Volumes, Netzwerke, Compose und Docker Hub", *self.docker.hinweis)

    def on_updates_header(self, subtitle, pill, state):
        self._upd_header = (subtitle, pill, state)
        if self.stack.currentIndex() == PAGE_UPDATES:
            self.show_updates_header()

    def show_updates_header(self):
        subtitle, pill, state = self._upd_header
        self.header.set("⟳", "Updates", subtitle, pill or None, state)

    def on_badge(self, n):
        self.nav_updates.setText("Updates  (%d)" % n if n else "Updates")

    def show_system_page(self, kind):
        if self._sysinfo is None:
            self._sysinfo = system_info.gather()
        info = self._sysinfo
        if kind == "overview":
            self.header.set("◉", "Systemübersicht", "%s · %s" % (info["distro"], info["kernel"]),
                            "Session: %s" % info["session"], "on")
            self.overview.show_info(info)
            self.stack.setCurrentIndex(PAGE_OVERVIEW)
        else:
            self.header.set("✦", "Desktop-Berater", "Welche Desktop-Umgebung passt zu dir und deinem Rechner?")
            self.advisor.show_info(info)
            self.stack.setCurrentIndex(PAGE_ADVISOR)

    # --- Befehle im eingebetteten Terminal ---
    def run_in_terminal(self, cmd, question=None, install=False, danach=None):
        """Führt einen Befehl im Pseudo-Terminal aus (Passwort- und Rückfragen funktionieren). Installationen
        warnen vorher, wenn noch Updates offen sind: auf Arch sollte man zuerst aktualisieren (keine Teil-Updates)."""
        pending = self.updates.counts.get("repo", 0)
        if install and pending:
            box = QMessageBox(self)
            box.setWindowTitle("Erst aktualisieren?")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText("Es warten %d Systemupdates.\n\nAuf Arch sollte man vor dem Installieren aktualisieren, sonst "
                        "können Teil-Updates Probleme machen." % pending)
            b_first = box.addButton("Erst aktualisieren, dann installieren", QMessageBox.ButtonRole.AcceptRole)
            b_now = box.addButton("Trotzdem installieren", QMessageBox.ButtonRole.ActionRole)
            box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_first:
                cmd = "sudo pacman -Syu && { %s ; }" % cmd
            elif clicked is not b_now:
                return
        if QMessageBox.question(self, "Ausführen", question or "Ausführen?\n\n%s" % cmd) != QMessageBox.StandardButton.Yes:
            return
        dlg = TerminalDialog(cmd, "Visual Death SysUpdate – Terminal", self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if QApplication.activeModalWidget() is not None:
            # Läuft gerade ein modaler Dialog (z. B. "Sicherheit"), würde er Tastatur und Maus des Terminals sperren
            dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        dlg.finished_cmd.connect(lambda *_: self.after_command())
        if danach:     # Es geht in einem eigenen Fenster weiter: Terminal bei Erfolg schließen
            dlg.finished_cmd.connect(lambda code, d=dlg: (QTimer.singleShot(0, d.close),
                                                         QTimer.singleShot(0, danach)) if code == 0 else None)
        elif install:
            dlg.finished_cmd.connect(lambda code, c=cmd: self.show_hints(c) if code == 0 else None)
        dlg.rerun.connect(lambda c, d=dlg: (d.close(), QTimer.singleShot(0, lambda: self.run_in_terminal(
            c, "Befehl erneut ausführen?\n\n%s" % c, danach=danach))))
        dlg.show()

    def show_hints(self, cmd):
        """Nach einer erfolgreichen Installation: Einrichtung anbieten (Dienst starten usw.), falls nötig."""
        for hint in hints.find_hints(cmd):
            box = QMessageBox(self)
            box.setWindowTitle("Noch einrichten?")
            box.setIcon(QMessageBox.Icon.Information)
            box.setText("<b>%s</b><br><br>%s<br><br><code>%s</code>" % (hint["title"], hint["text"], html.escape(hint["cmd"])))
            go = box.addButton("Jetzt einrichten", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Später", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is go:
                self.run_in_terminal(hint["cmd"], "Einrichten?\n\n%s" % hint["cmd"])
                return  # ein Terminal nach dem anderen

    def after_command(self):
        self.software.refresh_installed()
        self._sysinfo = None
        QTimer.singleShot(1500, lambda: self.updates.check_updates(True))
        if self.stack.currentIndex() == PAGE_MAINT:
            self.maint.refresh()

    def go_to(self, data):
        """Eine Seite der Seitenleiste per Daten ansteuern, z. B. ("installed", "")."""
        self.nav.setCurrentRow(self._row_of(data))

    def remove_packages(self, names, label=None):
        """Deinstallation mit Schutz und Vorschau: was würde alles entfernt, und wer braucht die Pakete noch?"""
        label = label or ", ".join(names)
        blocked = [n for n in names if backend.is_protected(n)]
        names = [n for n in names if n not in blocked]
        if not names:
            QMessageBox.warning(self, "Geschützt", "Diese Pakete sind systemkritisch und werden hier nicht entfernt:\n\n%s" % ", ".join(blocked))
            return
        ok, targets, _msg = backend.removal_preview(names)
        if not ok:
            who = ", ".join(targets[:12]) + (" …" if len(targets) > 12 else "")
            QMessageBox.warning(self, "Kann nicht entfernt werden",
                                "„%s“ wird noch gebraucht%s." % (label, (" von:\n\n" + who) if who else ""))
            return
        extra = [t for t in targets if t not in names]
        text = "„%s“ entfernen?\n\nEntfernt werden %d Pakete" % (label, len(targets))
        text += (", davon %d als nicht mehr benötigte Abhängigkeiten:\n%s" % (len(extra), ", ".join(extra[:20]) + (" …" if len(extra) > 20 else ""))
                 if extra else ".")
        if blocked:
            text += "\n\nÜbersprungen (systemkritisch, geschützt): %s" % ", ".join(blocked)
        self.run_in_terminal("sudo pacman -Rns " + " ".join(shlex.quote(n) for n in names), text)

    def maint_orphans(self):
        cmd = ('orphans=$(pacman -Qtdq); if [ -n "$orphans" ]; then echo "Verwaist:"; echo "$orphans"; '
               'sudo pacman -Rns $orphans; else echo "Keine verwaisten Pakete."; fi')
        self.run_in_terminal(cmd, "Verwaiste Pakete (nicht mehr benötigte Abhängigkeiten) suchen und entfernen?")

    def maint_cache(self):
        self.run_in_terminal("sudo pacman -Sc", "Paket-Cache nicht mehr installierter Pakete leeren?")

    def maint_cache_keep(self):
        self.run_in_terminal("sudo paccache -rk2", "Alte Paketversionen aus dem Cache entfernen (die letzten 2 bleiben)?")
