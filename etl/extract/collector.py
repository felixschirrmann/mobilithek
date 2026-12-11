"""Sammler (Extract): ruft alle Mobilithek-Abonnements ab und speichert jedes Paket unverändert.

Aufruf (im Projektordner):
    python etl/extract/collector.py --once     # ein Durchlauf (für die geplante Aufgabe, jede Minute)
    python etl/extract/collector.py            # Dauerschleife, alle 60 s

Ablage:
    db/1_bronze/pakete/<abo>/YYYY/MM/DD/<UTC-Zeitstempel>.json.gz   Rohdaten (+ .meta.json)
    db/1_bronze/abrufe/polls.csv                                   eine Zeile pro Abrufversuch
    db/1_bronze/_state/<abo>.json                                  ETag / Last-Modified je Abo
    db/1_bronze/_state/config.last_good.toml                       letzte gültige Konfiguration
    logs/collector.log                                             Fehler, Warnungen, Starts

Ablauf je Lauf: Abos werden parallel abgerufen (client.parallel, Standard 16). Jedes Abo wird
so lange abgefragt, bis nichts Neues mehr kommt (Puffer leeren), höchstens client.max_per_run
Pakete und bis client.drain_seconds nach Laufbeginn.

Dauerabruf (nur Schleifenbetrieb, nicht mit --once): für Betreiber, die schneller veröffentlichen,
als der Minutenlauf abholen kann (#42). Ein Abo im Dauerabruf läuft nicht im Minutentakt, sondern in
eigenen Threads ohne Pause, solange Pakete kommen; erst bei 204/304 wartet der Thread
client.dauerabruf_pause_seconds (Standard 30). `gleichzeitig = n` (1-4) startet n Threads je Abo.
    Automatisch: Endet ein Abo client.auto_ein_laeufe Minutenläufe in Folge (Standard 3) ohne 204/304
    und mit mindestens 2 Paketen, kommt es in den Dauerabruf; nach client.auto_aus_leer leeren
    Antworten in Folge (Standard 10, mit Pause also ca. 5 min) zurück in den Minutentakt.
    `dauerabruf = true` am Abo: immer Dauerabruf. `dauerabruf = false`: nie. Ohne Angabe: automatisch.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import logging
import os
import ssl
import sys
import tempfile
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from requests.adapters import HTTPAdapter

BASE = Path(__file__).resolve().parents[2]   # Projektordner (etl/extract/collector.py)
CONFIG = BASE / "config" / "config.toml"
BRONZE_ROOT = BASE / "db" / "1_bronze"
PAKETE = BRONZE_ROOT / "pakete"
POLLS = BRONZE_ROOT / "abrufe" / "polls.csv"
STATE = BRONZE_ROOT / "_state"
LOGS = BASE / "logs"

log = logging.getLogger("collector")


# ---------------------------------------------------------------- Konfiguration
LAST_GOOD = STATE / "config.last_good.toml"


def validate_config(cfg: dict) -> None:
    subs = cfg.get("subscription", [])
    if not subs:
        raise ValueError("keine [[subscription]]-Blöcke")
    for key in ("name", "id", "kind"):
        missing = [i + 1 for i, s in enumerate(subs) if key not in s]
        if missing:
            raise ValueError(f"Abo-Block {missing} ohne '{key}'")
    for key in ("name", "id"):
        vals = [str(s[key]) for s in subs]
        dup = sorted({v for v in vals if vals.count(v) > 1})
        if dup:
            raise ValueError(f"doppelte {key}: {', '.join(dup)}")
    bad = [s["name"] for s in subs if s["kind"] not in ("dynamic", "static")]
    if bad:
        raise ValueError(f"kind muss 'dynamic' oder 'static' sein: {', '.join(bad)}")
    for key in ("enabled", "dauerabruf"):
        bad = [s["name"] for s in subs if not isinstance(s.get(key, True), bool)]
        if bad:
            raise ValueError(f"{key} muss true oder false sein: {', '.join(bad)}")
    bad = [s["name"] for s in subs if s.get("gleichzeitig", 1) not in (1, 2, 3, 4)]
    if bad:
        raise ValueError(f"gleichzeitig muss 1 bis 4 sein: {', '.join(bad)}")


def load_config() -> dict:
    """config.toml lesen und prüfen. Bei Fehler mit der letzten gültigen Fassung weitersammeln."""
    if not CONFIG.exists() and not LAST_GOOD.exists():
        sys.exit("config/config.toml fehlt. Bitte config/config.example.toml kopieren und anpassen.")
    try:
        raw = CONFIG.read_bytes()
        cfg = tomllib.loads(raw.decode("utf-8"))
        validate_config(cfg)
    except Exception as e:
        if not LAST_GOOD.exists():
            raise
        log.error("config.toml fehlerhaft (%s: %s) - verwende letzte gültige Fassung", type(e).__name__, e)
        return tomllib.loads(LAST_GOOD.read_text(encoding="utf-8"))
    if not LAST_GOOD.exists() or LAST_GOOD.read_bytes() != raw:
        LAST_GOOD.parent.mkdir(parents=True, exist_ok=True)
        LAST_GOOD.write_bytes(raw)
    return cfg


DPAPI_FILE = BASE / "secrets" / "p12-password.dpapi"


def dpapi_decrypt(blob: bytes) -> bytes:
    """Windows DPAPI (CurrentUser) entschlüsseln – nur derselbe Windows-Benutzer auf diesem Rechner kann das."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(blob, len(blob))
    inp, out = BLOB(len(blob), buf), BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI-Entschlüsselung fehlgeschlagen (anderer Benutzer oder Rechner?)")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def load_password() -> bytes:
    """Reihenfolge: Umgebungsvariable MOBILITHEK_P12_PASSWORD -> systemd-Credential (Linux-VM,
    vm/setup_passwort.sh) -> DPAPI-Datei (Windows, scripts/setup_passwort.ps1)."""
    pw = os.environ.get("MOBILITHEK_P12_PASSWORD")
    cred = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/nonexistent")) / "p12-password"
    if pw is None and cred.exists():
        pw = cred.read_text(encoding="utf-8").rstrip("\r\n")
    if pw is None and DPAPI_FILE.exists():
        # Format von PowerShell ConvertFrom-SecureString: Hex-codierter DPAPI-Blob eines UTF-16-Strings
        blob = bytes.fromhex(DPAPI_FILE.read_text(encoding="ascii").strip())
        pw = dpapi_decrypt(blob).decode("utf-16-le")
    if pw is None:
        sys.exit("Kein Zertifikatspasswort: scripts/setup_passwort.ps1 ausführen.")
    return pw.encode("utf-8")


# ---------------------------------------------------------------- mTLS
class SSLContextAdapter(HTTPAdapter):
    def __init__(self, ctx: ssl.SSLContext, **kw):
        self._ctx = ctx
        super().__init__(**kw)

    def init_poolmanager(self, *a, **kw):
        kw["ssl_context"] = self._ctx
        return super().init_poolmanager(*a, **kw)


def build_ssl_context(p12_path: Path, password: bytes) -> ssl.SSLContext:
    """PKCS#12 in einen SSL-Kontext laden. Der Schlüssel liegt nur kurz und verschlüsselt auf der Platte."""
    key, cert, extra = pkcs12.load_key_and_certificates(p12_path.read_bytes(), password)
    ctx = ssl.create_default_context()
    with tempfile.TemporaryDirectory() as tmp:
        cert_file = Path(tmp) / "cert.pem"
        key_file = Path(tmp) / "key.pem"
        chain = cert.public_bytes(serialization.Encoding.PEM)
        for c in extra or []:
            chain += c.public_bytes(serialization.Encoding.PEM)
        cert_file.write_bytes(chain)
        key_file.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.BestAvailableEncryption(password),
            )
        )
        ctx.load_cert_chain(cert_file, key_file, password=password)
    return ctx


_local = threading.local()


def get_session(ctx: ssl.SSLContext) -> requests.Session:
    """Eine Session je Thread (requests.Session ist nicht garantiert threadsicher)."""
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.mount("https://", SSLContextAdapter(ctx))
        s.headers["Accept-Encoding"] = "gzip"
        _local.session = s
    return s


# ---------------------------------------------------------------- Zustand
_abo_locks: dict[str, threading.Lock] = {}
_abo_locks_lock = threading.Lock()


def abo_lock(name: str) -> threading.Lock:
    """Eine Sperre je Abo: Zustand und Paketdateien, wenn mehrere Threads dasselbe Abo abrufen."""
    with _abo_locks_lock:
        return _abo_locks.setdefault(name, threading.Lock())


def read_state(name: str) -> dict:
    p = STATE / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def write_state(name: str, state: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = STATE / f"{name}.json.{threading.get_ident()}.tmp"
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(STATE / f"{name}.json")


def _etag_zeit(etag: str | None) -> datetime | None:
    """ETag der Mobilithek ist die Veröffentlichungszeit, z. B. "Fri, 11 Dec 2026 09:16:47.973 GMT"."""
    try:
        return datetime.strptime(etag.strip('"'), "%a, %d %b %Y %H:%M:%S.%f GMT")
    except (AttributeError, ValueError):
        return None


_poll_lock = threading.Lock()


def log_poll(row: dict) -> None:
    with _poll_lock:  # mehrere Threads schreiben in dieselbe Datei
        POLLS.parent.mkdir(parents=True, exist_ok=True)
        new = not POLLS.exists()
        with open(POLLS, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["ts_utc", "name", "http", "bytes", "ms", "file", "error"])
            if new:
                w.writeheader()
            w.writerow(row)
        print(f"{row['ts_utc']}  {row['name']:<16} HTTP {row['http'] or '-':<4} {row['bytes']:>9} Bytes  "
              f"{row['error']}", flush=True)


# ---------------------------------------------------------------- Abruf
def poll(ctx: ssl.SSLContext, cfg: dict, sub: dict) -> int | None:
    """Ein Abruf. Rückgabe: HTTP-Status (None bei Netzwerkfehler)."""
    name, sid = sub["name"], str(sub["id"])
    url = cfg["client"]["url_template"].format(id=sid)
    with abo_lock(name):
        state = read_state(name)
    headers = {}
    if state.get("etag"):
        headers["If-None-Match"] = state["etag"]
    if state.get("last_modified"):
        headers["If-Modified-Since"] = state["last_modified"]

    now = datetime.now(timezone.utc)
    row = {"ts_utc": now.isoformat(timespec="seconds"), "name": name, "http": "", "bytes": 0,
           "ms": 0, "file": "", "error": ""}
    t0 = time.monotonic()
    try:
        r = get_session(ctx).get(url, headers=headers, timeout=cfg["client"].get("timeout_seconds", 30))
        row["ms"] = int((time.monotonic() - t0) * 1000)
        row["http"] = r.status_code
        with abo_lock(name):
            state = read_state(name)  # neu lesen: ein anderer Thread kann ihn inzwischen geändert haben
            if r.status_code == 200 and r.content:
                day = PAKETE / name / now.strftime("%Y/%m/%d")
                day.mkdir(parents=True, exist_ok=True)
                stamp = now.strftime('%Y%m%dT%H%M%S%fZ')
                fname, n = day / f"{stamp}.json.gz", 0
                while fname.exists():  # zwei Threads in derselben Mikrosekunde
                    n += 1
                    fname = day / f"{stamp}_{n}.json.gz"
                meta = {"fetched_utc": now.isoformat(), "subscription": sid,
                        "etag": r.headers.get("ETag"), "last_modified": r.headers.get("Last-Modified"),
                        "content_type": r.headers.get("Content-Type")}
                with gzip.open(fname, "wb") as f:
                    f.write(r.content)
                fname.with_suffix("").with_suffix(".meta.json").write_text(json.dumps(meta), encoding="utf-8")
                row["bytes"] = len(r.content)
                row["file"] = str(fname.relative_to(BASE))
                # ETag nie zurücksetzen, wenn ein paralleler Abruf schon ein neueres Paket gespeichert hat
                alt, neu = _etag_zeit(state.get("etag")), _etag_zeit(r.headers.get("ETag"))
                if alt is None or neu is None or neu >= alt:
                    state.update({k: v for k, v in (("etag", r.headers.get("ETag")),
                                                    ("last_modified", r.headers.get("Last-Modified"))) if v})
                state["last_data_utc"] = now.isoformat()
            elif r.status_code in (204, 304):
                pass  # nichts Neues
            else:
                row["error"] = r.text[:300].replace("\n", " ")
                log.warning("%s: HTTP %s %s", name, r.status_code, row["error"])
            state["last_poll_utc"] = now.isoformat()
            state["last_http"] = r.status_code
            write_state(name, state)
    except Exception as e:  # Netzwerkfehler etc. -> protokollieren, nächster Durchlauf versucht es erneut
        row["ms"] = int((time.monotonic() - t0) * 1000)
        row["error"] = f"{type(e).__name__}: {e}"[:300]
        log.error("%s: %s", name, row["error"])
    log_poll(row)
    return row["http"] or None


def drain(ctx, cfg, sub, deadline: float) -> bool:
    """Ein Abo so lange abrufen, bis nichts Neues mehr kommt (Puffer leeren).

    Die Mobilithek liefert pro Abruf genau ein Paket. Veröffentlicht ein Betreiber mehr als eines pro
    Minute oder gab es eine Pause, staut sich sonst ein Rückstand auf, der nie abgebaut wird.
    Rückgabe: True, wenn der Puffer nicht leer wurde (kein 204/304, mindestens 2 Pakete).
    """
    pakete = 0
    for _ in range(cfg["client"].get("max_per_run", 30)):
        http = poll(ctx, cfg, sub)
        if http in (204, 304):
            return False
        if http == 200:
            pakete += 1
        if http != 200 or time.monotonic() > deadline:
            break
    return pakete >= 2


def aktive_abos(cfg) -> list[dict]:
    return [s for s in cfg.get("subscription", [])
            if "HIER" not in str(s.get("id", "")) and s.get("enabled", True)]


def run_once(ctx, cfg, ausser: set[str] = frozenset()) -> dict[str, bool]:
    """Alle Abos parallel abrufen (außer den Abos im Dauerabruf). Jedes wird pro Lauf mindestens einmal abgefragt.
    Rückgabe je Abo: Puffer nicht leer geworden (siehe drain)."""
    subs = [s for s in aktive_abos(cfg) if s["name"] not in ausser]
    deadline = time.monotonic() + cfg["client"].get("drain_seconds", 45)
    voll = {}
    with ThreadPoolExecutor(max_workers=cfg["client"].get("parallel", 16)) as pool:
        futures = {pool.submit(drain, ctx, cfg, s, deadline): s["name"] for s in subs}
        for fut, name in futures.items():
            try:
                voll[name] = fut.result()
            except Exception as e:  # darf andere Abos nicht stoppen
                log.error("%s: unerwarteter Fehler %s: %s", name, type(e).__name__, e)
                voll[name] = False
    return voll


# ---------------------------------------------------------------- Dauerabruf
_dauer_lock = threading.Lock()
_dauer_soll: dict[str, dict] = {}   # Abo-Name -> Abo-Block (aus der zuletzt gelesenen Konfiguration)
_dauer_cfg: dict = {}
_dauer_threads: dict[tuple[str, int], threading.Thread] = {}
_auto: set[str] = set()              # automatisch in den Dauerabruf geschaltete Abos
_voll_folge: dict[str, int] = {}     # Minutenläufe in Folge, in denen der Puffer nicht leer wurde


def auto_einschalten(cfg, voll: dict[str, bool]) -> None:
    """Nach dem Minutenlauf: Abos, deren Puffer mehrmals in Folge nicht leer wurde, in den Dauerabruf."""
    n_ein = cfg["client"].get("auto_ein_laeufe", 3)
    fest = {s["name"] for s in cfg.get("subscription", []) if "dauerabruf" in s}  # true/false: nicht automatisch
    for name, v in voll.items():
        if name in fest:
            continue
        _voll_folge[name] = _voll_folge.get(name, 0) + 1 if v else 0
        if _voll_folge[name] >= n_ein:
            with _dauer_lock:
                _auto.add(name)
            _voll_folge[name] = 0
            log.info("Dauerabruf automatisch ein: %s (%d Minutenläufe in Folge ohne leeren Puffer)", name, n_ein)


def dauerabruf(ctx, name: str, nr: int) -> None:
    """Ein Thread je Abo und Platz: abrufen ohne Pause, solange Pakete kommen."""
    global _dauer_soll
    log.info("Dauerabruf %s/%d gestartet", name, nr)
    leer = 0
    while True:
        with _dauer_lock:
            sub, cfg = _dauer_soll.get(name), _dauer_cfg
        if sub is None or nr >= sub.get("gleichzeitig", 1):
            log.info("Dauerabruf %s/%d beendet (Konfiguration)", name, nr)
            return
        try:
            http = poll(ctx, cfg, sub)
        except Exception as e:  # poll fängt Netzwerkfehler selbst; hier nur Unerwartetes
            log.error("%s: unerwarteter Fehler %s: %s", name, type(e).__name__, e)
            http = -1
        if http == 200:
            leer = 0
            continue
        if http in (204, 304):
            leer += 1
            if leer >= cfg["client"].get("auto_aus_leer", 10) and "dauerabruf" not in sub:
                with _dauer_lock:
                    if name in _auto:   # nur der erste Thread des Abos meldet und schaltet um
                        _auto.discard(name)
                        _dauer_soll = {k: v for k, v in _dauer_soll.items() if k != name}
                        log.info("Dauerabruf automatisch aus: %s (%d leere Antworten in Folge)", name, leer)
                continue    # nächste Runde: Abo nicht mehr im Soll -> Thread endet
            time.sleep(cfg["client"].get("dauerabruf_pause_seconds", 30))
        elif http is None:      # Zeitüberschreitung, Verbindungsfehler: bald erneut
            time.sleep(2)
        else:                   # HTTP-Fehler: nicht im Sekundentakt wiederholen
            time.sleep(60)


def dauerabruf_abgleichen(ctx, cfg) -> set[str]:
    """Threads für Abos im Dauerabruf starten (dauerabruf = true oder automatisch eingeschaltet);
    Rückgabe: deren Namen (vom Minutenlauf ausgenommen).
    Abgeschaltete Abos oder ein kleineres `gleichzeitig` beenden ihre Threads selbst."""
    global _dauer_soll, _dauer_cfg
    with _dauer_lock:   # Verweise austauschen, nicht leeren und füllen: Threads lesen sonst halbe Stände
        soll = {s["name"]: s for s in aktive_abos(cfg)
                if s.get("dauerabruf", s["name"] in _auto)}
        _dauer_soll, _dauer_cfg = soll, cfg
    for name, sub in soll.items():
        for nr in range(sub.get("gleichzeitig", 1)):
            t = _dauer_threads.get((name, nr))
            if t is None or not t.is_alive():
                t = threading.Thread(target=dauerabruf, args=(ctx, name, nr), daemon=True,
                                     name=f"dauer-{name}-{nr}")
                t.start()
                _dauer_threads[(name, nr)] = t
    return set(soll)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="nur ein Durchlauf")
    ap.add_argument("--interval", type=int, default=60)
    args = ap.parse_args()

    LOGS.mkdir(exist_ok=True)
    logging.basicConfig(filename=LOGS / "collector.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = load_config()
        ctx = build_ssl_context(BASE / cfg["client"]["certificate"], load_password())
    except BaseException as e:  # im Hintergrundbetrieb (pythonw) sonst unsichtbar
        log.error("Start fehlgeschlagen: %s: %s", type(e).__name__, e)
        raise

    if args.once:
        run_once(ctx, cfg)
        return
    log.info("Sammler gestartet (Schleife, %ss)", args.interval)
    while True:
        start = time.monotonic()
        cfg = load_config()  # Änderungen an config.toml ohne Neustart übernehmen
        voll = run_once(ctx, cfg, ausser=dauerabruf_abgleichen(ctx, cfg))
        auto_einschalten(cfg, voll)
        time.sleep(max(1, args.interval - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
