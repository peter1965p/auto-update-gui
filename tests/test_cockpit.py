import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "files"))
from softcenter import dockerhub, proxmox  # noqa: E402


class HubTest(unittest.TestCase):
    def test_compose_bekanntes_image(self):
        v = dockerhub.vorgaben("nginx")
        text = dockerhub.compose_text("web", "nginx:stable", v["ports"], v["volumes"], v["env"])
        self.assertIn('image: "nginx:stable"', text)
        self.assertIn('"8081:80"', text)
        self.assertIn("restart: unless-stopped", text)

    def test_passwort_ist_zufaellig(self):
        a, b = dockerhub.vorgaben("postgres")["env"][0], dockerhub.vorgaben("postgres")["env"][0]
        self.assertNotEqual(a, b)
        self.assertNotIn("{passwort}", a)

    def test_eingaben_werden_abgelehnt(self):
        for name, image, ports, vols, env in (("Web", "nginx", [], [], []), ("web", "nginx; rm -rf /", [], [], []),
                                              ("web", "nginx", ["99999:80"], [], []), ("web", "nginx", ["80"], [], []),
                                              ("web", "nginx", [], ["/etc:/x\nprivileged: true"], []),
                                              ("web", "nginx", [], [], ["A=1\nprivileged: true"])):
            with self.assertRaises(ValueError, msg=(name, image, ports, vols, env)):
                dockerhub.compose_text(name, image, ports, vols, env)

    def test_suche_auswerten_verwirft_komische_namen(self):
        daten = {"results": [dict(repo_name="nginx", short_description="x", star_count=5, pull_count=9, is_official=True),
                             dict(repo_name="bad name; rm", short_description="", star_count=0, pull_count=0)]}
        t = dockerhub.auswerten(daten)
        self.assertEqual([x["name"] for x in t], ["nginx"])
        self.assertTrue(t[0]["offiziell"])

    def test_suche_schickt_nur_den_begriff(self):
        gesehen = {}

        def falsch(req, timeout=0):
            gesehen["url"] = req.full_url
            gesehen["kopf"] = dict(req.header_items())
            return io.BytesIO(json.dumps({"results": []}).encode())

        self.assertEqual(dockerhub.suchen("nginx", True, oeffnen=falsch), [])
        self.assertIn("query=nginx", gesehen["url"])
        self.assertIn("is_official=true", gesehen["url"])
        self.assertEqual(dockerhub.suchen("x", oeffnen=falsch), [])        # zu kurz: keine Anfrage

    def test_kurz_und_name(self):
        self.assertEqual(dockerhub.kurz(21400), "21,4k")
        self.assertEqual(dockerhub.kurz(7), "7")
        self.assertEqual(dockerhub.standardname("jc21/nginx-proxy-manager:latest"), "nginx-proxy-manager")

    def test_speichern_nur_fuer_den_benutzer(self):
        with tempfile.TemporaryDirectory() as d:
            pfad = dockerhub.speichern("web", "services: {}\n", d)
            self.assertEqual(os.stat(pfad).st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                dockerhub.speichern("../x", "", d)


class FalscherClient(proxmox.Client):
    def __init__(self, antworten, fp="AA"):
        super().__init__("pve.local", 8006, "root@pam!t", "geheim", fp)
        self.antworten, self.gesendet = antworten, []

    def anfrage(self, methode, pfad, daten=None):
        self.gesendet.append((methode, pfad, daten))
        return self.antworten[pfad]


class ProxmoxTest(unittest.TestCase):
    def test_pruefen(self):
        self.assertEqual(proxmox.pruefen("192.168.178.210", 8006, "root@pam!sysupdate"), [])
        self.assertEqual(len(proxmox.pruefen("x y", 0, "kaputt")), 3)

    def test_ampel(self):
        ant = {"/nodes": [{"node": "pve"}], "/nodes/pve/lxc": [{"vmid": 100, "name": "a", "status": "running", "cpu": .1, "mem": 1, "maxmem": 2, "uptime": 5}],
               "/nodes/pve/qemu": [{"vmid": 101, "name": "b", "status": "stopped"}]}
        for cpu, ram, zustand in ((.1, .4, "on"), (.1, .9, "warn"), (.1, .97, "err"), (.99, .1, "err")):
            ant["/nodes/pve/status"] = {"cpu": cpu, "memory": {"used": ram * 100, "total": 100}, "rootfs": {"used": 10, "total": 100}}
            st = proxmox.zusammenfassen(FalscherClient(ant))
            self.assertEqual(st["zustand"], zustand)
            self.assertEqual((st["laufen"], len(st["gaeste"])), (1, 2))

    def test_aktion_ist_eng_begrenzt(self):
        c = FalscherClient({"/nodes/pve/lxc/100/status/reboot": "UPID"})
        c.aktion("pve", "lxc", 100, "neustart")
        self.assertEqual(c.gesendet[0][:2], ("POST", "/nodes/pve/lxc/100/status/reboot"))
        for args in (("pve", "lxc", "100/../x", "start"), ("pve", "host", 100, "start"), ("pve", "lxc", 100, "format"),
                     ("pve/../x", "lxc", 100, "start")):
            with self.assertRaises(proxmox.ProxmoxFehler):
                c.aktion(*args)

    def test_zertifikat_aenderung_wird_abgelehnt(self):
        class Verb:
            class sock:
                @staticmethod
                def getpeercert(_):
                    return b"anderes-zertifikat"

            def connect(self): pass
            def close(self): pass

        c = proxmox.Client("pve.local", 8006, "root@pam!t", "g", "AA:BB", verbinden=Verb)
        with self.assertRaises(proxmox.ProxmoxFehler) as e:
            c.version()
        self.assertIn("Zertifikat", str(e.exception))
        self.assertEqual(proxmox.Client("pve.local", 8006, "root@pam!t", "g", "", verbinden=Verb).soll, "")
        with self.assertRaises(proxmox.ProxmoxFehler):
            proxmox.Client("pve.local", 8006, "root@pam!t", "g", "", verbinden=Verb).version()

    def test_vertrautes_zertifikat_braucht_keinen_fingerabdruck(self):
        import ssl as _ssl

        class Antwort:
            status = 200
            def read(self): return b'{"data": {"version": "9.2"}}'

        class Vertraut:
            def connect(self): pass
            def close(self): pass
            def request(self, *a, **k): pass
            def getresponse(self): return Antwort()

        class Unvertraut(Vertraut):
            class sock:
                @staticmethod
                def getpeercert(_): return b"selbst-ausgestellt"

        class NichtVertraut(Vertraut):
            def connect(self): raise _ssl.SSLCertVerificationError("unbekannte CA")

        # CA-signiert: kein Fingerabdruck nötig, auch ein alter gespeicherter stört nicht
        for fp in ("", "AA:BB"):
            c = proxmox.Client("pve.local", 8006, "root@pam!t", "g", fp, verbinden=Unvertraut, verbinden_vertraut=Vertraut)
            self.assertEqual(c.version(), "9.2")
        # Prüfung scheitert: es gilt der Fingerabdruck wie bisher
        c = proxmox.Client("pve.local", 8006, "root@pam!t", "g", "AA:BB", verbinden=Unvertraut, verbinden_vertraut=NichtVertraut)
        with self.assertRaises(proxmox.ProxmoxFehler) as e:
            c.version()
        self.assertIn("Zertifikat", str(e.exception))
        import hashlib
        h = hashlib.sha256(b"selbst-ausgestellt").hexdigest().upper()
        passt = ":".join(h[i:i + 2] for i in range(0, len(h), 2))
        c = proxmox.Client("pve.local", 8006, "root@pam!t", "g", passt, verbinden=Unvertraut, verbinden_vertraut=NichtVertraut)
        Unvertraut.connect = lambda self: None
        Unvertraut.request = Vertraut.request
        Unvertraut.getresponse = Vertraut.getresponse
        self.assertEqual(c.version(), "9.2")

    def test_kontext_prueft_nur_auf_wunsch(self):
        import ssl as _ssl
        self.assertEqual(proxmox._kontext().verify_mode, _ssl.CERT_NONE)
        k = proxmox._kontext(True)
        self.assertEqual((k.verify_mode, k.check_hostname), (_ssl.CERT_REQUIRED, True))

    def test_links_und_formate(self):
        self.assertTrue(proxmox.instanz_link("h", 8006, "lxc", 100).startswith("https://h:8006/#v1:0:=lxc%2F100"))
        self.assertEqual(proxmox.dauer(0), "aus")
        self.assertEqual(proxmox.dauer(90000), "1 T 1 h")
        self.assertEqual(proxmox.bytes_text(2 << 30), "2,0 GB")

    def test_server_laden_ignoriert_kaputtes(self):
        class Cfg:
            def value(self, k, d=None):
                return json.dumps([dict(name="pve", host="1.2.3.4", port=8006, token_id="root@pam!x"), dict(name="x", host="böse host", port=1, token_id="a")])

        self.assertEqual([s["name"] for s in proxmox.server_laden(Cfg())], ["pve"])


if __name__ == "__main__":
    unittest.main()
