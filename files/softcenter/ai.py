"""KI-Anbindung für die Reparatur verwundbarer Pakete.

Reihenfolge bei „Automatisch“: dein Claude-Abo (Claude Code, `claude -p`, ohne Werkzeuge) → ein API-Schlüssel für Anthropic →
ein API-Schlüssel für einen OpenAI-kompatiblen Dienst → ein lokales Modell (Ollama). Ist nichts davon bereit, bietet die App an,
einen API-Schlüssel einzutragen. Jeder Nutzer verwendet sein eigenes Abo bzw. seinen eigenen Schlüssel.

Schlüssel liegen im Schlüsselbund (libsecret/KWallet über `secret-tool`); fehlt der, in einer Datei, die nur der Benutzer lesen
kann. Sie stehen nie im Klartext in Einstellungen, Protokollen oder Prozesslisten."""
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ANBIETER = [("claude", "Claude-Abo (Claude Code)"), ("anthropic", "Anthropic-API-Schlüssel"),
            ("openai", "OpenAI-kompatibler Dienst (API-Schlüssel)"), ("ollama", "Lokales Modell (Ollama)")]
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_MODELL = "claude-sonnet-5-5"
OPENAI_URL = "https://api.openai.com/v1"
OLLAMA_URL = "http://127.0.0.1:11434"
KEYDIR = Path.home() / ".config" / "visual-death-sysupdate"
SERVICE = "visual-death-sysupdate"


class KiFehler(Exception):
    """Die KI ist nicht erreichbar, nicht angemeldet oder antwortet nicht brauchbar."""


# ---------------------------------------------------------------- Einstellungen und Schlüssel

def einstellung(name, default=""):
    from .common import cfg
    return str(cfg.value("ki/" + name, default) or default)


def speichere_einstellung(name, wert):
    from .common import cfg
    cfg.setValue("ki/" + name, wert)


def _keyfile(name):
    return KEYDIR / f"ki-{name}.key"


def key_backend():
    return "Schlüsselbund" if shutil.which("secret-tool") else "Datei (nur für dich lesbar)"


def key_save(name, wert):
    """Speichert einen Schlüssel. Er geht über die Standardeingabe, nie über die Befehlszeile."""
    wert = (wert or "").strip()
    if not wert:
        raise KiFehler("Kein Schlüssel eingegeben.")
    if shutil.which("secret-tool"):
        r = subprocess.run(["secret-tool", "store", f"--label=Visual Death SysUpdate ({name})", "service", SERVICE, "account", name],
                           input=wert, capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            return
    KEYDIR.mkdir(parents=True, exist_ok=True)
    os.chmod(KEYDIR, 0o700)
    fd = os.open(_keyfile(name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(wert)


def key_load(name):
    if shutil.which("secret-tool"):
        r = subprocess.run(["secret-tool", "lookup", "service", SERVICE, "account", name], capture_output=True, text=True, timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    try:
        return _keyfile(name).read_text().strip()
    except OSError:
        return ""


def key_delete(name):
    if shutil.which("secret-tool"):
        subprocess.run(["secret-tool", "clear", "service", SERVICE, "account", name], capture_output=True, timeout=30)
    try:
        _keyfile(name).unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- Anbieter erkennen

def claude_pfad():
    """Auch dort, wo ~/.local/bin nicht im PATH steht (Dienste)."""
    p = shutil.which("claude")
    if p:
        return p
    lokal = Path.home() / ".local/bin/claude"
    return str(lokal) if lokal.is_file() else None


def claude_status():
    """Leer, wenn Claude Code installiert und angemeldet ist, sonst der Grund."""
    pfad = claude_pfad()
    if not pfad:
        return "Claude Code ist nicht installiert."
    try:
        r = subprocess.run([pfad, "auth", "status", "--json"], capture_output=True, text=True, timeout=20)
        angemeldet = json.loads(r.stdout or "{}").get("loggedIn")
    except (OSError, subprocess.SubprocessError, ValueError):
        return "Claude Code antwortet nicht."
    return "" if angemeldet else "Claude Code ist installiert, aber nicht angemeldet (im Terminal: claude auth login)."


def ollama_modelle(url=OLLAMA_URL, timeout=2):
    """Namen der lokalen Modelle, das größte Code-Modell zuerst. Leer, wenn Ollama nicht läuft."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/tags", timeout=timeout) as r:
            ms = json.load(r).get("models", [])
    except Exception:
        return []
    ms.sort(key=lambda m: ("coder" not in m.get("name", ""), -int(m.get("size") or 0)))
    return [m["name"] for m in ms if m.get("name")]


def status():
    """Liste der Anbieter: (id, Name, bereit?, Hinweis)."""
    res = []
    grund = claude_status()
    res.append(("claude", dict(ANBIETER)["claude"], not grund, grund or "angemeldet, nutzt dein Abo-Kontingent"))
    k = bool(key_load("anthropic"))
    res.append(("anthropic", dict(ANBIETER)["anthropic"], k, "Schlüssel gespeichert" if k else "kein Schlüssel eingetragen"))
    ok = bool(key_load("openai")) and bool(einstellung("openai_modell"))
    res.append(("openai", dict(ANBIETER)["openai"], ok,
                "Schlüssel und Modell gespeichert" if ok else "Schlüssel und Modell fehlen"))
    ms = ollama_modelle()
    res.append(("ollama", dict(ANBIETER)["ollama"], bool(ms), f"läuft, {len(ms)} Modell(e)" if ms else "läuft nicht oder ohne Modelle"))
    return res


def waehle(stat=None):
    """Der Anbieter, der benutzt wird: die feste Wahl, sonst der erste bereite in der Reihenfolge oben. None, wenn keiner bereit ist."""
    stat = stat if stat is not None else status()
    bereit = {i: ok for i, _n, ok, _h in stat}
    fest = einstellung("anbieter", "auto")
    if fest != "auto" and bereit.get(fest):
        return fest
    for i, _n in ANBIETER:
        if bereit.get(i):
            return i
    return None


def name_von(anbieter):
    return dict(ANBIETER).get(anbieter, anbieter or "keine KI")


# ---------------------------------------------------------------- Fragen

def _post(url, kopf, daten, timeout):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise KiFehler("Der Dienst muss über https erreichbar sein (nur lokal ist http erlaubt).")
    req = urllib.request.Request(url, data=json.dumps(daten).encode(), headers={"Content-Type": "application/json", **kopf})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {})
            msg = msg.get("message", "") if isinstance(msg, dict) else str(msg)
        except Exception:
            msg = ""
        raise KiFehler(f"Der Dienst meldet {e.code}: {msg[:200]}") from None
    except Exception as e:
        raise KiFehler(f"Der Dienst ist nicht erreichbar: {e}") from None


def _claude(system, nutzer, timeout):
    pfad = claude_pfad()
    if not pfad:
        raise KiFehler("Claude Code ist nicht installiert.")
    ordner = tempfile.mkdtemp(prefix="sysupdate-ki-")        # leer: kein Projektkontext, keine CLAUDE.md
    befehl = [pfad, "-p", "--no-session-persistence", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
              "--system-prompt", system, "--output-format", "text"]
    if einstellung("modell_claude"):
        befehl += ["--model", einstellung("modell_claude")]
    try:
        r = subprocess.run(befehl, input=nutzer, capture_output=True, text=True, timeout=timeout, cwd=ordner)
    except subprocess.TimeoutExpired:
        raise KiFehler("Claude hat nicht rechtzeitig geantwortet.") from None
    except OSError as e:
        raise KiFehler(f"Claude Code lässt sich nicht starten: {e}") from None
    finally:
        shutil.rmtree(ordner, ignore_errors=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise KiFehler("Claude hat nicht geantwortet: " + (r.stderr.strip() or r.stdout.strip() or f"Code {r.returncode}")[:300])
    return r.stdout.strip()


def _anthropic(system, nutzer, timeout):
    key = key_load("anthropic")
    if not key:
        raise KiFehler("Kein Anthropic-Schlüssel gespeichert.")
    d = _post(ANTHROPIC_URL, {"x-api-key": key, "anthropic-version": "2023-06-01"},
              {"model": einstellung("anthropic_modell", ANTHROPIC_MODELL), "max_tokens": 8000, "system": system,
               "messages": [{"role": "user", "content": nutzer}]}, timeout)
    text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text").strip()
    if not text:
        raise KiFehler("Anthropic hat keine Antwort geliefert.")
    return text


def _openai(system, nutzer, timeout):
    key, modell = key_load("openai"), einstellung("openai_modell")
    if not key or not modell:
        raise KiFehler("Schlüssel oder Modell für den OpenAI-kompatiblen Dienst fehlen.")
    url = einstellung("openai_url", OPENAI_URL).rstrip("/") + "/chat/completions"
    d = _post(url, {"Authorization": "Bearer " + key},
              {"model": modell, "messages": [{"role": "system", "content": system}, {"role": "user", "content": nutzer}]}, timeout)
    try:
        return d["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise KiFehler("Der Dienst hat keine brauchbare Antwort geliefert.") from None


def _ollama(system, nutzer, timeout):
    modelle = ollama_modelle()
    if not modelle:
        raise KiFehler("Ollama läuft nicht oder hat kein Modell.")
    d = _post(OLLAMA_URL + "/api/chat", {}, {"model": einstellung("ollama_modell") or modelle[0], "stream": False,
                                            "options": {"num_ctx": 16384},
                                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": nutzer}]}, timeout)
    text = str(d.get("message", {}).get("content", "")).strip()
    if not text:
        raise KiFehler("Ollama hat nicht geantwortet.")
    return text


def frage(system, nutzer, anbieter=None, timeout=300):
    """Stellt eine Frage ohne Werkzeuge und gibt die Antworttext zurück."""
    anbieter = anbieter or waehle()
    if not anbieter:
        raise KiFehler("Keine KI bereit: Melde Claude Code an, starte Ollama oder trage einen API-Schlüssel ein.")
    return {"claude": _claude, "anthropic": _anthropic, "openai": _openai, "ollama": _ollama}[anbieter](system, nutzer, timeout)
