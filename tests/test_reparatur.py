"""KI-Anbindung und Reparatur ohne Eingriff ins System: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))

from softcenter import ai, repair  # noqa: E402


def stat(**bereit):
    return [(i, n, bereit.get(i, False), "") for i, n in ai.ANBIETER]


class Anbieterwahl(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ai, "einstellung", side_effect=lambda n, d="": {"anbieter": self.fest}.get(n, d))
        self.fest = "auto"
        p.start()
        self.addCleanup(p.stop)

    def test_claude_abo_zuerst(self):
        self.assertEqual(ai.waehle(stat(claude=True, ollama=True, anthropic=True)), "claude")

    def test_ohne_abo_kommt_der_schluessel_vor_dem_lokalen_modell(self):
        self.assertEqual(ai.waehle(stat(anthropic=True, ollama=True)), "anthropic")
        self.assertEqual(ai.waehle(stat(openai=True, ollama=True)), "openai")

    def test_nur_lokales_modell(self):
        self.assertEqual(ai.waehle(stat(ollama=True)), "ollama")

    def test_nichts_bereit_heisst_schluessel_anbieten(self):
        self.assertIsNone(ai.waehle(stat()))

    def test_feste_wahl_gilt_nur_wenn_bereit(self):
        self.fest = "ollama"
        self.assertEqual(ai.waehle(stat(claude=True, ollama=True)), "ollama")
        self.assertEqual(ai.waehle(stat(claude=True)), "claude")

    def test_frage_ohne_ki_wirft_klaren_fehler(self):
        with mock.patch.object(ai, "waehle", return_value=None):
            with self.assertRaises(ai.KiFehler):
                ai.frage("s", "n")

    def test_http_nur_lokal(self):
        with self.assertRaises(ai.KiFehler):
            ai._post("http://example.com/x", {}, {}, 1)


class Schluessel(unittest.TestCase):
    def test_datei_ohne_secret_tool_nur_fuer_den_benutzer(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ai, "KEYDIR", Path(d) / "k"), \
                mock.patch.object(ai.shutil, "which", return_value=None):
            ai.key_save("anthropic", "  geheim-123  ")
            self.assertEqual(ai.key_load("anthropic"), "geheim-123")
            self.assertEqual(oct((Path(d) / "k" / "ki-anthropic.key").stat().st_mode & 0o777), "0o600")
            self.assertEqual(oct((Path(d) / "k").stat().st_mode & 0o777), "0o700")
            ai.key_delete("anthropic")
            self.assertEqual(ai.key_load("anthropic"), "")

    def test_leerer_schluessel_wird_abgelehnt(self):
        with self.assertRaises(ai.KiFehler):
            ai.key_save("x", "   ")

    def test_schluessel_geht_ueber_stdin_nicht_ueber_die_befehlszeile(self):
        with mock.patch.object(ai.shutil, "which", return_value="/usr/bin/secret-tool"), \
                mock.patch.object(ai.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            ai.key_save("anthropic", "geheim-123")
        args, kw = run.call_args
        self.assertNotIn("geheim-123", " ".join(args[0]))
        self.assertEqual(kw["input"], "geheim-123")


class Eignung(unittest.TestCase):
    def a(self, name, fix=""):
        return dict(item=dict(name=name, fix=fix))

    def test_systembausteine_sind_ausgeschlossen(self):
        for n in ("pam", "systemd", "openssl", "coreutils", "openssl", "glibc", "linux-lts", "nvidia-utils"):
            self.assertFalse(repair.eligible(self.a(n))[0], n)

    def test_harmlose_pakete_sind_erlaubt(self):
        for n in ("exim", "nginx", "wget", "cpio", "postgresql", "openvpn", "libtiff", "libxml2", "perl"):
            self.assertTrue(repair.eligible(self.a(n))[0], n)

    def test_mit_fix_ist_nichts_zu_reparieren(self):
        self.assertFalse(repair.eligible(self.a("wget", fix="1.2"))[0])

    def test_unsauberer_name(self):
        self.assertFalse(repair.eligible(self.a("x; rm -rf ~"))[0])


class Versionen(unittest.TestCase):
    def test_cachyos_zusatz_wird_abgeschnitten(self):
        self.assertEqual(repair.split_version("2.15-3.1"), ("", "2.15", "3"))
        self.assertEqual(repair.split_version("1:2.3.0-1.1"), ("1", "2.3.0", "1"))

    def test_tag_kandidaten(self):
        self.assertEqual(repair.tag_candidates("", "2.15", "3"), ["2.15-3"])
        self.assertEqual(repair.tag_candidates("1", "2.3.0", "1")[-1], "2.3.0-1")


class Upstream(unittest.TestCase):
    def test_nur_commit_adressen_grosser_anbieter(self):
        refs = ["https://github.com/gnu/cpio/commit/abc1234def", "https://evil.example/x/y/commit/abc1234",
                "https://github.com/a/b/issues/5", "https://gitlab.com/g/p/-/commit/0123456789abcdef0123456789abcdef01234567#note",
                "http://github.com/a/b/commit/abc1234", "https://github.com/a/b/commit/abc1234def"]
        self.assertEqual(repair.upstream_patch_urls(refs),
                         ["https://github.com/gnu/cpio/commit/abc1234def.patch",
                          "https://gitlab.com/g/p/-/commit/0123456789abcdef0123456789abcdef01234567.patch",
                          "https://github.com/a/b/commit/abc1234def.patch"])

    def test_meldungen_mit_verweisen(self):
        data = [dict(name="AVG-1", packages=["cpio"], status="Vulnerable", severity="Medium", type="x", affected="2.15-3", issues=["CVE-2025-1"]),
                dict(name="AVG-2", packages=["cpio"], status="Fixed"), dict(name="AVG-3", packages=["wget"], status="Vulnerable")]
        a = repair.advisories("cpio", data, fetch=lambda u: '{"references": ["https://x.org/a", 5]}')
        self.assertEqual([x["avg"] for x in a], ["AVG-1"])
        self.assertEqual(a[0]["refs"], ["https://x.org/a"])

    def test_installierte_version_neuer_als_betroffene(self):
        self.assertTrue(repair.installed_newer("2.15-3.1", "2.13-2"))
        self.assertFalse(repair.installed_newer("2.13-2", "2.13-2"))
        self.assertFalse(repair.installed_newer("2.12-1", "2.13-2"))
        self.assertFalse(repair.installed_newer("", "2.13-2"))

    def test_meldung_ist_nur_veraltet_ohne_fix_und_mit_neuerer_version(self):
        data = [dict(name="AVG-1", packages=["cpio"], status="Vulnerable", affected="2.13-2", fixed=None, issues=["CVE-2025-1"])]
        a = repair.advisories("cpio", data, fetch=lambda u: "{}", installed="2.15-3.1")
        self.assertTrue(a[0]["newer"])
        self.assertFalse(repair.advisories("cpio", data, fetch=lambda u: "{}", installed="2.12-1")[0]["newer"])
        self.assertIn("NEWER", repair.advisory_text("cpio", "2.15-3.1", a))

    def test_cve_beschreibung_geht_an_die_ki(self):
        data = [dict(name="AVG-1", packages=["exim"], status="Vulnerable", affected="4.95-2", fixed=None, issues=["CVE-2025-1"])]
        def fetch(u):
            return '{"description": "STARTTLS response injection"}' if u.endswith("CVE-2025-1.json") else "{}"
        a = repair.advisories("exim", data, fetch=fetch, installed="4.100.3-1.1")
        self.assertIn("STARTTLS response injection", repair.advisory_text("exim", "4.100.3-1.1", a))

    def test_nur_https_wird_geladen(self):
        with self.assertRaises(repair.Fehler):
            repair.fetch_text("http://example.com/x")


class KiAntworten(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "src").mkdir()
        (self.d / "src" / "a.c").write_text("int f(char *s) {\n    char b[8];\n    strcpy(b, s);\n    return 0;\n}\n")
        (self.d / "src" / "b.c").write_text("x\n")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))

    def test_dateiwahl_nur_innerhalb_des_quelltexts(self):
        t = '{"files": ["src/a.c", "../../etc/passwd", "/etc/passwd", "src/gibtsnicht.c", "src/a.c (1 KB)"]}'
        self.assertEqual([p.name for p in repair.parse_files("Hier: " + t, self.d)], ["a.c"])

    def test_dateiwahl_mit_muell_antwort(self):
        self.assertEqual(repair.parse_files("keine Ahnung", self.d), [])
        self.assertEqual(repair.parse_files('{"files": "src/a.c"}', self.d), [])

    def test_diff_aus_codeblock_und_no_fix(self):
        diff = "--- a/src/a.c\n+++ b/src/a.c\n@@ -3 +3 @@\n-    strcpy(b, s);\n+    strncpy(b, s, 7);\n"
        self.assertEqual(repair.extract_diff("Klar:\n```diff\n" + diff + "```\n"), diff)
        self.assertIsNone(repair.extract_diff("NO_FIX weil nichts zu sehen ist"))
        self.assertIsNone(repair.extract_diff("irgendein Text"))

    def test_diff_grenzen(self):
        gut = "--- a/src/a.c\n+++ b/src/a.c\n@@ -1 +1 @@\n-a\n+b\n"
        self.assertEqual(repair.check_diff(gut, self.d), "")
        self.assertTrue(repair.check_diff("--- a/x\n+++ b/../../etc/passwd\n@@ -1 +1 @@\n-a\n+b\n", self.d))
        self.assertTrue(repair.check_diff("--- a/PKGBUILD\n+++ b/PKGBUILD\n@@ -1 +1 @@\n-a\n+b\n", self.d))
        self.assertTrue(repair.check_diff("--- /dev/null\n+++ /dev/null\n", self.d))
        viele = "".join(f"--- a/f{i}.c\n+++ b/f{i}.c\n@@ -1 +1 @@\n-a\n+b\n" for i in range(9))
        self.assertTrue(repair.check_diff(viele, self.d))
        riesig = "--- a/src/a.c\n+++ b/src/a.c\n@@ -1 +1 @@\n" + "-a\n" * 300 + "+b\n" * 300
        self.assertTrue(repair.check_diff(riesig, self.d))

    def test_patch_probeweise_und_echt(self):
        diff = "--- a/src/a.c\n+++ b/src/a.c\n@@ -1,5 +1,5 @@\n int f(char *s) {\n     char b[8];\n-    strcpy(b, s);\n+    strncpy(b, s, 7);\n     return 0;\n }\n"
        ok, _ = repair.try_patch(self.d, diff)
        self.assertTrue(ok)
        self.assertIn("strcpy", (self.d / "src" / "a.c").read_text())        # Probelauf ändert nichts
        ok, _ = repair.try_patch(self.d, diff, apply=True)
        self.assertTrue(ok)
        self.assertIn("strncpy", (self.d / "src" / "a.c").read_text())
        self.assertFalse((self.d / ".sysupdate-fix.patch").exists())

    def test_falscher_kontext_scheitert(self):
        diff = "--- a/src/a.c\n+++ b/src/a.c\n@@ -1,3 +1,3 @@\n gibt es nicht\n-auch nicht\n+neu\n so nicht\n"
        self.assertFalse(repair.try_patch(self.d, diff)[0])

    def test_dateibaum_ohne_tests(self):
        (self.d / "tests").mkdir()
        (self.d / "tests" / "t.c").write_text("x")
        baum = repair.file_tree(self.d)
        self.assertTrue(any(z.startswith("src/a.c") for z in baum))
        self.assertFalse(any(z.startswith("tests/") for z in baum))


class GrosseDateien(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "src").mkdir()
        self.big = self.d / "src" / "smtp.c"
        body = "".join(f"static int f{i}(int x)\n{{\n    return x + {i};\n}}\n\n" for i in range(3000))
        self.big.write_text("#include <stdio.h>\n\nint helper(void);\n\n" + body)
        self.small = self.d / "src" / "ip.c"
        self.small.write_text("int g(void)\n{\n    return 1;\n}\n")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))

    def test_funktionsliste_ohne_prototypen_und_praeprozessor(self):
        ol = repair.outline(self.big)
        self.assertTrue(ol[0].endswith("static int f0(int x)"))
        self.assertFalse(any("helper" in z or "#include" in z for z in ol))

    def test_bereiche_nur_aus_den_gezeigten_dateien_und_begrenzt(self):
        txt = ('{"ranges": [{"file": "src/smtp.c", "start": 100, "end": 5000}, {"file": "src/andere.c", "start": 1, "end": 5},'
               ' {"file": "../x", "start": 1, "end": 2}, {"file": "src/smtp.c", "start": "x", "end": 3}]}')
        r = repair.parse_ranges(txt, self.d, [self.big])
        self.assertEqual(list(r), [self.big])
        (a, b), = r[self.big]
        self.assertEqual(a, 95)
        self.assertLessEqual(b - a, repair.MAX_RANGE_LINES + 5)

    def test_benachbarte_bereiche_werden_zusammengefasst(self):
        txt = '{"ranges": [{"file": "src/smtp.c", "start": 10, "end": 50}, {"file": "src/smtp.c", "start": 52, "end": 90}]}'
        self.assertEqual(len(repair.parse_ranges(txt, self.d, [self.big])[self.big]), 1)

    def test_abschnitte_klein_ganz_gross_nur_bereiche(self):
        rs = {self.big: [(5, 8)]}
        sec = repair.sections_for(self.d, [self.small, self.big], rs)
        self.assertEqual(sec[0][0], "src/ip.c")
        self.assertIn("return 1;", sec[0][1])
        self.assertIn("lines 5-8", sec[1][0])
        self.assertEqual(len(sec[1][1].splitlines()), 4)
        sec = repair.sections_for(self.d, [self.big], {})
        self.assertIn("first part only", sec[0][0])
        self.assertLessEqual(len(sec[0][1]), repair.MAX_PROMPT_FILE)

    def test_kein_fix_ist_kein_fehler_der_app(self):
        self.assertTrue(issubclass(repair.KeinFix, repair.Fehler))


class Geschlossen(unittest.TestCase):
    ANTWORT = ("ALREADY_FIXED: nach dem TLS-Handshake wird gepuffertes Klartext-Material abgelehnt.\nEvidence (src/smtp.c):\n```\n"
               "    if (sx->inblock.ptr != sx->inblock.ptrend)\n    {\n    ...\n"
               "    tls_errstr = US\"synch error before connect\";\n    goto TLS_CONN_FAILED;\n    }\n```\n")

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.f = self.d / "smtp.c"
        self.f.write_text("x\n  if (sx->inblock.ptr   !=  sx->inblock.ptrend)\n  {\n    log();\n"
                          "    tls_errstr = US\"synch error before connect\";\n    goto TLS_CONN_FAILED;\n  }\n")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))

    PRO_CVE = ("ALREADY_FIXED\nCVE-2025-1: Puffer wird geprüft.\n```\n  if (sx->inblock.ptr != sx->inblock.ptrend)\n```\n"
               "CVE-2025-2: auch zu.\n```\n  tls_errstr = US\"synch error before connect\";\n```\n"
               "CVE-2025-3: NOT_CONFIRMED: shell.c nicht im Auszug, sehr wahrscheinlich behoben.\n")

    def test_je_cve_nur_die_belegten_zaehlen(self):
        self.assertEqual(repair.confirmed_cves(self.PRO_CVE, [self.f], ["CVE-2025-1", "CVE-2025-2", "CVE-2025-3"]), {"CVE-2025-1", "CVE-2025-2"})

    def test_erfundener_beleg_einer_cve_zaehlt_nicht(self):
        falsch = self.PRO_CVE.replace("synch error before connect", "alles bestens")
        self.assertEqual(repair.confirmed_cves(falsch, [self.f], ["CVE-2025-1", "CVE-2025-2", "CVE-2025-3"]), {"CVE-2025-1"})

    def test_cve_ohne_abschnitt_zaehlt_nicht_und_fremde_cve_auch_nicht(self):
        self.assertEqual(repair.confirmed_cves(self.PRO_CVE, [self.f], ["CVE-2025-1", "CVE-2025-9"]), {"CVE-2025-1"})

    def test_ein_beleg_ohne_cve_abschnitte_nur_bei_genau_einer_cve(self):
        self.assertEqual(repair.confirmed_cves(self.ANTWORT, [self.f], ["CVE-2025-1"]), {"CVE-2025-1"})
        self.assertEqual(repair.confirmed_cves(self.ANTWORT, [self.f], ["CVE-2025-1", "CVE-2025-2"]), set())

    def test_teilweise_geschlossen_ist_nicht_behoben(self):
        kf = repair.KeinFix("x", cves=["CVE-2025-1", "CVE-2025-2", "CVE-2025-3"], geschlossen=["CVE-2025-1", "CVE-2025-2"])
        self.assertFalse(kf.behoben)
        self.assertEqual(kf.offen, ["CVE-2025-3"])
        self.assertTrue(repair.KeinFix("x", cves=["CVE-2025-1"], geschlossen=["CVE-2025-1"]).behoben)
        self.assertFalse(repair.KeinFix("x", cves=["CVE-2025-1"]).behoben)

    def test_vermerk_vereint_cves_derselben_version(self):
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / "c.json"
            repair.mark_closed("libxml2", "2.15.4-1.1", ["CVE-2025-1"], "r", "KI", "e", closed=c)
            repair.mark_closed("libxml2", "2.15.4-1.1", ["CVE-2025-2"], "r", "KI", "e", closed=c)
            self.assertEqual(repair._load(c)["libxml2"]["cves"], ["CVE-2025-1", "CVE-2025-2"])
            repair.mark_closed("libxml2", "2.16-1", ["CVE-2025-3"], "r", "KI", "e", closed=c)      # neue Version: Neustart
            self.assertEqual(repair._load(c)["libxml2"]["cves"], ["CVE-2025-3"])

    def test_beleg_wird_im_quelltext_gefunden_trotz_anderem_leerraum(self):
        self.assertTrue(repair.verify_evidence(self.ANTWORT, [self.f]))

    def test_erfundener_beleg_zaehlt_nicht(self):
        falsch = self.ANTWORT.replace("synch error before connect", "alles bestens")
        self.assertFalse(repair.verify_evidence(falsch, [self.f]))

    def test_ohne_zitat_kein_beleg(self):
        self.assertFalse(repair.verify_evidence("ALREADY_FIXED: ist schon zu, glaub mir.", [self.f]))
        self.assertFalse(repair.verify_evidence("ALREADY_FIXED: x\n```\n{\n...\n```", [self.f]))     # nur Kurzzeilen

    def test_already_fixed_und_no_fix_sind_keine_diffs(self):
        self.assertIsNone(repair.extract_diff(self.ANTWORT))
        self.assertIsNone(repair.extract_diff("NO_FIX: nicht sichtbar"))

    def test_vermerk_gilt_fuer_version_und_cves(self):
        it = dict(name="exim", sev="high", fix="", cves=["CVE-2025-1"], type="")
        neu = dict(name="exim", sev="high", fix="", cves=["CVE-2025-1", "CVE-2025-2"], type="")
        mitfix = dict(name="exim", sev="high", fix="4.101", cves=["CVE-2025-1"], type="")
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / "c.json"
            repair.mark_closed("exim", "4.100.3-1.1", ["CVE-2025-1"], "schon zu", "Claude-Abo", "zeile", closed=c)
            gleich = lambda n: "4.100.3-1.1"
            o, s = repair.split_closed([it], closed=c, installed=gleich)
            self.assertEqual((o, [x["item"]["name"] for x in s]), ([], ["exim"]))
            self.assertEqual(repair.split_closed([it], closed=c, installed=lambda n: "4.100.4-1")[0], [it])   # neue Version: wieder offen
            self.assertEqual(repair.split_closed([neu], closed=c, installed=gleich)[0], [neu])                 # neue CVE: wieder offen
            self.assertEqual(repair.split_closed([mitfix], closed=c, installed=gleich)[0], [mitfix])           # mit Fix: normal behandeln
            repair.unmark_closed("exim", closed=c)
            self.assertEqual(repair.split_closed([it], closed=c, installed=gleich)[0], [it])

    def test_kein_vermerk_ohne_datei(self):
        it = dict(name="exim", sev="high", fix="", cves=["CVE-2025-1"], type="")
        self.assertEqual(repair.split_closed([it], closed="/nicht/da.json", installed=lambda n: "1")[0], [it])


class Signaturen(unittest.TestCase):
    def info(self, text):
        return mock.patch.object(repair.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=text))

    def test_feste_pruefsummen_ausser_bei_signaturdateien_gelten_als_gesichert(self):
        t = ("pkgbase = x\n\tsource = https://e.org/x.tar.bz2\n\tsource = https://e.org/x.tar.bz2.asc\n\tsource = unit.service\n"
             "\tsha512sums = aaaa\n\tsha512sums = SKIP\n\tsha512sums = bbbb\n")
        with self.info(t):
            self.assertTrue(repair.pinned_sources("."))

    def test_quelle_ohne_pruefsumme_ist_nicht_gesichert(self):
        t = "\tsource = git+https://e.org/x.git#tag=1.0\n\tsource = x.sig\n\tsha256sums = SKIP\n\tsha256sums = SKIP\n"
        with self.info(t):
            self.assertFalse(repair.pinned_sources("."))
        t = "\tsource = a.tar.gz\n\tsource = b.patch\n\tsha256sums = aaaa\n\tsha256sums = SKIP\n"
        with self.info(t):
            self.assertFalse(repair.pinned_sources("."))

    def test_ohne_pruefsummen_oder_bei_fehler_nicht_gesichert(self):
        with self.info("\tsource = a.tar.gz\n"):
            self.assertFalse(repair.pinned_sources("."))
        with mock.patch.object(repair.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="")):
            self.assertFalse(repair.pinned_sources("."))

    def _extract(self, modus, pinned):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if "--skippgpcheck" in cmd:
                (Path(kw["cwd"]) / "src" / "x-1").mkdir(parents=True, exist_ok=True)
                return 0, "ok"
            return 1, "FEHLER: unbekannter öffentlicher Schlüssel (PGP)"
        with tempfile.TemporaryDirectory() as d, mock.patch.object(repair, "run", fake_run), \
                mock.patch.object(repair, "pinned_sources", return_value=pinned):
            try:
                repair.extract_source(d, lambda m: None, modus)
                return len(calls), None
            except repair.Fehler as e:
                return len(calls), str(e)

    def test_auto_ueberspringt_nur_bei_gesicherten_quellen(self):
        self.assertEqual(self._extract("auto", True), (2, None))
        n, fehler = self._extract("auto", False)
        self.assertEqual(n, 1)
        self.assertIn("Signatur", fehler)

    def test_ohne_auto_bleibt_die_signaturpruefung_bestehen(self):
        n, fehler = self._extract(False, True)
        self.assertEqual(n, 1)
        self.assertIn("Signatur", fehler)
        self.assertEqual(self._extract(True, False), (1, None))


class Merken(unittest.TestCase):
    def test_marker_gilt_nur_bei_gleicher_version(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "m.json"
            repair.mark("cpio", "2.15-3.1", "KI-Patch", "Claude-Abo", "/tmp/x.pkg.tar.zst", marker=m)
            with mock.patch.object(repair, "installed_version", return_value="2.15-3.1"):
                self.assertEqual(repair.marked("cpio", marker=m)["source"], "KI-Patch")
            with mock.patch.object(repair, "installed_version", return_value="2.15-4"):
                self.assertIsNone(repair.marked("cpio", marker=m))

    def test_installationsbefehl_mit_schnappschuss(self):
        with mock.patch.object(repair.shutil, "which", return_value="/usr/bin/snapper"):
            c = repair.install_command("/tmp/a b.pkg.tar.zst", "cpio")
        self.assertIn("snapper", c)
        self.assertTrue(c.endswith("sudo pacman -U '/tmp/a b.pkg.tar.zst'"))
        with mock.patch.object(repair.shutil, "which", return_value=None):
            self.assertTrue(repair.install_command("/tmp/a", "cpio").startswith("sudo pacman -U"))


if __name__ == "__main__":
    unittest.main()
