"""Sicherheitsanzeige und Entwicklungsstände, ohne Eingriff ins System: python3 -m unittest discover -s tests"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))

from softcenter import security, updates  # noqa: E402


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

    def test_aufklappen_nur_wenn_es_mehr_gibt(self):
        self.assertTrue(updates.audit_collapsible(ITEMS))
        self.assertFalse(updates.audit_collapsible(ITEMS[:3]))
        self.assertFalse(updates.audit_collapsible([]))

    def test_mit_fix_zeigt_nur_die_mit_fix(self):
        items = [item("a", fix="1.0"), item("b")]
        t = updates.audit_text(items)
        self.assertIn("a · mittel · Fix 1.0", t)
        self.assertNotIn("b · mittel", t)


class Entwicklungsstand(unittest.TestCase):
    AUR = {"results": [
        {"Name": "exim-git", "Version": "r100-1", "Maintainer": "someone", "NumVotes": 3, "LastModified": 1700000000, "OutOfDate": None},
        {"Name": "nginx-git", "Version": "r5-1", "Maintainer": None, "NumVotes": 0, "LastModified": 0, "OutOfDate": 1700000000},
        {"Name": "böse; rm -rf ~-git", "Version": "1"},
        {"Name": "kein-suffix", "Version": "1"}]}

    def test_antwort_wird_gelesen_und_unsaubere_namen_fliegen_raus(self):
        d = security.parse_aur_dev(self.AUR)
        self.assertEqual(sorted(d), ["exim", "nginx"])
        self.assertEqual(d["exim"]["pkg"], "exim-git")
        self.assertEqual(d["nginx"]["maintainer"], "verwaist")
        self.assertTrue(d["nginx"]["outdated"])
        self.assertEqual(security.parse_aur_dev(None), {})

    def test_nur_ungeschuetzte_ungebrauchte_ohne_fix_kommen_in_frage(self):
        a = [assessment("exim"), assessment("pam", protected=True), assessment("libxml2", needed=92),
             assessment("openvpn", fix="2.7")]
        self.assertEqual(security.dev_candidates(a), ["exim"])

    def test_laufender_oder_eingeschalteter_dienst_schliesst_es_aus(self):
        aktiv = [dict(unit="postgresql.service", active="active", enabled="disabled")]
        an = [dict(unit="x.service", active="inactive", enabled="enabled")]
        aus = [dict(unit="y.service", active="inactive", enabled="disabled")]
        a = [assessment("postgresql", services=aktiv), assessment("x", services=an), assessment("y", services=aus)]
        self.assertEqual(security.dev_candidates(a), ["y"])

    def test_veralteter_entwicklungsstand_wird_benannt(self):
        alt = security.dev_detail("wget", dict(pkg="wget-git", maintainer="m", votes=1, modified=1636934400, outdated=False))
        neu = security.dev_detail("wget", dict(pkg="wget-git", maintainer="m", votes=1, modified=int(security.time.time()), outdated=False))
        self.assertIn("seit über einem Jahr nicht mehr angefasst", alt)
        self.assertNotIn("seit über einem Jahr", neu)

    def test_angebot_ist_nie_vorangekreuzt(self):
        dev = security.parse_aur_dev(self.AUR)
        with mock.patch.object(security.shutil, "which", return_value="/usr/bin/paru"):
            actions, _ = security.build_plan([], [assessment("exim")], dev)
        x = next(a for a in actions if a["kind"] == "dev")
        self.assertFalse(x["checked"])
        self.assertNotIn("blocked", x)
        self.assertIn("exim-git", x["title"])
        self.assertIn("fremder Code", x["detail"])

    def test_ohne_paru_ist_es_gesperrt(self):
        dev = security.parse_aur_dev(self.AUR)
        with mock.patch.object(security.shutil, "which", return_value=None):
            actions, _ = security.build_plan([], [assessment("exim")], dev)
        self.assertEqual(next(a for a in actions if a["kind"] == "dev")["blocked"], "paru ist nicht installiert")

    def test_ohne_aur_antwort_wird_nichts_angeboten(self):
        actions, _ = security.build_plan([], [assessment("exim")], None)
        self.assertFalse([a for a in actions if a["kind"] == "dev"])

    def test_befehl_und_vorrang_vor_dem_entfernen(self):
        actions = [dict(key="remove:exim", kind="remove", pkg="exim", checked=True),
                   dict(key="dev:exim", kind="dev", pkg="exim", checked=False),
                   dict(key="remove:wget", kind="remove", pkg="wget", checked=True)]
        self.assertEqual(security.plan_command(actions, {"remove:exim", "remove:wget"}), "sudo pacman -Rns exim wget")
        self.assertEqual(security.plan_command(actions, {"dev:exim"}), "paru -S exim-git")
        # beides für dasselbe Paket: der Entwicklungsstand ersetzt es, entfernt wird nur der Rest
        self.assertEqual(security.plan_command(actions, {"remove:exim", "dev:exim", "remove:wget"}),
                         "sudo pacman -Rns wget && paru -S exim-git")

    def test_gesperrtes_wird_nie_ausgefuehrt(self):
        actions = [dict(key="dev:exim", kind="dev", pkg="exim", checked=False, blocked="paru ist nicht installiert")]
        self.assertEqual(security.plan_command(actions, {"dev:exim"}), "")

    def test_unsauberer_name_kommt_nicht_in_den_befehl(self):
        actions = [dict(key="dev:x", kind="dev", pkg="x; rm -rf ~", checked=False)]
        self.assertEqual(security.plan_command(actions, {"dev:x"}), "")


if __name__ == "__main__":
    unittest.main()
