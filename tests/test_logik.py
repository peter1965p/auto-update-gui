"""Prüfungen ohne Eingriff ins System: python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))

from softcenter import activity, blocks, dockercli, windows  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
