"""Visual-Death-Programme werden nur auf Visual Death OS mitaktualisiert, sonst macht SysUpdate nur das System."""
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace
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
        self.assertIn('total = len(c.rows) or aur_plan_anzahl(r) or self.counts.get("aur", 0)', quelle)


class AurAnzeigeTest(unittest.TestCase):
    GIB = 1024 ** 3

    def test_download_mit_paket_prozent_groesse_tempo_und_restzeit(self):
        text, anteil = updates.aur_live_text([], 4, ("android-studio", "x.tar.gz", 790 * 1024 ** 2), 1.5 * 1024 ** 2, 1580 * 1024 ** 2)
        self.assertIn("android-studio: lädt Quellen 50\u00a0%", text)
        self.assertIn("von 1,54 GiB", text)
        self.assertIn("1,5 MiB/s", text)
        self.assertIn("noch ca.", text)
        self.assertIn("0 von 4 gebaut", text)
        self.assertAlmostEqual(anteil, 0.5, places=2)

    def test_ohne_bekannte_gesamtgroesse_kein_prozent_und_kein_balkenwert(self):
        text, anteil = updates.aur_live_text([], 4, ("zapzap", "z.tar.gz", 10 * 1024 ** 2), 0, None)
        self.assertIn("zapzap: lädt Quellen 10,0 MiB", text)
        self.assertNotIn("%", text)
        self.assertIsNone(anteil)      # der Balken läuft dann gleichmäßig, ohne Wert

    def test_beim_bauen_steht_das_paket_da(self):
        text, anteil = updates.aur_live_text(["android-studio"], 4, None, 0, None, "zapzap")
        self.assertIn("zapzap: baut das Paket", text)
        self.assertIn("1 von 4 gebaut", text)
        self.assertIn("fertig: android-studio", text)
        self.assertIsNone(anteil)

    def test_gesamtgroesse_wird_nur_einmal_im_hintergrund_geholt(self):
        import time as t
        updates._QUELLEN.clear()
        aufrufe = []
        self.assertIsNone(updates.quell_groesse("a.tar.gz", url_von=lambda n: "https://x/a", holen=lambda u: aufrufe.append(u) or 1000))
        for _ in range(100):
            if updates._QUELLEN.get("a.tar.gz") == 1000: break
            t.sleep(0.01)
        self.assertEqual(updates.quell_groesse("a.tar.gz", url_von=lambda n: None), 1000)
        self.assertEqual(aufrufe, ["https://x/a"])
        updates._QUELLEN.clear()


class AbschnittsBalkenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])      # bleibt für die ganze Klasse bestehen (cfg hängt daran)
        from softcenter import common
        if common.ORIG_PAL is None: common.ORIG_PAL = cls.app.palette()
        common.apply_theme(cls.app)       # das Farbschema muss geladen sein, sonst bricht das Zeichnen ab

    def setUp(self):
        from softcenter.cockpit import FortschrittsBalken
        self.bar = FortschrittsBalken()

    def test_jeder_schritt_hat_seine_farbe(self):
        self.assertEqual(updates.SEG_FARBEN["snapshot"], "#2ecc71")       # grün
        self.assertEqual(len(set(updates.SEG_FARBEN.values())), 4)        # vier verschiedene Farben

    def test_abschnitte_werden_gemerkt_und_gezaehlt(self):
        self.bar.set_mode("run")
        self.bar.set_segmente(["#1", "#2", "#3", "#4"], [1.0, 1.0, 0.5, 0.0], 2, False)
        for _ in range(80): self.bar._tick()
        self.assertAlmostEqual(sum(self.bar.seg_gezeigt) / 4, 0.625, places=2)    # 62 %: zwei volle, ein halber von vier

    def test_ohne_abschnitte_bleibt_der_einfache_balken(self):
        self.bar.set_segmente([], [])
        self.assertEqual(self.bar.seg_farben, [])

    def test_am_ende_zeigt_jeder_abschnitt_seine_farbe(self):
        from PyQt6.QtGui import QColor
        self.bar.resize(600, 18); self.bar.set_mode("clear")
        self.bar.set_segmente(["#ff0000", "#00ff00", "#0000ff", "#ffff00"], [1.0] * 4, -1, False)
        bild = self.bar.grab().toImage()
        farben = {QColor(bild.pixel(x, 9)).name() for x in (40, 190, 340, 480)}
        self.assertEqual(len(farben), 4)


class AurCacheTest(unittest.TestCase):
    """Das Lauf-Skript räumt den paru-Cache selbst auf: Reste weg, PKGBUILD und Git-Stand bleiben."""

    def funktion(self):
        import re
        quelle = (DATEIEN / "auto-update-run").read_text(encoding="utf-8")
        m = re.search(r"^aur_cache_aufraeumen\(\) \{.*?^\}", quelle, re.S | re.M)
        self.assertIsNotNone(m)
        return m.group(0)

    def test_raeumt_reste_auf_und_laesst_pkgbuild_stehen(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            klon = Path(d) / "clone" / "android-studio"
            klon.mkdir(parents=True)
            git = lambda *a: subprocess.run(["git", "-C", str(klon), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
            subprocess.run(["git", "init", "-q", str(klon)], check=True)
            (klon / "PKGBUILD").write_text("pkgname=android-studio\n")
            git("add", "."); git("commit", "-q", "-m", "x")
            (klon / "alt.tar.gz").write_bytes(b"0" * 3 * 1024 * 1024)
            (klon / "src").mkdir(); (klon / "src" / "x").write_text("1")
            (klon / "android-studio-1-1-x86_64.pkg.tar.zst").write_bytes(b"1" * 1024 * 1024)
            r = subprocess.run(["bash", "-c", self.funktion() + f'\naur_cache_aufraeumen "{Path(d) / "clone"}"'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("AUR-Cache aufgeräumt", r.stdout)
            self.assertTrue((klon / "PKGBUILD").exists() and (klon / ".git").exists())
            self.assertFalse((klon / "alt.tar.gz").exists() or (klon / "src").exists())
            self.assertFalse(list(klon.glob("*.pkg.tar.zst")))

    def test_ohne_cache_ordner_passiert_nichts(self):
        import subprocess
        r = subprocess.run(["bash", "-c", self.funktion() + '\naur_cache_aufraeumen /gibt/es/nicht'], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_aufraeumen_laeuft_nach_dem_aur_update_als_aur_benutzer(self):
        s = (DATEIEN / "auto-update-run").read_text(encoding="utf-8")
        self.assertLess(s.index("paru -Sua"), s.index("aur_cache_aufraeumen '$AUR_HOME"))
        self.assertIn('runuser -u "$AUR_USER" -- bash -c "$(declare -f aur_cache_aufraeumen)', s)


class AurPlanTest(unittest.TestCase):
    def test_paketzahl_kommt_aus_den_herunterladen_zeilen(self):
        zeilen = [("t", "aur", " (1/4) Herunterladen: android-studio-2026.2.3.7-1"), ("t", "aur", " (3/4) Herunterladen: angular-cli-22.3.2-1"),
                  ("t", "pacman", " (9/9) Herunterladen: nichts-mit-aur"), ("t", "aur", " Erstelle Paket: x")]
        r = SimpleNamespace(raw=zeilen)
        self.assertEqual(updates.aur_plan_anzahl(r), 4)

    def test_ohne_zeilen_unbekannt(self):
        self.assertEqual(updates.aur_plan_anzahl(SimpleNamespace(raw=[])), 0)


class VdFehlertextTest(unittest.TestCase):
    def test_roher_fehler_wird_verstaendlich(self):
        self.assertIn("zu viele Anfragen", updates.vd_fehlertext("Fehler: HTTP Error 403: rate limit exceeded"))
        self.assertEqual(updates.vd_fehlertext("Fehler: <urlopen error timed out>"), "Nicht erreichbar")
        self.assertIn("Eigene Änderungen", updates.vd_fehlertext("Fehler: eigene Änderungen im Ordner – nichts verändert"))
        self.assertTrue(updates.vd_fehlertext("Fehler: irgendwas anderes").startswith("Fehler"))


class FesteHoeheTest(unittest.TestCase):
    """Die Ablauf-Karte wackelt nicht: Kacheln haben eine feste Höhe, die Live-Zeile behält ihren Platz."""

    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        from softcenter import common
        if common.ORIG_PAL is None: common.ORIG_PAL = cls.app.palette()
        common.apply_theme(cls.app)

    def test_kachel_mit_langem_detailtext_ist_nicht_hoeher_als_reserviert(self):
        reserve = updates.StepRow.reserve_hoehe_cached()
        zeile = updates.StepRow(3, "AUR-Pakete aktualisieren", "")
        zeile.resize(380, 400)
        zeile.set("active", "Läuft · 16 Min 22 s", " ".join(["seit 09:36:23 · android-studio: lädt Quellen 90 % · 1,44 GiB von 1,58 GiB"] * 6))
        zeile.ensurePolished()
        self.assertLessEqual(zeile.detail.maximumHeight(), 3 * zeile.detail.fontMetrics().lineSpacing() + 2)
        self.assertGreater(reserve, 60)

    def test_quelltext_reserviert_platz_fuer_ablauf_und_live_zeile(self):
        q = (DATEIEN / "softcenter" / "updates.py").read_text(encoding="utf-8")
        self.assertIn("steps_box.setFixedHeight(hoehe + 6)", q)
        self.assertIn("self.fahre(state in (\"active\", \"failed\"))", q)      # erst wenn der Schritt dran ist, fährt die Kachel auf
        self.assertIn("setRetainSizeWhenHidden(True)", q)


    def test_kachel_faehrt_erst_aus_wenn_der_schritt_dran_ist(self):
        zeile = updates.StepRow(3, "AUR-Pakete aktualisieren", "")
        klein, voll = zeile.klein, zeile.voll
        self.assertGreater(voll, klein + 30)
        self.assertEqual(zeile.height(), klein)                         # wartet: klein
        zeile.set("idle", "Wartet"); zeile.fahre(False, animiert=False)
        self.assertEqual(zeile.height(), klein)
        zeile.set("active", "Läuft", "Detailtext"); zeile.anim.setCurrentTime(zeile.anim.duration()); zeile.fahre(True, animiert=False)
        self.assertEqual(zeile.height(), voll)                          # dran: auf das Maximum aufgefahren
        zeile.set("done", "Fertig · 3 s"); zeile.fahre(False, animiert=False)
        self.assertEqual(zeile.height(), klein)                         # fertig: wieder eingefahren


class ReleaseAbfrageTest(unittest.TestCase):
    """Selbstprüfung von SysUpdate ohne GitHub-API: Weiterleitung, Versionsliste, Zwischenspeicher."""

    def setUp(self):
        import importlib.util, tempfile
        spec = importlib.util.spec_from_file_location("release_abfrage", DATEIEN / "softcenter" / "release_abfrage.py")
        self.ra = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.ra)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        os.environ["XDG_CACHE_HOME"] = self.tmp.name

    def test_normalfall_braucht_keine_api(self):
        aufrufe = []
        def holen(url):
            aufrufe.append(url)
            return {"peter1965p/x": {"tag_name": "v1.2.0", "body": "Notizen"}}
        r = self.ra.abfragen("peter1965p/x", holen=holen, tag_holen=lambda repo: "v1.2.0")
        self.assertEqual(r["tag_name"], "v1.2.0"); self.assertEqual(r["body"], "Notizen")
        self.assertEqual(aufrufe, [self.ra.MANIFEST])

    def test_veraltete_versionsliste_liefert_keine_falschen_notizen(self):
        r = self.ra.abfragen("peter1965p/x", holen=lambda u: {"peter1965p/x": {"tag_name": "v1.1.0", "body": "alt"}}, tag_holen=lambda repo: "v1.2.0")
        self.assertEqual((r["tag_name"], r["body"]), ("v1.2.0", ""))

    def test_ohne_github_hilft_die_versionsliste_und_zuletzt_die_api(self):
        r = self.ra.abfragen("peter1965p/x", holen=lambda u: {"peter1965p/x": {"tag_name": "v1.3.0"}}, tag_holen=lambda repo: "")
        self.assertEqual(r["tag_name"], "v1.3.0")
        def holen(u):
            if u == self.ra.MANIFEST: raise OSError("aus")
            return {"tag_name": "v1.4.0", "html_url": "u", "body": "b"}
        self.assertEqual(self.ra.abfragen("peter1965p/x", holen=holen, tag_holen=lambda repo: "")["tag_name"], "v1.4.0")
        def nichts(u): raise OSError("aus")
        self.assertEqual(self.ra.abfragen("peter1965p/x", holen=nichts, tag_holen=lambda repo: ""), {})

    def test_zwischenspeicher_20_minuten_und_nie_mit_fehler(self):
        n = []
        def abfr(repo, **kw): n.append(1); return {"tag_name": "v1.0.0", "html_url": "", "body": ""}
        self.ra.abfragen = abfr
        self.ra.mit_zwischenspeicher("peter1965p/x", jetzt=lambda: 1000.0); self.ra.mit_zwischenspeicher("peter1965p/x", jetzt=lambda: 1500.0)
        self.assertEqual(len(n), 1)                                                            # zweiter Aufruf aus dem Speicher
        self.ra.mit_zwischenspeicher("peter1965p/x", jetzt=lambda: 1000.0 + self.ra.CACHE_SEKUNDEN + 5); self.assertEqual(len(n), 2)
        self.ra.mit_zwischenspeicher("peter1965p/x", frisch=True, jetzt=lambda: 1600.0); self.assertEqual(len(n), 3)
        self.ra.abfragen = lambda repo, **kw: {}
        self.ra.cache_datei("peter1965p/y").parent.mkdir(parents=True, exist_ok=True)
        self.ra.mit_zwischenspeicher("peter1965p/y"); self.assertFalse(self.ra.cache_datei("peter1965p/y").exists())
