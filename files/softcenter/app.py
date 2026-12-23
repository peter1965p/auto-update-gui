"""Einstiegspunkt: QApplication, Theme und Hauptfenster."""
import sys

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication

from . import common, einzelinstanz
from .common import apply_theme
from .window import MainWindow


def create(argv=None):
    """Baut App und Fenster, ohne die Ereignisschleife zu starten (auch für Tests)."""
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    app.setDesktopFileName("auto-update-gui")   # sonst meldet sich das Fenster als „python3“ und KDE findet Symbol und Starter nicht
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    common.ORIG_PAL = QPalette(app.palette())
    apply_theme(app)
    return app, MainWindow(app)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    # Läuft SysUpdate schon (Tray), wird nur dessen Fenster gezeigt, kein zweites Tray-Symbol angelegt.
    sichtbar = "--tray" not in argv and "--no-show" not in argv
    if einzelinstanz.an_laufende(b"show" if sichtbar else b"still"):
        return 0
    app, win = create(argv)
    wache = einzelinstanz.Wache(lambda b: win.updates.show_window() if b == b"show" else None, parent=win)
    win._wache = wache
    if sichtbar:
        win.show()
    return app.exec()
