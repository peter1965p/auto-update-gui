"""Reparatur verwundbarer Pakete: Quelltext holen, Fix finden oder von der KI schreiben lassen, bauen, zur Freigabe vorlegen.

Ablauf (nichts davon braucht root, installiert wird erst nach deiner Freigabe):
  1. Paketrezept (PKGBUILD) aus dem Arch-Gitlab und Upstream-Quelltext holen (`makepkg -od`, als dein Benutzer)
  2. Meldungen des Arch-Sicherheitsteams lesen, darin verlinkte Upstream-Fixes laden
  3. Passt ein Upstream-Fix unverändert (`patch --dry-run`), wird er genommen, ohne KI
  4. Sonst wählt die KI die betroffenen Dateien und schreibt den Fix als Patch; er wird vorab probeweise angewendet
  5. `makepkg -ef` baut das Paket mit dem Patch (samt check()), in einen eigenen Ordner
  6. Du siehst den Diff und das Ergebnis; erst dann läuft `pacman -U` (mit Snapshot, wenn snapper da ist)

Die Version bleibt gleich. Kommt von Arch ein Fix mit höherer Version, ersetzt er das selbst gebaute Paket beim nächsten Update."""
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from . import ai, backend

PKG_NAME = re.compile(r"^[a-z0-9@._+-]+$")
WORK = Path.home() / ".cache" / "visual-death-sysupdate" / "repair"
MARKER = Path.home() / ".local" / "share" / "visual-death-sysupdate" / "selfpatched.json"
GITLAB = "https://gitlab.archlinux.org/archlinux/packaging/packages/"
ARCH_API = "https://archlinux.org/packages/search/json/?name="
AVG_URL = "https://security.archlinux.org/%s.json"
CVE_URL = "https://security.archlinux.org/%s.json"      # je CVE mit Kurzbeschreibung

# Anmelde- und Systembausteine: In der ersten Fassung wird hier nicht repariert. Geht ein Patch schief, startet der Rechner
# nicht mehr oder man kommt nicht mehr hinein. (Geschützte Pakete des Backends gehören ebenfalls dazu.)
EXCLUDE = {"pam", "systemd", "systemd-libs", "openssl", "coreutils", "glibc", "python", "sudo", "shadow",
           "util-linux", "util-linux-libs", "gnutls", "openssh", "bash", "zlib", "xz", "gcc-libs", "linux", "linux-lts", "grub",
           "pacman", "libgcrypt", "libgpg-error", "gnupg", "dbus", "polkit", "mesa", "krb5", "curl", "libcap"}
# Nur Verweise auf Quellcode-Verwaltungen großer Anbieter werden geladen (als Vorlage oder zum direkten Anwenden)
COMMIT_URL = re.compile(r"^https://(github\.com|gitlab\.com|gitlab\.gnome\.org|gitlab\.freedesktop\.org|codeberg\.org|salsa\.debian\.org)"
                        r"/[\w.\-]+(/[\w.\-]+)+/(-/)?commit/[0-9a-f]{7,40}$")
SRC_EXT = (".c", ".h", ".cc", ".cpp", ".hpp", ".cxx", ".py", ".pl", ".pm", ".go", ".rs", ".js", ".lua", ".java", ".sh", ".y", ".l",
           ".in", ".xs", ".m", ".vala", ".ts")
SKIP_DIR = {".git", "test", "tests", "testsuite", "doc", "docs", "po", "m4", "contrib", "examples", "debian", "autom4te.cache"}
MAX_FILES_IN_TREE = 1200
BIG_FILE = 40_000          # größere Dateien schickt die App nicht ganz, sondern die Stellen, die die KI aus einer Funktionsliste wählt
MAX_RANGES = 4
MAX_RANGE_LINES = 350
MAX_PROMPT_FILE = 60_000
MAX_PROMPT_TOTAL = 140_000
MAX_DIFF_FILES = 8
MAX_DIFF_LINES = 500


class Abbruch(Exception):
    """Der Nutzer hat abgebrochen."""


class Fehler(Exception):
    """Ein Schritt ist gescheitert; der Text ist für den Nutzer gedacht."""


class KeinFix(Fehler):
    """Die KI sieht nichts (mehr) zu reparieren. geschlossen: CVEs, bei denen die KI die Lösung im Code belegt hat und die App den
    Beleg im Quelltext nachgeprüft hat. offen: CVEs ohne solchen Beleg. behoben ist nur wahr, wenn alle CVEs belegt sind."""

    def __init__(self, text, cves=(), version="", ki="", geschlossen=(), evidence=""):
        super().__init__(text)
        self.cves, self.version, self.ki, self.evidence = list(cves), version, ki, evidence
        self.geschlossen = sorted(set(geschlossen))
        self.offen = sorted(set(self.cves) - set(self.geschlossen))
        self.behoben = bool(self.geschlossen) and not self.offen


# ---------------------------------------------------------------- Eignung

def eligible(assessment):
    """(darf repariert werden, Grund). Nur ohne Fix im Repo, nicht geschützt und nicht in der Ausschlussliste."""
    it = assessment["item"]
    name = it["name"]
    if it["fix"]:
        return False, "Für dieses Paket gibt es schon ein Update."
    if not PKG_NAME.match(name):
        return False, "Ungültiger Paketname."
    if backend.is_protected(name) or name in EXCLUDE or name.startswith(("linux-", "lib32-", "nvidia")):
        return False, "Anmelde- oder Systembaustein, in dieser Fassung nicht reparierbar."
    return True, ""


def split_version(v):
    """'1:2.3.0-1.1' -> (epoch, pkgver, Hauptteil von pkgrel). Der Zusatz hinter dem Punkt stammt von Rebuilds (z. B. CachyOS)."""
    epoch, _, rest = v.rpartition(":")
    pkgver, _, rel = rest.rpartition("-")
    return epoch or "", pkgver, rel.split(".")[0]


def tag_candidates(epoch, pkgver, rel):
    """Mögliche Tag-Namen im Paket-Repo von Arch (mit und ohne Epoche)."""
    t = f"{pkgver}-{rel}"
    return ([f"{epoch}-{t}", f"{epoch}_{t}", t] if epoch else [t])


# ---------------------------------------------------------------- Netz und Prozesse

def fetch_text(url, limit=200_000, timeout=20):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https":
        raise Fehler("Nur https-Adressen werden geladen.")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read(limit).decode("utf-8", "replace")
    except Exception as e:
        raise Fehler(f"{url} nicht ladbar: {e}") from None


def run(cmd, cwd=None, log=None, timeout=600, env=None, abbruch=None, nice=False):
    """Führt einen Befehl aus (ohne Shell) und gibt (Code, Ausgabe) zurück; Zeilen gehen laufend an log()."""
    e = dict(os.environ)
    e.update(env or {})
    if nice:          # Hintergrundlauf: den Rechner nicht ausbremsen
        cmd = ["nice", "-n", "19"] + list(cmd)
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e,
                         stdin=subprocess.DEVNULL, errors="replace")
    out, start = [], time.time()
    for line in p.stdout:
        out.append(line)
        if log:
            log(line.rstrip())
        if abbruch and abbruch():
            p.kill()
            raise Abbruch()
        if time.time() - start > timeout:
            p.kill()
            raise Fehler(f"Zeitlimit ({timeout} s) überschritten: {' '.join(cmd[:3])} …")
    p.wait()
    return p.returncode, "".join(out)


# ---------------------------------------------------------------- Meldungen und Upstream-Fixes

def installed_newer(installed, affected):
    """True, wenn die installierte Version neuer ist als die letzte, die als betroffen vermerkt ist (mit `vercmp` von pacman).
    Das beweist nicht, dass die Lücke weg ist, ist aber ein starkes Indiz für eine nicht geschlossene Meldung."""
    if not installed or not affected:
        return False
    r = subprocess.run(["vercmp", installed, affected], capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == "1"


def advisories(pkg, tracker_data, fetch=fetch_text, installed=""):
    """Offene Meldungen des Arch-Sicherheitsteams zu einem Paket samt Verweisen:
    [{avg, severity, type, affected, fixed, issues, refs, newer}]; newer: installierte Version neuer als die betroffene."""
    res = []
    for r in tracker_data or []:
        if pkg in r.get("packages", []) and r.get("status") == "Vulnerable":
            refs = []
            try:
                refs = json.loads(fetch(AVG_URL % r["name"])).get("references", [])
            except (Fehler, ValueError, KeyError):
                pass
            descr = {}
            for c in r.get("issues", [])[:6]:
                try:
                    t = json.loads(fetch(CVE_URL % c)).get("description")
                    if isinstance(t, str) and t:
                        descr[c] = t[:400]
                except (Fehler, ValueError, AttributeError):
                    pass
            res.append(dict(avg=r["name"], descr=descr, severity=r.get("severity", ""), type=r.get("type", ""), affected=r.get("affected", ""),
                            fixed=r.get("fixed") or "", issues=r.get("issues", []), refs=[x for x in refs if isinstance(x, str)],
                            newer=installed_newer(installed, r.get("affected", "")) and not r.get("fixed")))
    return res


def upstream_patch_urls(refs):
    """Aus den Verweisen die Commit-Adressen großer Anbieter, als .patch-Adresse."""
    urls = []
    for x in refs:
        x = x.split("#")[0].rstrip("/")
        if COMMIT_URL.match(x) and x + ".patch" not in urls:
            urls.append(x + ".patch")
    return urls


# ---------------------------------------------------------------- Quelltext

def arch_pkgbase(pkg, fetch=fetch_text):
    try:
        res = json.loads(fetch(ARCH_API + urllib.parse.quote(pkg))).get("results", [])
        return res[0]["pkgbase"] if res else pkg
    except (Fehler, ValueError, KeyError, IndexError):
        return pkg


def installed_version(pkg):
    r = subprocess.run(["pacman", "-Q", pkg], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    return r.stdout.split()[1] if r.returncode == 0 and len(r.stdout.split()) == 2 else ""


def clone_packaging(pkgbase, version, dest, log, abbruch=None):
    """Holt das Paketrezept zur installierten Version aus dem Arch-Gitlab; passt kein Tag, den neuesten Stand (mit Hinweis)."""
    url = GITLAB + urllib.parse.quote(pkgbase) + ".git"
    for tag in tag_candidates(*split_version(version)):
        shutil.rmtree(dest, ignore_errors=True)
        code, _ = run(["git", "clone", "-q", "--depth", "1", "--branch", tag, url, str(dest)], log=None, timeout=120, abbruch=abbruch)
        if code == 0:
            log(f"Paketrezept {pkgbase} {tag} geladen.")
            return tag
    shutil.rmtree(dest, ignore_errors=True)
    code, out = run(["git", "clone", "-q", "--depth", "1", url, str(dest)], timeout=120, abbruch=abbruch)
    if code != 0:
        raise Fehler("Das Paketrezept ist im Arch-Gitlab nicht zu finden (kein offizielles Paket?): " + out.strip()[-200:])
    log(f"⚠ Kein Tag für {version} gefunden, es wird der neueste Stand des Paketrezepts verwendet.")
    return ""


def _tail(out, n=4):
    """Die letzten Zeilen einer Ausgabe, bevorzugt die mit Fehlermeldungen (sauber an Zeilengrenzen geschnitten)."""
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    err = [l for l in lines if re.search(r"FEHLER|ERROR|Schwerwiegend|fatal", l, re.I)]
    return " | ".join((err or lines)[-n:])[-400:]


SIG_EXT = (".sig", ".asc", ".sign")


def pinned_sources(pkgdir):
    """True, wenn jede Quelle außer den Signaturdateien im Paketrezept eine feste Prüfsumme hat (nicht SKIP). Dann bürgt die Prüfsumme,
    die das Arch-Team nach der Signaturprüfung eingetragen hat, für denselben Quelltext. Bei Git-Quellen o. ä. ohne Prüfsumme: False."""
    r = subprocess.run(["makepkg", "--printsrcinfo"], cwd=pkgdir, capture_output=True, text=True)
    if r.returncode != 0:
        return False
    src, sums = [], {}
    for line in r.stdout.splitlines():
        k, _, v = line.strip().partition(" = ")
        if k == "source":
            src.append(v)
        elif k.endswith("sums") and "_" not in k:
            sums.setdefault(k, []).append(v)
    return any(len(vals) == len(src) and all(vals[n] != "SKIP" for n, x in enumerate(src)
                                             if not x.split("::")[-1].split("?")[0].endswith(SIG_EXT)) for vals in sums.values())


def extract_source(pkgdir, log, skip_pgp=False, abbruch=None, nice=False):
    """`makepkg -od`: Quelltext laden, Prüfsummen prüfen, entpacken. Führt das PKGBUILD (prepare) als dein Benutzer aus.
    skip_pgp: True überspringt die Signaturprüfung; "auto" nur, wenn der Schlüssel fehlt und alle Quellen feste Prüfsummen haben."""
    base = ["makepkg", "-od", "--noprogressbar", "--noconfirm"]
    code, out = run(base + (["--skippgpcheck"] if skip_pgp is True else []), cwd=pkgdir, log=log, timeout=900, abbruch=abbruch, nice=nice)
    pgp = re.search(r"PGP|öffentlicher Schlüssel|public key", out, re.I)
    if code != 0 and pgp and skip_pgp == "auto" and pinned_sources(pkgdir):
        log("Signaturschlüssel fehlt. Alle Quellen haben feste Prüfsummen im Paketrezept von Arch, weiter ohne Signaturprüfung.")
        code, out = run(base + ["--skippgpcheck"], cwd=pkgdir, log=log, timeout=900, abbruch=abbruch, nice=nice)
    if code != 0:
        raise Fehler(("Die Signatur des Quelltexts ließ sich nicht prüfen (Schlüssel fehlt). Du kannst die Signaturprüfung "
                      "überspringen, die Prüfsummen bleiben aktiv." if pgp else "Quelltext holen gescheitert: " + _tail(out)))
    src = Path(pkgdir) / "src"
    dirs = [d for d in src.iterdir() if d.is_dir()] if src.is_dir() else []
    if not dirs:
        raise Fehler("Im entpackten Quelltext gibt es keinen Ordner (Paket baut aus einem Archiv ohne Unterordner?).")
    return max(dirs, key=lambda d: sum(1 for _ in d.rglob("*")))


def file_tree(srcdir):
    """Relative Pfade der Quelltext-Dateien (ohne Tests und Doku) für die Dateiwahl der KI."""
    srcdir = Path(srcdir)
    res = []
    for root, dirs, files in os.walk(srcdir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIR)
        for f in sorted(files):
            if f.endswith(SRC_EXT):
                p = Path(root, f)
                res.append(f"{p.relative_to(srcdir)} ({p.stat().st_size // 1024 + 1} KB)")
                if len(res) >= MAX_FILES_IN_TREE:
                    return res
    return res


def safe_path(srcdir, rel):
    """Der Pfad als Path, wenn er eine Datei innerhalb von srcdir ist, sonst None."""
    p = (Path(srcdir) / rel.strip().split(" (")[0]).resolve()
    root = Path(srcdir).resolve()
    return p if p.is_file() and (root == p or root in p.parents) else None


# ---------------------------------------------------------------- KI-Schritte

SYSTEM_SELECT = ("You are a security engineer. Given an Arch Linux security advisory and the file list of a package's source tree, "
                 "name the files that most likely contain the vulnerable code. Answer with JSON only: "
                 '{"files": ["relative/path", ...]} with at most 6 paths copied exactly from the list.')
SYSTEM_PATCH = ("You are a careful security engineer fixing a vulnerability in an open-source package. You get the advisory, "
                "optionally an upstream fix as a template, and the source files or excerpts. Three possible answers:\n"
                "1. The flaw is present in the code shown: write the smallest possible fix as a unified diff that applies with `patch -p1` "
                "from the source root (paths like a/src/file.c and b/src/file.c). Copy context lines exactly from the files shown. Do not "
                "touch build files, tests or unrelated code. Output only the diff in one ```diff block, no explanation. You must fix a flaw "
                "that is present; the result is a rebuilt, patched current version.\n"
                "2. The code shown already contains the fix, or the described flaw does not exist in it (the advisory may be stale, "
                "especially when the installed version is newer than the last affected one): answer ALREADY_FIXED on the first line, then "
                "for EACH CVE of the advisory a section that starts with 'CVE-XXXX-NNNN:' and one sentence why, followed by a ``` block "
                "quoting VERBATIM the code lines that fix THAT CVE (you may use ... between lines). The app checks that these lines really "
                "exist in the source. A CVE you cannot prove from the code shown gets the section 'CVE-XXXX-NNNN: NOT_CONFIRMED: why' "
                "and no code block; 'probably fixed' is not a proof.\n"
                "3. The relevant code is not in the material shown, so you can neither fix nor confirm: answer NO_FIX: one sentence why.\n"
                "Never invent a flaw to have something to fix, and never claim a fix you cannot quote.")


def advisory_text(pkg, version, advs):
    lines = [f"Package: {pkg} {version}"]
    for a in advs:
        lines.append(f"- {a['avg']} ({a['severity']}, {a['type']}), last version marked affected: {a['affected']}, "
                     f"fixed version recorded: {a['fixed'] or 'none'}, issues: {', '.join(a['issues'])}"
                     + (f" -- NOTE: the installed version {version} is NEWER than the last affected one, the entry may be stale" if a.get("newer") else ""))
        lines += [f"  {c}: {t}" for c, t in a.get("descr", {}).items()]
        lines += [f"  reference: {r}" for r in a["refs"][:8]]
    return "\n".join(lines)


def parse_files(text, srcdir):
    """Aus der KI-Antwort (JSON) die gültigen Dateien innerhalb des Quelltexts, höchstens sechs."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        wanted = json.loads(m.group(0)).get("files", []) if m else []
    except ValueError:
        wanted = []
    res = []
    for w in wanted if isinstance(wanted, list) else []:
        p = safe_path(srcdir, str(w))
        if p and p not in res:
            res.append(p)
    return res[:6]


def extract_diff(text):
    """Der Diff aus der KI-Antwort (im ```diff-Block oder roh). None bei NO_FIX oder wenn keiner da ist."""
    if re.match(r"\s*(NO_FIX|ALREADY_FIXED)", text):
        return None
    m = re.search(r"```(?:diff|patch)?\s*\n(.*?)```", text, re.S)
    diff = m.group(1) if m else text
    i = diff.find("--- ")
    if i < 0 or "+++ " not in diff:
        return None
    return diff[i:].rstrip() + "\n"


def _norm(t):
    return re.sub(r"\s+", " ", t).strip()


def evidence_lines(text):
    """Die zitierten Codezeilen aus der Antwort ALREADY_FIXED (im ```-Block, ohne '...' und ohne Kurzzeilen wie '{')."""
    m = re.search(r"```[\w+-]*\s*\n(.*?)```", text, re.S)
    if not m:
        return []
    res = []
    for l in m.group(1).splitlines():
        l = l.strip()
        if l and l.strip(".… ") and len(_norm(l)) >= 12:
            res.append(_norm(l))
    return res


def verify_evidence(text, files):
    """True, wenn mindestens eine Zeile zitiert ist und alle zitierten Zeilen (ohne Leerraum-Unterschiede) im Quelltext der gewählten
    Dateien stehen. So muss man der KI das „schon behoben“ nicht glauben."""
    lines = evidence_lines(text)
    if not lines:
        return False
    hay = _norm(" ".join(Path(p).read_text(errors="replace") for p in files))
    return all(l in hay for l in lines)


def cve_sections(text):
    """Zerlegt die Antwort ALREADY_FIXED in {CVE: Abschnitt}."""
    parts = re.split(r"(?m)^[ \t*#-]*(CVE-\d{4}-\d+)\s*:", text)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def confirmed_cves(text, files, cves):
    """Die CVEs, deren Abschnitt Codezeilen zitiert, die alle im Quelltext stehen (und nicht NOT_CONFIRMED sind). Ohne CVE-Abschnitte
    zählt ein einzelner geprüfter Beleg nur, wenn die Meldung genau eine CVE hat."""
    secs = cve_sections(text)
    if not secs:
        return set(cves) if len(set(cves)) == 1 and verify_evidence(text, files) else set()
    return {c for c, t in secs.items() if c in cves and "NOT_CONFIRMED" not in t and verify_evidence(t, files)}


def check_diff(diff, srcdir):
    """Prüft einen Diff: Dateien nur im Quelltext, nicht zu groß, kein Binärpatch. Gibt eine Fehlermeldung oder '' zurück."""
    files = re.findall(r"^\+\+\+ (\S+)", diff, re.M)
    if not files:
        return "Der Diff enthält keine Datei."
    if len(files) > MAX_DIFF_FILES:
        return f"Der Diff ändert {len(files)} Dateien, erlaubt sind {MAX_DIFF_FILES}."
    for f in files:
        rel = re.sub(r"^[ab]/", "", f)
        if rel.startswith("/") or ".." in Path(rel).parts or rel == "/dev/null":
            return f"Unzulässiger Pfad im Diff: {f}"
        if Path(rel).name in ("PKGBUILD", ".SRCINFO") or rel.startswith(".git/"):
            return f"Der Diff darf {rel} nicht ändern."
    if re.search(r"^GIT binary patch", diff, re.M):
        return "Binäre Änderungen sind nicht erlaubt."
    if sum(1 for l in diff.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---"))) > MAX_DIFF_LINES:
        return f"Der Diff ändert mehr als {MAX_DIFF_LINES} Zeilen."
    return ""


def try_patch(srcdir, diff, apply=False):
    """Wendet einen Diff probeweise (apply=False) oder wirklich an. Rückgabe: (ok, Ausgabe)."""
    f = Path(srcdir) / ".sysupdate-fix.patch"
    f.write_text(diff)
    try:
        cmd = ["patch", "-p1", "--forward", "--batch", "-d", str(srcdir), "-i", str(f)] + ([] if apply else ["--dry-run"])
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    finally:
        f.unlink(missing_ok=True)


SYSTEM_RANGES = ("You are a security engineer. Some source files are too large to show in full. For each file you get an outline of "
                 "its functions as 'line: signature'. Pick the functions most likely to contain the vulnerable code described in the "
                 "advisory. Answer with JSON only: "
                 '{"ranges": [{"file": "path", "start": 120, "end": 380}, ...]} with at most 4 ranges per file, each at most 350 lines, '
                 "covering whole functions (start at the signature line, end after the closing brace).")
FUNC_LINE = re.compile(r"^(?:[A-Za-z_][\w\s\*]*[\s\*][A-Za-z_]\w*\s*\(|\s*(?:async\s+)?(?:def|func|function|fn)\s+\w+|sub\s+\w+)")


def outline(path, limit=700):
    """Funktionsliste einer Quelltext-Datei als 'Zeile: Kopfzeile' (für Dateien, die zu groß zum Mitschicken sind)."""
    res = []
    for n, line in enumerate(Path(path).read_text(errors="replace").splitlines(), 1):
        if FUNC_LINE.match(line) and not line.rstrip().endswith(";") and not line.lstrip().startswith(("#", "if ", "while ", "return ")):
            res.append(f"{n}: {line.strip()[:120]}")
            if len(res) >= limit:
                break
    return res


def parse_ranges(text, srcdir, files):
    """Aus der KI-Antwort die Zeilenbereiche je Datei: {Path: [(von, bis)]}. Nur Dateien aus `files`, begrenzt und zusammengefasst."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        wanted = json.loads(m.group(0)).get("ranges", []) if m else []
    except ValueError:
        wanted = []
    res = {}
    allowed = {p.resolve(): p for p in files}
    for r in wanted if isinstance(wanted, list) else []:
        try:
            p = safe_path(srcdir, str(r["file"]))
            a, b = int(r["start"]), int(r["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not p or p.resolve() not in allowed or b < a:
            continue
        key = allowed[p.resolve()]
        res.setdefault(key, [])
        if len(res[key]) < MAX_RANGES:
            res[key].append((max(1, a - 5), min(b + 5, a + MAX_RANGE_LINES)))
    for k, v in res.items():
        v.sort()
        merged = []
        for a, b in v:
            if merged and a <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        res[k] = merged
    return res


def sections_for(srcdir, files, ranges):
    """Die Abschnitte für den Patch-Auftrag: kleine Dateien ganz, große nur in den gewählten Bereichen (ohne Bereiche: der Anfang)."""
    root, res = Path(srcdir).resolve(), []
    for p in files:
        text = p.read_text(errors="replace")
        rel = p.relative_to(root)
        if len(text) <= BIG_FILE:
            res.append((str(rel), text))
        elif ranges.get(p):
            lines = text.splitlines()
            for a, b in ranges[p]:
                res.append((f"{rel}, lines {a}-{min(b, len(lines))} (excerpt)", "\n".join(lines[a - 1:b])))
        else:
            res.append((f"{rel} (first part only)", text[:MAX_PROMPT_FILE]))
    return res


def prompt_patch(advtext, sections, template=""):
    parts, total = [advisory_text_header(advtext)], 0
    if template:
        parts.append("Upstream fix (template, may not apply as is):\n```diff\n" + template[:40_000] + "\n```")
    for label, body in sections:
        total += len(body)
        if total > MAX_PROMPT_TOTAL:
            break
        parts.append(f"=== {label} ===\n{body}")
    return "\n\n".join(parts)


def advisory_text_header(advtext):
    return "Security advisory:\n" + advtext


# ---------------------------------------------------------------- Bauen und Freigabe

def build(pkgdir, outdir, log, nocheck=False, abbruch=None, nice=False):
    """`makepkg -ef`: baut mit dem gepatchten Quelltext (prepare() wird übersprungen). Gibt den Pfad des Pakets zurück."""
    Path(outdir).mkdir(parents=True, exist_ok=True)
    cmd = ["makepkg", "-ef", "--noprogressbar", "--noconfirm"] + (["--nocheck"] if nocheck else [])
    code, out = run(cmd, cwd=pkgdir, log=log, timeout=3600, env={"PKGDEST": str(outdir)}, abbruch=abbruch, nice=nice)
    if code != 0:
        marker = next((m for m in ("Fehlende Abhängigkeiten", "Missing dependencies") if m in out), None)
        miss = re.findall(r"->\s*([a-z0-9@._+-]+)", out.split(marker)[-1]) if marker else []
        if miss:
            raise Fehler("Es fehlen Bauabhängigkeiten: " + ", ".join(miss) + ". Installieren (mit deiner Bestätigung): sudo pacman -S --needed --asdeps "
                         + " ".join(miss))
        raise Fehler("Bauen oder Prüfen gescheitert: " + _tail(out))
    pk = sorted(Path(outdir).glob("*.pkg.tar.*"), key=lambda p: p.stat().st_mtime)
    pk = [p for p in pk if not p.name.endswith(".sig") and "-debug-" not in p.name]
    if not pk:
        raise Fehler("Es ist kein Paket entstanden.")
    return pk[-1]


def install_command(pkgfile, pkg):
    """Der Befehl für die Installation: Schnappschuss (wenn snapper da ist), dann pacman -U."""
    q = shlex.quote(str(pkgfile))
    snap = f"(sudo snapper -c root create -d {shlex.quote('SysUpdate: Reparatur ' + pkg)} || true) && " if shutil.which("snapper") else ""
    return snap + f"sudo pacman -U {q}"


def mark(pkg, version, source, ki, pkgfile, marker=None):
    """Merkt sich lokal, dass ein Paket selbst gepatcht wurde (arch-audit zeigt es weiter als verwundbar, es prüft nur Versionen)."""
    marker = Path(marker or MARKER)
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError):
        data = {}
    data[pkg] = dict(version=version, date=datetime.now().strftime("%Y-%m-%d"), source=source, ki=ki, file=str(pkgfile))
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(data, indent=1))


CLOSED = Path.home() / ".local" / "share" / "visual-death-sysupdate" / "geschlossen.json"


def _load(path):
    try:
        d = json.loads(Path(path).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_closed(pkg, version, cves, reason, ki, evidence, closed=None):
    """Merkt sich: Die KI hat belegt, dass die Meldung(en) zu diesem Paket in dieser Version schon geschlossen sind."""
    path = Path(closed or CLOSED)
    data = _load(path)
    alt = data.get(pkg, {})
    if alt.get("version") == version:        # dieselbe Version: früher belegte CVEs bleiben belegt
        cves = set(cves) | set(alt.get("cves", []))
    data[pkg] = dict(version=version, cves=sorted(set(cves)), date=datetime.now().strftime("%Y-%m-%d"), reason=reason[:600],
                     ki=ki, evidence=evidence[:1500])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))


def unmark_closed(pkg, closed=None):
    path = Path(closed or CLOSED)
    data = _load(path)
    if data.pop(pkg, None) is not None:
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False))


def split_closed(items, closed=None, installed=None):
    """Teilt die Liste von arch-audit in (offene, geschlossene). Als geschlossen gilt ein Paket nur, wenn dieselbe Version installiert
    ist und alle seine CVEs vom Beleg abgedeckt sind. Eine neue Version oder eine neue CVE macht es wieder offen.
    Rückgabe der geschlossenen: [{item, info}]."""
    data = _load(closed or CLOSED)
    installed = installed or installed_version
    open_, shut = [], []
    for it in items:
        e = data.get(it["name"])
        if e and not it["fix"] and set(it["cves"]) <= set(e.get("cves", [])) and e.get("version") == installed(it["name"]):
            shut.append(dict(item=it, info=e))
        else:
            open_.append(it)
    return open_, shut


def marked(pkg, marker=None):
    """Angaben zu einem selbst gepatchten Paket, sonst None. Nur gültig, solange dieselbe Version installiert ist."""
    try:
        d = json.loads(Path(marker or MARKER).read_text()).get(pkg)
    except (OSError, ValueError):
        return None
    return d if d and d.get("version") == installed_version(pkg) else None


# ---------------------------------------------------------------- Ganzer Ablauf

def repair(pkg, tracker_data, log, step, anbieter=None, skip_pgp=False, abbruch=None, nocheck=False, nice=False):
    """Führt Schritt 1 bis 5 aus. Rückgabe: dict(diff, pkgfile, source, ki, version). Wirft Fehler/Abbruch/ai.KiFehler."""
    version = installed_version(pkg)
    if not version:
        raise Fehler(f"{pkg} ist nicht installiert.")
    WORK.mkdir(parents=True, exist_ok=True)
    work = WORK / f"{pkg}-{time.strftime('%Y%m%d-%H%M%S')}"
    pkgdir = work / "pkg"
    step("Paketrezept holen")
    clone_packaging(arch_pkgbase(pkg), version, pkgdir, log, abbruch)
    step("Quelltext holen")
    srcdir = extract_source(pkgdir, log, skip_pgp, abbruch, nice)
    log(f"Quelltext: {srcdir.name}")
    step("Sicherheitsmeldungen lesen")
    advs = advisories(pkg, tracker_data, installed=version)
    if not advs:
        raise Fehler("Zu diesem Paket gibt es keine offene Meldung des Sicherheitsteams.")
    advtext = advisory_text(pkg, version, advs)
    log(advtext)
    urls = upstream_patch_urls([r for a in advs for r in a["refs"]])
    diff, source, ki = None, "", ""
    templates = []
    step("Upstream-Fix suchen")
    for u in urls[:4]:
        try:
            t = fetch_text(u)
        except Fehler as e:
            log(str(e))
            continue
        if check_diff(t, srcdir):
            templates.append(t)             # passt nicht in die Grenzen (Tests, viele Dateien): nur als Vorlage
            continue
        ok, out = try_patch(srcdir, t)
        if ok:
            diff, source = t, "Upstream-Fix " + u.rsplit("/", 1)[-1].removesuffix(".patch")[:12]
            log(f"Upstream-Fix {u} passt unverändert.")
            break
        templates.append(t)
        log(f"Upstream-Fix {u} passt nicht unverändert.")
    if diff is None:
        anbieter = anbieter or ai.waehle()
        if not anbieter:
            raise ai.KiFehler("Keine KI bereit.")
        ki = ai.name_von(anbieter)
        step(f"KI wählt die betroffenen Dateien ({ki})")
        tree = file_tree(srcdir)
        antwort = ai.frage(SYSTEM_SELECT, advisory_text_header(advtext) + "\n\nFiles:\n" + "\n".join(tree), anbieter)
        files = parse_files(antwort, srcdir)
        if not files:
            raise Fehler("Die KI hat keine passenden Dateien benannt.")
        log("Dateien: " + ", ".join(str(p.relative_to(srcdir.resolve())) for p in files))
        step("KI schreibt den Fix")
        template = templates[0] if templates else ""
        big = [p for p in files if p.stat().st_size > BIG_FILE]
        cves = [c for a in advs for c in a["issues"]]
        bestaetigt = set()                   # CVEs, die die KI belegt hat und die App im Quelltext wiederfand
        gezeigt, hinweis = {}, ""            # schon gezeigte Bereiche je Datei und die Begründung der KI aus der Runde davor
        for runde in (1, 2):                 # Runde 2 nur, wenn die KI in Runde 1 die Stelle nicht im gezeigten Material hatte
            ranges = {}
            if big:
                step("KI wählt die Stellen in großen Dateien" + (" (zweite Runde)" if runde == 2 else ""))
                ol = "\n\n".join(f"=== {p.relative_to(srcdir.resolve())} ===\n" + "\n".join(outline(p)) for p in big)
                frage = advisory_text_header(advtext) + "\n\n" + ol
                if runde == 2:
                    frage += ("\n\nYour first selection did not contain the code needed for every CVE. " + hinweis[:600] + "\nThese ranges were "
                              "already shown, do NOT pick them again: " + "; ".join(f"{p.relative_to(srcdir.resolve())} {a}-{b}" for p, rs in gezeigt.items() for a, b in rs)
                              + "\nPick different functions.")
                ranges = parse_ranges(ai.frage(SYSTEM_RANGES, frage, anbieter), srcdir, big)
                for p, rs in ranges.items():
                    gezeigt.setdefault(p, []).extend(rs)
                log("Stellen: " + "; ".join(f"{p.name} {a}-{b}" for p, rs in ranges.items() for a, b in rs))
            nachricht = prompt_patch(advtext, sections_for(srcdir, files, ranges), template)
            fehlt = False
            for versuch in (1, 2):
                if abbruch and abbruch():
                    raise Abbruch()
                text = ai.frage(SYSTEM_PATCH, nachricht, anbieter)
                d = extract_diff(text)
                if d is None:
                    if re.match(r"\s*ALREADY_FIXED", text):
                        conf = confirmed_cves(text, files, cves)
                        bestaetigt |= conf
                        reason = re.sub(r"^\s*ALREADY_FIXED:?\s*", "", text.strip())
                        offen = sorted(set(cves) - bestaetigt)
                        if offen and runde == 1 and big:
                            hinweis = ("Confirmed fixed so far: " + ", ".join(sorted(bestaetigt)) + ". Not confirmed: " + ", ".join(offen)
                                       + ". You said: " + reason[:300])
                            log("Belegt: " + (", ".join(sorted(bestaetigt)) or "nichts") + ". Noch offen: " + ", ".join(offen))
                            fehlt = True
                            break
                        if offen:
                            reason += ("\n\nNicht belegt (bleiben offen): " + ", ".join(offen))
                        raise KeinFix(reason[:1200], cves=cves, version=version, ki=ki, geschlossen=bestaetigt,
                                      evidence="\n".join(evidence_lines(text)))
                    hinweis = re.sub(r"^\s*NO_FIX:?\s*", "", text.strip())
                    if runde == 1 and big:
                        log("Die KI hatte die Stelle nicht im Material: " + hinweis[:200])
                        fehlt = True
                        break
                    raise KeinFix(hinweis[:700], cves=cves, version=version, ki=ki, geschlossen=bestaetigt)
                grund = check_diff(d, srcdir)
                ok, out = (False, grund) if grund else try_patch(srcdir, d)
                if ok:
                    diff, source = d, "KI-Patch"
                    break
                log(f"Patch nicht brauchbar (Versuch {versuch}): {out[:300]}")
                nachricht += f"\n\nYour previous diff failed:\n{out[:1500]}\nFix the diff (exact context lines, correct paths) and answer again."
            if diff is not None or not fehlt:
                break
        if diff is None:
            raise Fehler("Die KI konnte keinen anwendbaren Patch liefern.")
    step("Patch anwenden")
    ok, out = try_patch(srcdir, diff, apply=True)
    if not ok:
        raise Fehler("Der Patch ließ sich nicht anwenden: " + out[:300])
    step("Paket bauen und prüfen")
    pkgfile = build(pkgdir, work / "out", log, nocheck, abbruch, nice)
    log(f"Paket gebaut: {pkgfile.name}")
    return dict(diff=diff, pkgfile=pkgfile, source=source, ki=ki, version=version, work=work)
