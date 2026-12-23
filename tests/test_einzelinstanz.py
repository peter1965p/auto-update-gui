"""Einzelinstanz: ein zweiter Start meldet sich bei der laufenden und legt kein zweites Tray-Symbol an."""
import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))
from PyQt6.QtWidgets import QApplication  # noqa: E402
from softcenter import einzelinstanz as e  # noqa: E402

APP = QApplication.instance() or QApplication([])
NAME = f"vd-test-{os.getpid()}"


def pumpen(bis, sek=3.0):
    ende = time.time() + sek
    while time.time() < ende and not bis():
        APP.processEvents()
        time.sleep(0.01)


class EinzelinstanzTest(unittest.TestCase):
    def test_niemand_laeuft(self):
        self.assertFalse(e.an_laufende(b"show", name=NAME + "-leer", warten_ms=200))

    def test_zweiter_start_meldet_sich(self):
        erhalten = []
        self.wache = wache = e.Wache(erhalten.append, name=NAME)
        self.addCleanup(wache.server.close)
        self.assertTrue(wache.ok)
        self.assertTrue(e.an_laufende(b"show", name=NAME))
        pumpen(lambda: erhalten)
        self.assertEqual(erhalten, [b"show"])

    def test_tray_start_meldet_still(self):
        erhalten = []
        self.wache = wache = e.Wache(erhalten.append, name=NAME + "-b")
        self.addCleanup(wache.server.close)
        e.an_laufende(b"still", name=NAME + "-b")
        pumpen(lambda: erhalten)
        self.assertEqual(erhalten, [b"still"])

    def test_nach_beenden_wieder_frei(self):
        w = e.Wache(lambda b: None, name=NAME + "-c")
        w.server.close()
        self.assertFalse(e.an_laufende(b"show", name=NAME + "-c", warten_ms=200))
        self.w2 = e.Wache(lambda b: None, name=NAME + "-c")   # Rest einer Instanz stört den Neustart nicht
        self.addCleanup(self.w2.server.close)
        self.assertTrue(self.w2.ok)


class FensterNameTest(unittest.TestCase):
    def test_app_meldet_sich_als_auto_update_gui(self):
        """Das Fenster trägt den Namen des Startereintrags, sonst findet KDE Symbol und Starter nicht (Titel „python3“)."""
        from softcenter.app import create
        app, win = create(["x"])
        self.addCleanup(win.close)
        self.assertEqual(app.desktopFileName(), "auto-update-gui")


if __name__ == "__main__":
    unittest.main()
