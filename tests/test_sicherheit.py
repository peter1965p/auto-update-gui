"""Sicherheitsanzeige und Beheben-Plan, ohne Eingriff ins System: python3 -m unittest discover -s tests"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))

from softcenter import common, security, updates  # noqa: E402


def item(name, sev="medium", fix=""):
    return dict(name=name, sev=sev, fix=fix, cves=["CVE-2026-0001"], type="")


def assessment(name, fix="", protected=False, needed=0, actions=None, services=None):
    return dict(item=item(name, fix=fix), protected=protected, needed=needed, actions=actions or [], services=services or [])


ITEMS = [item("exim", "high"), item("pam", "high"), item("libxml2", "high")] + [item("p%02d" % i) for i in range(17)]


class AuditText(unittest.TestCase):
    def test_zugeklappt_zeigt_drei_und_zaehlt_den_rest(self):
        t = updates.audit_text(ITEMS)
        self.assertIn("20 Pakete mit bekannten Lücken", t)
        self.assertIn("… und 17 weitere", t)
        self.assertEqual(sum(1 for z in t.splitlines() if "· kein Fix" in z), 3)

    def test_aufgeklappt_zeigt_alle_ohne_rest(self):
        t = updates.audit_text(ITEMS, expanded=True)
        self.assertNotIn("weitere", t)
        self.assertEqual(sum(1 for z in t.splitlines() if "· kein Fix" in z), 20)

    def test_text_behauptet_nicht_mehr_man_koenne_nichts_tun(self):
        self.assertNotIn("nichts tun", updates.audit_text(ITEMS))
        self.assertIn("Details & Beheben", updates.audit_text(ITEMS))

    def test_geschlossene_stehen_gruen_darunter_nicht_als_luecke(self):
        shut = [dict(item=item("exim", "high"), info={})]
        self.assertIn("1 Paket geprüft und sicher", updates.closed_text(shut))
        self.assertIn("exim", updates.closed_text(shut))
        self.assertEqual(updates.closed_text([]), "")
        t = updates.audit_text([item("nginx")])
        self.assertIn("1 Paket mit bekannten Lücken", t)
        self.assertNotIn("exim", t)

    def test_bereite_fixes_werden_gemeldet(self):
        self.assertEqual(updates.ready_text({}), "")
        t = updates.ready_text({"libxml2": {}, "nginx": {}})
        self.assertIn("2 Fixes", t)
        self.assertIn("Freigabe", t)

    def test_aufklappen_nur_wenn_es_mehr_gibt(self):
        self.assertTrue(updates.audit_collapsible(ITEMS))
        self.assertFalse(updates.audit_collapsible(ITEMS[:3]))
        self.assertFalse(updates.audit_collapsible([]))

    def test_mit_fix_zeigt_nur_die_mit_fix(self):
        items = [item("a", fix="1.0"), item("b")]
        t = updates.audit_text(items)
        self.assertIn("a · mittel · Fix 1.0", t)
        self.assertNotIn("b · mittel", t)


class Beheben(unittest.TestCase):
    def test_entfernen_ist_nie_vorangekreuzt(self):
        for info in (dict(explicit=True, optional=[], required=[]), dict(explicit=False, optional=[], required=[])):
            with mock.patch.object(security, "pkg_info", return_value=info), mock.patch.object(security, "pkg_services", return_value=[]), \
                    mock.patch.object(security, "exposure", return_value=([], [])), mock.patch.object(security.backend, "is_protected", return_value=False):
                a = security.assess(item("wget"))
            self.assertTrue(a["actions"])
            self.assertFalse(any(x["checked"] for x in a["actions"]))

    def test_befehl_zum_entfernen(self):
        actions = [dict(key="remove:exim", kind="remove", pkg="exim"), dict(key="remove:wget", kind="remove", pkg="wget")]
        self.assertEqual(security.plan_command(actions, {"remove:exim", "remove:wget"}), "sudo pacman -Rns exim wget")

    def test_gesperrtes_wird_nie_ausgefuehrt(self):
        actions = [dict(key="remove:exim", kind="remove", pkg="exim", blocked="wird gebraucht")]
        self.assertEqual(security.plan_command(actions, {"remove:exim"}), "")

    def test_unsauberer_name_kommt_nicht_in_den_befehl(self):
        actions = [dict(key="remove:x", kind="remove", pkg="x; rm -rf ~")]
        self.assertEqual(security.plan_command(actions, {"remove:x"}), "")


class Neustart(unittest.TestCase):
    def test_version_auf_der_platte_wird_gelesen(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write('x = 1\nVERSION = "5.4.0"\n')
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(common.disk_version(f.name), "5.4.0")
        self.assertGreater(common.vtuple(common.disk_version(f.name)), common.vtuple("5.3.1"))
        self.assertIsNone(common.disk_version("/nicht/da.py"))
        self.assertEqual(common.disk_version(), common.VERSION)        # die laufende Datei stimmt mit sich selbst überein


if __name__ == "__main__":
    unittest.main()
