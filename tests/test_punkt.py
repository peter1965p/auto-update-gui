"""PunktBadge: runder Schritt-Punkt mit Animation (läuft ohne Fenster, offscreen)."""
import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))
from PyQt6.QtWidgets import QApplication  # noqa: E402
from softcenter import common  # noqa: E402
from softcenter.common import PunktBadge, set_state  # noqa: E402

APP = QApplication.instance() or QApplication([])
common.theme.update({"accent": "#f5a623", "ok": "#2ecc71", "err": "#ff3b30",
                     "hover": "#2a3040", "border": "#323949", "muted": "#8a93a6"})


def farbe_mitte(punkt):
    """Fläche des Kreises, etwas neben dem Zeichen in der Mitte."""
    bild = punkt.grab().toImage()
    return bild.pixelColor(bild.width() // 2 + 9, bild.height() // 2).name()


class PunktTest(unittest.TestCase):
    def neu(self, **kw):
        p = PunktBadge("1", **kw)
        p.show()
        self.addCleanup(p.close)
        return p

    def test_zustaende_haben_die_richtigen_farben(self):
        p = self.neu()
        set_state(p, "done"); p._effekt = None
        self.assertEqual(farbe_mitte(p), "#2ecc71")
        set_state(p, "failed"); p._effekt = None
        self.assertEqual(farbe_mitte(p), "#ff3b30")
        set_state(p, "idle")
        self.assertEqual(farbe_mitte(p), "#2a3040")

    def test_aktiv_ist_orange_mit_weissem_punkt(self):
        p = self.neu()
        set_state(p, "active")
        bild = p.grab().toImage()
        mitte = bild.pixelColor(bild.width() // 2, bild.height() // 2)
        rand = bild.pixelColor(bild.width() // 2 + 10, bild.height() // 2)
        self.assertGreater(mitte.red() + mitte.green() + mitte.blue(), 600)     # weißer Punkt
        self.assertEqual(rand.name(), "#f5a623")                                  # orange Fläche

    def test_zeitgeber_laeuft_nur_solange_aktiv(self):
        p = self.neu()
        self.assertFalse(p._timer.isActive())
        set_state(p, "active")
        self.assertTrue(p._timer.isActive())
        set_state(p, "idle")
        self.assertFalse(p._timer.isActive())

    def test_zeitgeber_steht_still_wenn_unsichtbar(self):
        p = self.neu()
        set_state(p, "active")
        p.hide()
        self.assertFalse(p._timer.isActive())
        p.show()
        self.assertTrue(p._timer.isActive())

    def test_effekt_nur_beim_wechsel_von_aktiv(self):
        p = self.neu()
        set_state(p, "done")                     # z. B. Fenster geöffnet, Lauf war schon fertig
        self.assertIsNone(p._effekt)
        p2 = self.neu()
        set_state(p2, "active")
        set_state(p2, "done")
        self.assertEqual(p2._effekt[1], "done")
        p3 = self.neu()
        set_state(p3, "active")
        set_state(p3, "failed")
        self.assertEqual(p3._effekt[1], "failed")

    def test_gleicher_zustand_startet_nichts_neu(self):
        """Das Fenster setzt alle 2 Sekunden denselben Zustand erneut: das darf den Effekt nicht neu starten."""
        p = self.neu()
        set_state(p, "active")
        set_state(p, "done")
        start = p._effekt[0]
        time.sleep(0.02)
        set_state(p, "done")
        self.assertEqual(p._effekt[0], start)

    def test_effekt_endet_und_zeitgeber_stoppt(self):
        p = self.neu()
        set_state(p, "active")
        set_state(p, "done")
        p._effekt = (time.monotonic() - 5, "done")
        p.grab()
        self.assertIsNone(p._effekt)
        self.assertFalse(p._timer.isActive())
        self.assertEqual(farbe_mitte(p), "#2ecc71")

    def test_text_wird_uebernommen(self):
        p = self.neu()
        p.setText("✓")
        self.assertEqual(p.text(), "✓")

    def test_ist_rund(self):
        """Die Ecken der Fläche bleiben leer, nur der Kreis ist gefüllt."""
        p = self.neu()
        set_state(p, "active")
        bild = p.grab().toImage()
        ecke = bild.pixelColor(1, 1)
        self.assertNotEqual(ecke.name(), "#f5a623")


if __name__ == "__main__":
    unittest.main()
