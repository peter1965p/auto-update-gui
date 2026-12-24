"""Visual-Death-Programme werden nur auf Visual Death OS mitaktualisiert, sonst macht SysUpdate nur das System."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))
from softcenter import updates  # noqa: E402

DATEIEN = Path(__file__).resolve().parent.parent / "files"


def os_release(inhalt: str) -> str:
    f = tempfile.NamedTemporaryFile("w", delete=False, suffix=".os-release")
    f.write(inhalt)
    f.close()
    return f.name


class ErkennungTest(unittest.TestCase):
    def test_visual_death_os_wird_erkannt(self):
        self.assertTrue(updates.ist_visual_death_os(os_release('NAME="Visual Death OS"\nID=visualdeath\nID_LIKE=arch\n')))

    def test_andere_systeme_nicht(self):
        for text in ('NAME="Arch Linux"\nID=arch\n', 'NAME="CachyOS Linux"\nID=cachyos\nID_LIKE="arch"\n',
                     'NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\n', 'NAME="Fedora"\nID=fedora\n'):
            self.assertFalse(updates.ist_visual_death_os(os_release(text)), text)

    def test_fehlende_datei_gilt_als_fremdes_system(self):
        self.assertFalse(updates.ist_visual_death_os("/gibt/es/nicht"))


class LaufTest(unittest.TestCase):
    def test_programmschritt_steht_im_ablauf_nur_auf_visual_death_os(self):
        schluessel = [s[0] for s in updates.STEPS]
        self.assertEqual("lab" in schluessel, updates.VD_OS and (os.path.exists(updates.LAB_TOOL) or os.path.exists(updates.VD_TOOL)))
        self.assertTrue({"snapshot", "pacman", "aur"} <= set(schluessel))   # das System-Update bleibt überall

    def test_lauf_ruft_die_programmaktualisierung_nur_auf_wenn_das_werkzeug_da_ist(self):
        s = (DATEIEN / "auto-update-run").read_text()
        self.assertRegex(s, r'if \[ -x /usr/local/bin/itlab-aktualisieren \] \|\| \[ -x /usr/local/bin/itlab-programme-aktualisieren \]')
        self.assertIn('if [ -x /usr/local/bin/itlab-programme-aktualisieren ]; then', s)
        # Reihenfolge: erst pacman, dann AUR, ganz zum Schluss die Visual-Death-Programme
        self.assertLess(s.index("phase pacman"), s.index("phase aur"))
        self.assertLess(s.index("phase aur"), s.index("phase lab"))
        self.assertLess(s.index("phase lab"), s.index("phase done"))

    def test_ablaufanzeige_hat_dieselbe_reihenfolge(self):
        self.assertEqual([k for k, _, _ in updates.STEPS], [k for k in ("snapshot", "pacman", "aur", "lab") if k in [s[0] for s in updates.STEPS]])

    def test_phase_hat_einen_lesbaren_titel(self):
        self.assertEqual(updates.PHASE_TITLES["lab"], "Visual-Death-Programme aktualisieren")


if __name__ == "__main__":
    unittest.main()


class BalkenTest(unittest.TestCase):
    def test_unbestimmter_balken_pendelt_nicht(self):
        quelle = (DATEIEN / "softcenter" / "cockpit.py").read_text(encoding="utf-8")
        self.assertNotIn("abs(2 * ph - 1)", quelle)       # kein Hin und Her mehr
        self.assertIn("x = -breite + ph * (w + breite)", quelle)

    def test_aur_gesamtzahl_faellt_auf_die_vorab_gepruefte_zurueck(self):
        quelle = (DATEIEN / "softcenter" / "updates.py").read_text(encoding="utf-8")
        self.assertIn('total = len(c.rows) or self.counts.get("aur", 0)', quelle)
