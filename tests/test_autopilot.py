"""Sicherheits-Autopilot ohne KI, Netz und System: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))

from softcenter import ai, autopilot, repair  # noqa: E402


def item(name, fix="", cves=("CVE-2025-1111",)):
    return dict(name=name, sev="high", fix=fix, cves=list(cves), type="")


class Autopilot(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.state, self.closed = self.d / "ap.json", self.d / "closed.json"
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))
        p = mock.patch.object(repair, "installed_version", return_value="1.0-1")
        p.start()
        self.addCleanup(p.stop)

    def lauf(self, items, fake, **kw):
        return autopilot.run(items, [], state=self.state, closed=self.closed, anbieter="claude", run_repair=fake, **kw)

    def test_kandidaten_nur_offen_ohne_fix_und_reparierbar(self):
        c = autopilot.candidates([item("exim"), item("wget", fix="1.2"), item("pam"), item("openssl"), item("libxml2")], state=self.state)
        self.assertEqual(c, ["exim", "libxml2"])

    def test_ohne_ki_passiert_nichts(self):
        with mock.patch.object(ai, "waehle", return_value=None):
            sm = autopilot.run([item("exim")], [], state=self.state, run_repair=lambda *a, **k: 1 / 0)
        self.assertTrue(sm["keine_ki"])

    def test_belegt_geschlossen_wird_vermerkt_und_nicht_mehr_geprueft(self):
        def fake(pkg, *a, **k):
            raise repair.KeinFix("zu", cves=["CVE-2025-1111"], version="1.0-1", ki="K", geschlossen=["CVE-2025-1111"], evidence="zeile")
        sm = self.lauf([item("exim")], fake)
        self.assertEqual(sm["geschlossen"], ["exim"])
        o, shut = repair.split_closed([item("exim")], closed=self.closed, installed=lambda n: "1.0-1")
        self.assertEqual((o, len(shut)), ([], 1))

    def test_teilweise_belegt_bleibt_offen_und_wartet(self):
        def fake(pkg, *a, **k):
            raise repair.KeinFix("teils", cves=["CVE-2025-1111", "CVE-2025-2222"], version="1.0-1", geschlossen=["CVE-2025-1111"])
        sm = self.lauf([item("exim", cves=("CVE-2025-1111", "CVE-2025-2222"))], fake)
        self.assertEqual((sm["geschlossen"], sm["unklar"]), ([], ["exim"]))
        self.assertEqual(autopilot.candidates([item("exim")], state=self.state), [])          # Wartezeit
        spaeter = autopilot.candidates([item("exim")], state=self.state, now=__import__("time").time() + 8 * 86400)
        self.assertEqual(spaeter, ["exim"])

    def test_gebautes_paket_ist_bereit_bis_installiert(self):
        pk = self.d / "exim.pkg.tar.zst"
        pk.write_text("x")
        sm = self.lauf([item("exim")], lambda *a, **k: dict(version="1.0-1", pkgfile=pk, diff="--- a\n+++ b\n", source="KI-Patch", ki="K"))
        self.assertEqual(sm["bereit"], ["exim"])
        self.assertEqual(list(autopilot.ready(state=self.state)), ["exim"])
        self.assertEqual(autopilot.candidates([item("exim")], state=self.state), [])
        self.assertIn("Freigabe", autopilot.summary_text(sm))
        autopilot.forget("exim", state=self.state)
        self.assertEqual(autopilot.ready(state=self.state), {})

    def test_bereit_verfaellt_bei_neuer_version_oder_fehlender_datei(self):
        pk = self.d / "e.pkg"
        pk.write_text("x")
        self.lauf([item("exim")], lambda *a, **k: dict(version="1.0-1", pkgfile=pk, diff="d", source="s", ki=""))
        self.assertEqual(autopilot.ready(state=self.state, installed=lambda n: "1.1-1"), {})
        pk.unlink()
        self.assertEqual(autopilot.ready(state=self.state), {})

    def test_hoechstens_zwei_pakete_pro_lauf(self):
        gesehen = []

        def fake(pkg, *a, **k):
            gesehen.append(pkg)
            raise repair.KeinFix("unklar", cves=["CVE-2025-1111"], version="1.0-1")
        self.lauf([item("a1"), item("b1"), item("c1")], fake)
        self.assertEqual(gesehen, ["a1", "b1"])

    def test_ki_fehler_beendet_den_lauf_andere_fehler_nicht(self):
        gesehen = []

        def fake(pkg, *a, **k):
            gesehen.append(pkg)
            raise ai.KiFehler("Kontingent leer")
        sm = self.lauf([item("a1"), item("b1")], fake)
        self.assertEqual((gesehen, sm["fehler"]), (["a1"], ["a1"]))
        gesehen.clear()

        def fake2(pkg, *a, **k):
            gesehen.append(pkg)
            raise repair.Fehler("Bauabhängigkeit fehlt")
        autopilot.forget("a1", state=self.state)
        self.lauf([item("c1"), item("d1")], fake2)
        self.assertEqual(gesehen, ["c1", "d1"])

    def test_unerwarteter_fehler_stuerzt_nicht_ab(self):
        sm = self.lauf([item("exim")], lambda *a, **k: 1 / 0)
        self.assertEqual(sm["fehler"], ["exim"])

    def test_abbruch_stoppt_vor_dem_naechsten_paket(self):
        sm = self.lauf([item("exim")], lambda *a, **k: 1 / 0, abbruch=lambda: True)
        self.assertEqual(sm["fehler"], [])


if __name__ == "__main__":
    unittest.main()
