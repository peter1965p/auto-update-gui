"""Fortschrittsleiste: Farben je Phase (grün 3 % nach dem Snapshot, orange beim Laden, violett bei AUR, am Ende ganz grün)."""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))
from PyQt6.QtWidgets import QApplication  # noqa: E402
from softcenter import common, updates  # noqa: E402
from softcenter.cockpit import FortschrittsBalken  # noqa: E402

APP = QApplication.instance() or QApplication([])
common.theme.update({"ok": "#2ecc71", "warn": "#f5a623", "err": "#e5534b", "accent": "#4682B4", "muted": "#8a93a6"})


def balken(modus, farbe=None, wert=None):
    b = FortschrittsBalken()
    b.resize(400, 18)
    b.set_mode(modus)
    b.setRange(0, 1000)
    b.setValue(wert if wert is not None else 0)
    b.shown = (wert or 0) / 1000
    b.set_farbe(farbe)
    return b


def pixel(b, x_anteil):
    bild = b.grab().toImage()
    return bild.pixelColor(int((b.width() - b.TEXT_BREITE) * x_anteil), bild.height() // 2).name()


class BalkenFarben(unittest.TestCase):
    def test_nach_snapshot_gruen_bei_3_prozent(self):
        b = balken("run", common.theme["ok"], updates.BASIS)
        self.assertEqual(updates.BASIS, 30)
        self.assertEqual(pixel(b, .01), "#2ecc71")
        self.assertNotEqual(pixel(b, .5), "#2ecc71")        # der Rest der Spur bleibt leer

    def test_laden_orange_und_aur_violett(self):
        self.assertEqual(pixel(balken("run", common.theme["warn"], 500), .25), "#f5a623")
        self.assertEqual(pixel(balken("run", updates.AUR_VIOLETT, 500), .25), updates.AUR_VIOLETT)

    def test_fertig_ganz_gruen(self):
        b = balken("clear")
        for x in (.02, .5, .98):
            self.assertEqual(pixel(b, x), "#2ecc71")

    def test_aur_farbe_wie_im_live_log(self):
        self.assertEqual(updates.AUR_VIOLETT, "#b57bee")


if __name__ == "__main__":
    unittest.main()
