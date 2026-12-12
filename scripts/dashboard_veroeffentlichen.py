"""Öffentliches Dashboard (GitHub Pages) mit dem abgeschlossenen Vormonat neu bauen und veröffentlichen.

    .venv\\Scripts\\python -X utf8 scripts\\dashboard_veroeffentlichen.py [--monat JJJJ-MM] [--ohne-sync] [--ohne-push]
    (täglich 06:00 als geplante Aufgabe "Mobilithek-Dashboard" mit --auto, scripts/install_dashboard_task.ps1)

Ablauf (jeder Fehler bricht ab, nichts wird halb veröffentlicht; Meldung + logs/dashboard.log):
  1. sync_vm.py ausführen; bis zu 4 Versuche im Abstand von 3 min, solange die Prüfung in 2. scheitert
     (der Sync überspringt die Tabellen, während der Parser auf der VM läuft)
  2. Prüfen, ob die dash-Tabellen in db/3_gold den Monat vollständig enthalten (Monat = Vormonat oder --monat):
     A Bestand am Monatsende, B und C bis zum Monatsletzten (ab Dezember 2026), D abgeschlossen;
     Ladepunkte nicht mehr als 10 % unter dem Monat davor
  3. Build-Ordner veroeffentlichen/quellen = eigener Klon von mobilithek-dashboard-quellen auf dem gepushten Stand
     (dashboard/ mit Arbeitsstand und Dev-Server bleibt unberührt); npm ci nur bei geändertem package-lock.json
  4. Export nach veroeffentlichen/db/dashboard.duckdb (nicht db/dashboard.duckdb); ab Monat 2026-12 nur
     abgeschlossene Monate (laufender Monat bzw. Datenstand „aktuell“ gelöscht)
  5. evidence/build leeren, npm run sources + build, Seiten A–D vorhanden
  6. veroeffentlichen/pages = Klon des Pages-Repos: Inhalt durch den Build ersetzen, .nojekyll, Commit, push

--auto (geplante Aufgabe): nichts tun, wenn der Vormonat schon veröffentlicht ist (logs/dashboard_veroeffentlicht.txt).
So holt die tägliche Aufgabe einen verpassten oder gescheiterten 1. am nächsten Tag nach.
Von Hand (z. B. nach Dashboard-Änderungen): ohne --auto, veröffentlicht immer.
Exit-Code 0 = veröffentlicht (oder nichts zu tun), 1 = Fehler, nichts veröffentlicht.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import duckdb

BASE = Path(__file__).resolve().parents[1]
GOLD = BASE / "db" / "3_gold"
ORDNER = BASE / "veroeffentlichen"               # gitignored
QUELLEN = ORDNER / "quellen"                     # Klon mobilithek-dashboard-quellen
EVIDENCE = QUELLEN / "evidence"
BUILD_DB = ORDNER / "db" / "dashboard.duckdb"    # dort sucht evidence/sources/mobilithek/connection.yaml
PAGES = ORDNER / "pages"                         # Klon des Pages-Repos
PAGES_REPO = "https://github.com/felixschirrmann/mobilithek-dashboard.git"
MARKE = BASE / "logs" / "dashboard_veroeffentlicht.txt"
NPM_MARKE = ORDNER / "npm_lock.sha256"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

BC_AB = "2026-12"                 # B und C haben Werte erst ab Dezember 2026 (#43)
NUR_ABGESCHLOSSEN_AB = "2026-12"  # ab der Veröffentlichung dieses Monats nur abgeschlossene Monate (#11)
MAX_RUECKGANG = 0.10              # Ladepunkte höchstens 10 % unter dem Monat davor
SYNC_VERSUCHE, SYNC_PAUSE = 4, 180
SEITEN = ("index.html", "status/index.html", "ladevorgaenge/index.html", "daten-vollstaendigkeit/index.html")
B_C = ("dash_status", "dash_status_gruppe", "dash_status_stunde",
       "dash_ladevorgang", "dash_ladevorgang_region", "dash_ladevorgang_betreiber")

log = logging.getLogger("dashboard")


class Abbruch(Exception):
    pass


def vormonat(heute: dt.date) -> str:
    return (heute.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")


def monat_davor(monat: str) -> str:
    return vormonat(dt.date.fromisoformat(monat + "-01"))


def letzter_tag(monat: str) -> dt.date:
    j, m = map(int, monat.split("-"))
    return dt.date(j + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)


def ausfuehren(cmd: list[str], cwd: Path, timeout: int = 1800, env: dict | None = None) -> str:
    """Befehl ausführen; Abbruch mit dem Ende der Ausgabe, wenn er scheitert."""
    if os.name == "nt" and cmd[0] in ("npm", "npx"):
        cmd = [cmd[0] + ".cmd", *cmd[1:]]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=NO_WINDOW, env={**os.environ, **(env or {})})
    if r.returncode != 0:
        raise Abbruch(f"{' '.join(cmd[:3])} endete mit {r.returncode}: {(r.stderr or r.stdout).strip()[-800:]}")
    return r.stdout


# ---------------------------------------------------------------- Prüfung

def pruefen(gold: Path, monat: str) -> list[str]:
    """Probleme mit dem Datenstand für den Monat (leer = vollständig und plausibel)."""
    def t(name: str) -> str:
        return f"read_parquet('{(gold / (name + '.parquet')).as_posix()}')"

    fehlt = [n for n in ("dash_ladepunkt", "dash_ladepunkt_kreis", "dash_ladepunkt_rang", "dash_datenqualitaet", *B_C)
             if not (gold / f"{n}.parquet").exists()]
    if fehlt:
        return [f"Tabellen fehlen in {gold}: {', '.join(fehlt)}"]
    probleme = []
    con = duckdb.connect()
    ds = dt.date.fromisoformat(monat + "-01").strftime("%m-%Y")      # Datenstand in A: MM-JJJJ
    for n in ("dash_ladepunkt", "dash_ladepunkt_kreis", "dash_ladepunkt_rang"):
        if not con.execute(f"SELECT count(*) FROM {t(n)} WHERE datenstand = ?", [ds]).fetchone()[0]:
            probleme.append(f"A: {n} ohne Bestand am Monatsende {monat}")
    r = con.execute(f"SELECT count(*), bool_or(laufend) FROM {t('dash_datenqualitaet')} WHERE monat = ?",
                    [monat]).fetchone()
    if not r[0] or r[1]:
        probleme.append(f"D: dash_datenqualitaet {'ohne' if not r[0] else 'noch laufend für'} {monat}")
    if monat >= BC_AB:
        for n in B_C:
            r = con.execute(f"SELECT count(*), bool_or(laufend) FROM {t(n)} WHERE monat = ?", [monat]).fetchone()
            if not r[0] or r[1]:
                probleme.append(f"B/C: {n} {'ohne' if not r[0] else 'noch laufend für'} {monat}")
        for n in ("dash_status", "dash_ladevorgang"):
            bis = con.execute(f"SELECT max(letzter_tag) FROM {t(n)} WHERE monat = ?", [monat]).fetchone()[0]
            if bis != letzter_tag(monat):
                probleme.append(f"B/C: {n} reicht für {monat} nur bis {bis}")
    kpi = dict(con.execute(f"""SELECT datenstand, wert FROM {t('dash_ladepunkt')}
                               WHERE anzeige = 'KPI' AND ladepunktart = 'Gesamt' AND kennzahl = 'Ladepunkte'
                                 AND metrik = 'absolut'""").fetchall())
    ds_vor = dt.date.fromisoformat(monat_davor(monat) + "-01").strftime("%m-%Y")
    if kpi.get(ds) and kpi.get(ds_vor) and kpi[ds] < (1 - MAX_RUECKGANG) * kpi[ds_vor]:
        zahl = lambda x: f"{x:,.0f}".replace(",", ".")
        probleme.append(f"A: Ladepunkte {monat} {zahl(kpi[ds])}, mehr als {MAX_RUECKGANG:.0%} unter "
                        f"{monat_davor(monat)} ({zahl(kpi[ds_vor])})")
    return probleme


def sync_und_pruefen(monat: str, mit_sync: bool) -> None:
    for versuch in range(1, (SYNC_VERSUCHE if mit_sync else 1) + 1):
        if mit_sync:
            r = subprocess.run([sys.executable, str(BASE / "scripts" / "sync_vm.py")], cwd=BASE, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            log.info("Sync (Versuch %d): Exit %d, %s", versuch, r.returncode,
                     (r.stdout.strip().splitlines() or ["-"])[-1])
        probleme = pruefen(GOLD, monat)
        if not probleme:
            return
        log.info("Datenstand noch nicht vollständig: %s", "; ".join(probleme))
        if versuch < SYNC_VERSUCHE and mit_sync:
            time.sleep(SYNC_PAUSE)
    raise Abbruch(f"Datenstand für {monat} unvollständig: " + "; ".join(probleme))


# ---------------------------------------------------------------- Build

def quellen_holen() -> str:
    """Build-Klon auf origin/main bringen; Ergebnis = Commit der Dashboard-Quellen."""
    if not (QUELLEN / ".git").exists():
        url = ausfuehren(["git", "remote", "get-url", "origin"], BASE / "dashboard").strip()
        ORDNER.mkdir(exist_ok=True)
        ausfuehren(["git", "clone", "--quiet", url, str(QUELLEN)], ORDNER)
    ausfuehren(["git", "fetch", "--quiet", "origin"], QUELLEN)
    ausfuehren(["git", "reset", "--quiet", "--hard", "origin/main"], QUELLEN)
    ausfuehren(["git", "clean", "-fdq", "-e", "node_modules", "-e", ".evidence"], QUELLEN)
    lock = hashlib.sha256((EVIDENCE / "package-lock.json").read_bytes()).hexdigest()
    if not (EVIDENCE / "node_modules").exists() or not NPM_MARKE.exists() or NPM_MARKE.read_text().strip() != lock:
        log.info("npm ci (package-lock.json geändert oder neu)")
        ausfuehren(["npm", "ci", "--no-audit", "--no-fund"], EVIDENCE)
        NPM_MARKE.write_text(lock)
    return ausfuehren(["git", "log", "-1", "--format=%h"], QUELLEN).strip()


def exportieren(monat: str) -> None:
    BUILD_DB.parent.mkdir(parents=True, exist_ok=True)
    ausfuehren([sys.executable, "-X", "utf8", str(QUELLEN / "export_views.py"), str(GOLD)], QUELLEN)
    if not BUILD_DB.exists():
        raise Abbruch(f"Export hat {BUILD_DB} nicht angelegt (Pfad in export_views.py geändert?)")
    if monat < NUR_ABGESCHLOSSEN_AB:
        return
    with duckdb.connect(str(BUILD_DB)) as con:
        for (name,) in con.execute("SELECT table_name FROM information_schema.tables").fetchall():
            spalten = {c for (c,) in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = ?", [name]).fetchall()}
            if "laufend" in spalten:
                con.execute(f"DELETE FROM {name} WHERE laufend OR monat > ?", [monat])
            elif "datenstand" in spalten:
                con.execute(f"DELETE FROM {name} WHERE datenstand = 'aktuell'")
            else:
                raise Abbruch(f"{name}: weder laufend noch datenstand, Monatsfilter unklar")
            if not con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]:
                raise Abbruch(f"{name} ist nach dem Entfernen laufender Monate leer")
    log.info("nur abgeschlossene Monate bis %s", monat)


def bauen() -> None:
    shutil.rmtree(EVIDENCE / "build", ignore_errors=True)
    ausfuehren(["npm", "run", "sources"], EVIDENCE)
    ausfuehren(["npm", "run", "build"], EVIDENCE, timeout=3600)
    fehlt = [s for s in SEITEN if not (EVIDENCE / "build" / s).exists()]
    if fehlt:
        raise Abbruch(f"Build unvollständig, fehlt: {', '.join(fehlt)}")


def veroeffentlichen(monat: str, quellen_commit: str, push: bool) -> str:
    if not (PAGES / ".git").exists():
        ausfuehren(["git", "clone", "--quiet", PAGES_REPO, str(PAGES)], ORDNER)
    ausfuehren(["git", "fetch", "--quiet", "origin"], PAGES)
    ausfuehren(["git", "reset", "--quiet", "--hard", "origin/main"], PAGES)
    for p in PAGES.iterdir():
        if p.name != ".git":
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    shutil.copytree(EVIDENCE / "build", PAGES, dirs_exist_ok=True)
    (PAGES / ".nojekyll").touch()
    ausfuehren(["git", "add", "-A"], PAGES)
    if not ausfuehren(["git", "status", "--porcelain"], PAGES).strip():
        return "keine Änderung gegenüber der veröffentlichten Seite"
    with duckdb.connect(str(BUILD_DB), read_only=True) as con:
        stand = con.execute("SELECT strftime(max(stand), '%d.%m.%Y, %H:%M Uhr') FROM v_ladepunkt").fetchone()[0]
    nachricht = f"Daten bis {monat[5:]}/{monat[:4]} (Stand {stand}), Quellen {quellen_commit}"
    ausfuehren(["git", "commit", "--quiet", "-m", nachricht], PAGES)
    if not push:
        return f"Commit nur lokal in {PAGES} (--ohne-push): {nachricht}"
    ausfuehren(["git", "push", "--quiet", "origin", "HEAD:main"], PAGES)
    return f"veröffentlicht: {nachricht}"


# ---------------------------------------------------------------- Ablauf

def main() -> int:
    ap = argparse.ArgumentParser(description="Dashboard bauen und auf GitHub Pages veröffentlichen")
    ap.add_argument("--monat", help="abgeschlossener Monat JJJJ-MM, der vollständig sein muss (Vorgabe: Vormonat)")
    ap.add_argument("--auto", action="store_true", help="nichts tun, wenn der Monat schon veröffentlicht ist")
    ap.add_argument("--ohne-sync", action="store_true", help="db/3_gold so nehmen, wie es ist")
    ap.add_argument("--ohne-push", action="store_true", help="bauen und lokal committen, nicht pushen")
    a = ap.parse_args()
    monat = a.monat or vormonat(dt.date.today())

    (BASE / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=BASE / "logs" / "dashboard.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    if sys.stdout:  # pythonw (geplante Aufgabe) hat keine Konsole
        logging.getLogger().addHandler(logging.StreamHandler(sys.stdout))
    sys.path.insert(0, str(BASE / "scripts"))
    from sync_vm import windows_meldung

    if a.auto and MARKE.exists() and MARKE.read_text(encoding="utf-8").strip() >= monat:
        return 0
    t0 = time.monotonic()
    log.info("Dashboard für %s: Start", monat)
    try:
        sync_und_pruefen(monat, not a.ohne_sync)
        commit = quellen_holen()
        exportieren(monat)
        bauen()
        ergebnis = veroeffentlichen(monat, commit, not a.ohne_push)
    except Exception as e:  # Abbruch oder Unerwartetes: nichts veröffentlicht
        text = f"Dashboard nicht veröffentlicht ({monat}): {e}"
        log.error(text, exc_info=not isinstance(e, Abbruch))
        windows_meldung(text[:250])
        return 1
    if not a.ohne_push:
        MARKE.write_text(monat, encoding="utf-8")
    log.info("Dashboard für %s: %s (%.0f s)", monat, ergebnis, time.monotonic() - t0)
    windows_meldung(f"Dashboard {monat}: {ergebnis}"[:250], art="Info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
