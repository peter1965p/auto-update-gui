"""Prüfungen ohne Eingriff ins System: python3 -m unittest discover -s tests"""
import os
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))

from softcenter import activity, blocks, dockercli, serversetup, windows  # noqa: E402

HW = {"threads": 4, "ram": 16.0, "frei": 400.0, "virtuell": True, "gpus": ["intel"]}


class Bausteine(unittest.TestCase):
    def test_server_und_entwicklung_ohne_doppelte_datenbank(self):
        dev = {**blocks.vorgaben("dev"), "db": ["pg"]}
        a = {"dev": dev, "server": blocks.vorgaben("server")}
        im_server, auf_pc = blocks.planen(a, True), blocks.planen(a, False)
        self.assertNotIn("postgresql", im_server.pakete)
        self.assertIn("postgresql", auf_pc.pakete)
        self.assertTrue(im_server.virtuell)
        self.assertEqual(len(im_server.pakete), len(set(im_server.pakete)))

    def test_ampel(self):
        buero = blocks.planen({"office": blocks.vorgaben("office")})
        self.assertEqual(blocks.bewerten(buero, HW)[0], "gut")
        server = blocks.planen({"server": blocks.vorgaben("server")})
        self.assertEqual(blocks.bewerten(server, {**HW, "virtuell": False})[0], "nein")
        gross = blocks.planen({"server": {**blocks.vorgaben("server"), "speicher": ["gross"]}})
        self.assertEqual(blocks.bewerten(gross, HW)[0], "nein")

    def test_befehl_laesst_unbekanntes_weg(self):
        p = blocks.planen({"dev": {"werkzeug": ["git", "docker"]}})
        voll = blocks.befehl(p, {"git", "github-cli", "docker", "docker-compose", "docker-buildx"})
        self.assertIn("systemctl enable --now docker.service", voll)
        ohne = blocks.befehl(p, {"git"})
        self.assertNotIn("docker", ohne)
        self.assertEqual(blocks.befehl(blocks.Plan(), set()), "")

    def test_jede_wahl_hat_eindeutigen_schluessel(self):
        for _, fragen in blocks.BAUSTEINE.values():
            for f in fragen:
                self.assertEqual(len({w.key for w in f.wahlen}), len(f.wahlen))
                if not f.mehrfach:
                    self.assertEqual(sum(w.vorgabe for w in f.wahlen), 1, f.key)


class Docker(unittest.TestCase):
    def test_zustaende(self):
        def antwort(code, fehler):
            return lambda *a: (code, "", fehler)

        self.assertEqual(dockercli.zustand(False)[0], "fehlt")
        self.assertEqual(dockercli.zustand(True, antwort(0, ""))[0], "ok")
        self.assertEqual(dockercli.zustand(True, antwort(1, "permission denied while trying"))[0], "rechte")
        self.assertEqual(dockercli.zustand(True, antwort(1, "failed to connect ... no such file"))[0], "aus")

    def test_liste_und_namen(self):
        _, daten = dockercli.liste("Container", lambda *a: (0, '{"Names":"web","Image":"nginx","State":"running"}\nkaputt\n', ""))
        self.assertEqual(daten[0][1], "web")
        self.assertIsNone(dockercli.NAME.fullmatch("-rf"))
        self.assertIsNone(dockercli.NAME.fullmatch("a; rm"))


class Aktivitaet(unittest.TestCase):
    def test_arbeit_erkennen(self):
        for ja in ("pacman -Syu --noconfirm", "/usr/bin/pacman -S --needed git", "pacman -U x.pkg.tar.zst", "paru",
                   "paru -Sua --noconfirm", "pacman -Syyu", "/usr/bin/bash /usr/bin/makepkg -s", "bash /usr/bin/makepkg --verifysource -Af"):
            self.assertTrue(activity.ist_arbeit(ja.split()), ja)
        for nein in ("pacman -Qu", "pacman -Ss git", "pacman -Si git", "pacman -Slq", "pacman -Sy --dbpath /tmp/x",
                     "pacman -Sp git", "makepkg --printsrcinfo", "makepkg --packagelist", "vim pacman.conf", "python3 x.py", ""):
            self.assertFalse(activity.ist_arbeit(nein.split()), nein)


class Windows(unittest.TestCase):
    def test_suche(self):
        self.assertEqual(windows.suchen("outlook")[0][1], "Thunderbird")
        self.assertTrue(windows.suchen("paint"))
        self.assertFalse(windows.suchen("gibtesnicht"))


class Heimserver(unittest.TestCase):
    def test_assistent_uebergibt_einrichtung(self):
        p = blocks.planen({"server": blocks.vorgaben("server")})
        self.assertEqual(p.server, ["--speicher", "200", "--s3"])
        self.assertEqual(blocks.planen({"office": blocks.vorgaben("office")}).server, [])
        serversetup_args = blocks.planen({"server": {"netz": ["alle"], "immer": ["ja"]}}).server
        self.assertEqual(serversetup_args, ["--speicher", "200", "--heimnetz", "--autostart"])

    def test_passwort(self):
        self.assertIsNone(serversetup.passwort_fehler("geheim123", "geheim123"))
        self.assertTrue(serversetup.passwort_fehler("kurz", "kurz"))
        self.assertTrue(serversetup.passwort_fehler("geheim123", "geheim124"))

    def test_antwortdatei(self):
        import tomllib
        d = tomllib.loads(serversetup.antwortdatei('$6$a"b', "Europe/Berlin", True))
        self.assertEqual(d["global"]["root-password-hashed"], '$6$a"b')
        self.assertEqual(d["disk-setup"]["disk-list"], ["vda"])
        self.assertEqual(d["first-boot"]["source"], "from-iso")
        self.assertNotIn("first-boot", tomllib.loads(serversetup.antwortdatei("x")))

    def test_erststart_skript_ist_gueltige_shell(self):
        k, g = serversetup.s3_schluessel()
        self.assertRegex(k, r"^GK[0-9a-f]{24}$")
        self.assertRegex(g, r"^[0-9a-f]{64}$")
        skript = serversetup.erststart_skript(200, k, g, "0" * 64)
        innen = skript.split("einrichten.sh\" <<'ENDE'\n")[1].split("ENDE\n")[0]
        for text in (skript, innen):
            self.assertEqual(subprocess.run(["bash", "-n"], input=text, text=True).returncode, 0)
        self.assertIn("local-lvm:204", skript)
        self.assertIn("pct exec 100 -- sync\nsync\n", skript)
        self.assertIn("ExecStop=", serversetup.autostart_einheit())
        self.assertNotIn("umask 077", skript)
        self.assertIn("_amd64", skript)
        self.assertIn('G="/usr/local/bin/garage ', innen)

    def test_vm_nur_lokal_ausser_gewuenscht(self):
        lokal = serversetup.vm_xml("0" * 8, "/p'<&.qcow2", "/i.iso")
        ET.fromstring(lokal)
        self.assertIn("hostfwd=tcp:127.0.0.1:8006-", lokal)
        netz = serversetup.vm_xml("0" * 8, "/p", None, heimnetz=True, s3=False)
        self.assertIn("hostfwd=tcp::8006-", netz)
        self.assertNotIn("3900", netz)
        self.assertNotIn("cdrom'>", netz)


if __name__ == "__main__":
    unittest.main()


class Downloadfortschritt(unittest.TestCase):
    """pacman lädt in 'download-…' des Caches; die GUI muss diese Bytes zählen (sonst bleibt die Leiste bei 0 %)."""

    def test_zaehlt_tempordner_und_fertige_dateien(self):
        import tempfile
        import time
        from softcenter import updates
        with tempfile.TemporaryDirectory() as cache:
            os.mkdir(os.path.join(cache, "download-Abc123"))
            with open(os.path.join(cache, "download-Abc123", "foo-1.2-1-x86_64.pkg.tar.zst.part"), "wb") as f: f.write(b"x" * 1000)
            fertig = os.path.join(cache, "bar-3-1-x86_64.pkg.tar.zst")
            with open(fertig, "wb") as f: f.write(b"y" * 500)
            os.utime(fertig, (1_000_000, 1_000_000))  # Server-Zeitstempel: uralt, aber gerade erst angelegt
            with open(os.path.join(cache, "bar-3-1-x86_64.pkg.tar.zst.sig"), "wb") as f: f.write(b"s" * 99)
            alt = updates._cache_dir[:]
            updates._cache_dir[:] = [cache]
            try:
                total, aktiv = updates.download_progress(time.time() - 60)
            finally:
                updates._cache_dir[:] = alt
        self.assertEqual(total, 1500)
        self.assertEqual(aktiv, ["foo"])

    def test_unlesbarer_ordner_bricht_nicht_ab(self):
        import tempfile
        import time
        from softcenter import updates
        with tempfile.TemporaryDirectory() as cache:
            sperr = os.path.join(cache, "download-Zu")
            os.mkdir(sperr)
            os.chmod(sperr, 0)
            alt = updates._cache_dir[:]
            updates._cache_dir[:] = [cache]
            try:
                total, aktiv = updates.download_progress(time.time() - 60)
            finally:
                updates._cache_dir[:] = alt
                os.chmod(sperr, 0o700)
        self.assertEqual((total, aktiv), (0, []))

    def test_lauf_skript_macht_den_ordner_lesbar(self):
        skript = os.path.join(os.path.dirname(__file__), "..", "files", "auto-update-run")
        self.assertEqual(subprocess.run(["bash", "-n", skript]).returncode, 0)
        text = open(skript, encoding="utf-8").read()
        self.assertIn("chmod -R go+rX /var/cache/pacman/pkg/download-*", text)
        self.assertLess(text.index("chmod -R go+rX"), text.index("/usr/bin/pacman -Syu"))
