"""VM -> Laptop: neue Rohdaten und den aktuellen Stand der Tabellen von der Cloud-VM holen.

    .venv\\Scripts\\python scripts\\sync_vm.py      (läuft als geplante Aufgabe "Mobilithek-Sync")

Exit-Code 2: Sync ist gelaufen, aber es gibt eine Warnung -> Windows-Meldung + sync.log ERROR:
  - 3_gold auf der VM ist älter als 2 h (Parser steht)
  - ein Dienst auf der VM ist fehlgeschlagen (Parser, Aufräumen, Sammler; neue Zeilen in logs/dienstfehler.log,
    geschrieben von vm/mobilithek-meldung@.service)
  - ein Abo fällt dauerhaft zurück: Abstand Abruf - publicationTime wächst seit 4 Stunden (trotz Dauerabruf);
    je Abo höchstens eine Meldung am Tag

Ziel-VM: Umgebungsvariable MOBILITHEK_VM oder Datei config/vm_host.txt (z. B. "ubuntu@1.2.3.4", nicht im Repo).

- db/1_bronze/archiv:      Tagesarchive (je Abo und abgeschlossenem UTC-Tag eine tar-Datei, vm/tagesarchiv.py)
                           holen. Liegt ein Archiv vollständig vor, werden die losen Pakete dieses Tages lokal
                           gelöscht – sie stecken im Archiv. Archive werden lokal nie gelöscht.
- db/1_bronze/pakete:      lose Pakete nur für Tage ohne Archiv (laufender Tag).
                           Die VM löscht Rohdaten (vm/rohdaten_aufraeumen.sh) nur, was vor dem letzten erfolgreichen
                           Abgleich entstanden ist: Marke db/1_bronze/_state/laptop_abgleich_ok auf der VM.
- db/1_bronze/abrufe/*.csv: nur das neu angehängte Ende holen.
- db/2_silver, db/3_gold:  Spiegel der VM (Geändertes holen, auf der VM Gelöschtes lokal löschen).
                           Wird übersprungen, solange der Parser auf der VM läuft.
- db/mobilithek.duckdb:    Abfrage-Datenbank mit Views auf 3_gold und 2_silver (serve/abfrage_db.py), neu bei neuen Tabellen.
- db/SCHEMA.md:            einmal am Tag nach dem Spiegeln die Zahlen hinter den Silver-Spalten neu berechnen
                           (scripts/abdeckung_schema.py); nur die Arbeitskopie, Commit von Hand.
- BETRIEB.md (nur lokal):  nach jedem Spiegeln den Zahlenblock im Datenstand neu berechnen (scripts/betrieb_zahlen.py);
                           geschrieben wird nur, wenn sich eine gerundete Zahl geändert hat.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DB = BASE / "db"
HOST_FILE = BASE / "config" / "vm_host.txt"  # z. B. "ubuntu@1.2.3.4"; nicht im Repo
HOST = os.environ.get("MOBILITHEK_VM") or (HOST_FILE.read_text(encoding="utf-8").strip() if HOST_FILE.exists() else "")
KEY = Path.home() / ".ssh" / "oracle_mobilithek"
REMOTE_DB = "mobilithek/db"
MIRROR = ("2_silver", "3_gold")
SSH = ["ssh", "-i", str(KEY), "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30", HOST]
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # kein Konsolenfenster im Hintergrundbetrieb

log = logging.getLogger("sync")


def ssh(cmd: str, **kw):
    return subprocess.run(SSH + [cmd], check=True, creationflags=NO_WINDOW, **kw)


def remote_listing() -> tuple[str, float, dict[str, tuple[int, float]]]:
    """Dienststand des Parsers, Uhrzeit der VM (Unix) und Dateiliste."""
    out = ssh(f"cd {REMOTE_DB}/.. && systemctl is-active mobilithek-parser.service; date +%s; "
              ".venv/bin/python vm/liste_fuer_abgleich.py",
              capture_output=True, text=True).stdout.splitlines()
    files = {}
    for line in out[2:]:
        p, s, t = line.split("\t")
        if not p.endswith(".tmp"):  # Zwischendateien des Parsers
            files[p] = (int(s), float(t))
    return out[0].strip(), float(out[1]), files


def fetch_tar(paths: list[str]) -> int:
    """Dateien als tar-Strom holen und unter db/ auspacken (Zeitstempel bleiben erhalten)."""
    # Exit-Code 1 = Datei wuchs beim Lesen (Sammler hängt an) -> harmlos, Rest kommt beim nächsten Lauf
    proc = subprocess.Popen(SSH + [f"cd {REMOTE_DB} && tar --warning=no-file-changed -cf - -T -"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, creationflags=NO_WINDOW)

    def feed():
        proc.stdin.write("".join(p + "\n" for p in paths).encode())
        proc.stdin.close()

    threading.Thread(target=feed, daemon=True).start()
    n = 0
    with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
        for m in tf:
            tf.extract(m, DB, filter="data")
            n += m.isfile()
    proc.stdout.close()
    try:
        rc = proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        # Archiv ist vollständig gelesen; ssh unter Windows beendet sich manchmal nicht von selbst
        proc.kill()
        proc.wait()
        log.warning("ssh nach vollständigem Archiv beendet (%d Dateien)", n)
        rc = 0
    if rc not in (0, 1):
        raise RuntimeError(f"tar auf der VM endete mit {rc}")
    return n


def append_tail(path: str, local_size: int) -> None:
    data = ssh(f"tail -c +{local_size + 1} {REMOTE_DB}/{path}", capture_output=True).stdout
    with open(DB / path, "ab") as f:
        f.write(data)


def abfrage_db() -> None:
    """db/mobilithek.duckdb (Views auf 3_gold und 2_silver) anlegen, falls sie fehlt oder eine Tabelle neu ist (serve/abfrage_db.py)."""
    r = subprocess.run([sys.executable, str(BASE / "serve" / "abfrage_db.py")], capture_output=True, text=True,
                       encoding="utf-8", creationflags=NO_WINDOW, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    zeile = (r.stdout.strip().splitlines() or [r.stderr.strip()[-300:]])[-1]
    if r.returncode != 0:
        log.warning("Abfrage-DB: %s", zeile)
    elif "angelegt" in zeile:
        log.info("Abfrage-DB: %s", zeile)


def schema_zahlen() -> None:
    """Einmal am Tag die Zahlen hinter den Silver-Spalten in db/SCHEMA.md neu berechnen (scripts/abdeckung_schema.py)."""
    marke = BASE / "logs" / "abdeckung_schema.datum"
    heute = time.strftime("%Y-%m-%d")
    if marke.exists() and marke.read_text(encoding="utf-8").strip() == heute:
        return
    r = subprocess.run([sys.executable, str(BASE / "scripts" / "abdeckung_schema.py")], capture_output=True,
                       text=True, encoding="utf-8", creationflags=NO_WINDOW,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode == 0:
        marke.write_text(heute, encoding="utf-8")
        log.info("SCHEMA.md-Abdeckung: %s", (r.stdout.strip().splitlines() or ["?"])[-1])
    else:  # Sync selbst ist trotzdem gelungen; morgen bzw. im nächsten Lauf erneut
        log.warning("SCHEMA.md-Abdeckung fehlgeschlagen: %s", r.stderr.strip()[-500:])


def betrieb_zahlen() -> None:
    """Zahlenblock in BETRIEB.md aktualisieren (scripts/betrieb_zahlen.py); ein Fehler lässt den Sync nicht scheitern."""
    if not (BASE / "BETRIEB.md").exists():  # nur lokal, nicht im Repo
        return
    try:
        r = subprocess.run([sys.executable, str(BASE / "scripts" / "betrieb_zahlen.py")], capture_output=True,
                           text=True, encoding="utf-8", creationflags=NO_WINDOW, timeout=180,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        log.warning("BETRIEB.md-Zahlen: nach 180 s abgebrochen")
        return
    if r.returncode != 0:
        log.warning("BETRIEB.md-Zahlen fehlgeschlagen: %s", r.stderr.strip()[-500:])
    elif "aktualisiert" in r.stdout:
        log.info("BETRIEB.md-Zahlen aktualisiert")


GOLD_MAX_ALTER = 2 * 3600  # Gold älter als 2 h: Parser steht vermutlich (Lauf alle 15 min)
WARN_ABSTAND = 2 * 3600    # Windows-Meldung zu Gold höchstens alle 2 h wiederholen
RUECKSTAND_STUNDEN = 4     # so viele volle Stunden in Folge muss der Rückstand eines Abos wachsen
RUECKSTAND_MIN = 60        # ... und zuletzt mindestens so viele Minuten betragen


def windows_meldung(text: str, art: str = "Warning") -> None:
    """Sprechblase rechts unten (15 s), ohne Konsolenfenster. art: Warning oder Info."""
    symbol = "Information" if art == "Info" else art
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
          f"$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::{symbol};"
          f"$n.Visible=$true;$n.ShowBalloonTip(15000,'Mobilithek',$env:MOBILITHEK_MELDUNG,'{art}');"
          "Start-Sleep 16;$n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         env={**os.environ, "MOBILITHEK_MELDUNG": text}, creationflags=NO_WINDOW)
    except OSError as e:
        log.warning("Windows-Meldung nicht möglich: %s", e)


def dienstfehler_pruefen() -> bool:
    """Neue Zeilen in logs/dienstfehler.log der VM melden (vm/mobilithek-meldung@.service, OnFailure= der Dienste).

    Gesehen ist, was bis zur Zeit in logs/dienstfehler.gesehen steht. True, wenn es Neues gab."""
    try:
        out = ssh(f"tail -n 1000 {REMOTE_DB}/../logs/dienstfehler.log 2>/dev/null || true",
                  capture_output=True, text=True).stdout
    except Exception as e:
        log.warning("Dienstfehler nicht abfragbar: %s", e)
        return False
    marke = BASE / "logs" / "dienstfehler.gesehen"
    gesehen = marke.read_text(encoding="utf-8").strip() if marke.exists() else ""
    neu = [z.split("\t") for z in out.splitlines() if z.count("\t") >= 3 and z.split("\t")[0] > gesehen]
    if not neu:
        return False
    for zeit, dienst, ergebnis, status in neu:
        log.error("Dienst auf der VM fehlgeschlagen: %s %s (%s, Status %s)", zeit, dienst, ergebnis, status)
    dienste = sorted({d.removesuffix(".service") for _, d, _, _ in neu})
    text = (f"{len(neu)} Dienstfehler auf der VM seit dem letzten Abgleich: {', '.join(dienste)} "
            f"(zuletzt {neu[-1][0]}). journalctl -u <dienst> auf der VM ansehen.")
    print("WARNUNG:", text)
    windows_meldung(text)
    marke.write_text(neu[-1][0], encoding="utf-8")
    return True


def rueckstand_pruefen() -> bool:
    """Abos melden, deren Rückstand (Abrufzeit - publicationTime) seit RUECKSTAND_STUNDEN vollen Stunden in Folge
    wächst und zuletzt mindestens RUECKSTAND_MIN Minuten beträgt (gespiegelte 2_silver/status_events).

    Der Sammler schaltet solche Abos selbst in den Dauerabruf (#42); wächst der Rückstand trotzdem, fehlen Pakete,
    sobald die Mobilithek den Vorrat verwirft. Je Abo höchstens eine Meldung am Tag (logs/rueckstand_gemeldet.json).
    True, wenn ein Abo zurückfällt."""
    import duckdb  # nur hier gebraucht

    heute = time.gmtime()
    tage = {time.strftime("%Y-%m-%d", time.gmtime(time.time() - d * 86400)) for d in (0, 1)}
    dateien = [str(f) for t in sorted(tage)
               for f in (DB / "2_silver" / "status_events" / f"datum={t}").glob("*.parquet")]
    if not dateien:
        return False
    try:
        zeilen = duckdb.sql(f"""
            WITH p AS (  -- je Paket (Abrufzeit) die jüngste publicationTime
                SELECT sub, fetched_utc, max(publication_time) AS pub
                FROM read_parquet(?, union_by_name = true)
                WHERE publication_time IS NOT NULL
                  AND fetched_utc >= date_trunc('hour', now()) - INTERVAL {RUECKSTAND_STUNDEN + 1} HOUR
                  AND fetched_utc <  date_trunc('hour', now())
                GROUP BY ALL)
            SELECT sub, list(rueckstand ORDER BY stunde)
            FROM (SELECT sub, date_trunc('hour', fetched_utc) AS stunde,
                         median(epoch(fetched_utc - pub)) / 60 AS rueckstand
                  FROM p GROUP BY ALL)
            GROUP BY sub""", params=[dateien]).fetchall()
    except Exception as e:
        log.warning("Rückstand nicht berechenbar: %s", e)
        return False
    zurueck = {sub: r for sub, r in zeilen
               if len(r) >= RUECKSTAND_STUNDEN + 1 and r[-1] >= RUECKSTAND_MIN
               and all(b > a for a, b in zip(r[-RUECKSTAND_STUNDEN - 1:], r[-RUECKSTAND_STUNDEN:]))}
    if not zurueck:
        return False
    import json
    marke = BASE / "logs" / "rueckstand_gemeldet.json"
    gemeldet = json.loads(marke.read_text(encoding="utf-8")) if marke.exists() else {}
    tag = time.strftime("%Y-%m-%d", heute)
    neu = sorted(s for s in zurueck if gemeldet.get(s) != tag)
    for s in neu:
        log.error("Abo %s fällt zurück: Rückstand je Stunde %s min", s,
                  " -> ".join(f"{x:.0f}" for x in zurueck[s][-RUECKSTAND_STUNDEN - 1:]))
        gemeldet[s] = tag
    if neu:
        text = ("Abos fallen trotz Dauerabruf zurück (Rückstand wächst seit "
                f"{RUECKSTAND_STUNDEN} h): " + ", ".join(f"{s} {zurueck[s][-1]:.0f} min" for s in neu))
        print("WARNUNG:", text)
        windows_meldung(text)
        marke.write_text(json.dumps(gemeldet, indent=1, sort_keys=True), encoding="utf-8")
    return True


def gold_pruefen(remote: dict[str, tuple[int, float]], vm_jetzt: float) -> bool:
    """Warnen, wenn 3_gold auf der VM veraltet ist (jeder erfolgreiche Parser-Lauf schreibt die Tabellen neu).

    sync.log (ERROR), Windows-Meldung und True als Ergebnis (-> Exit-Code 2)."""
    stand = max((t for p, (_, t) in remote.items() if p.startswith("3_gold/") and p.endswith(".parquet")), default=0.0)
    alter = vm_jetzt - stand
    if stand and alter <= GOLD_MAX_ALTER:
        return False
    text = ("3_gold auf der VM ist leer" if not stand else
            f"3_gold auf der VM ist {alter / 3600:.1f} h alt (Stand {time.strftime('%d.%m. %H:%M', time.localtime(stand))})")
    text += ": Parser-Timer prüfen (systemctl is-active mobilithek-parser.timer, tail logs/parser.log)"
    log.error(text)
    print("WARNUNG:", text)
    marke = BASE / "logs" / "gold_warnung.zeit"
    if not marke.exists() or time.time() - marke.stat().st_mtime > WARN_ABSTAND:
        marke.write_text(text, encoding="utf-8")
        windows_meldung(text)
    return True


def main() -> int:
    (BASE / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=BASE / "logs" / "sync.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    if not HOST:
        log.error("Ziel-VM unbekannt: MOBILITHEK_VM setzen oder %s anlegen", HOST_FILE)
        return 1
    t0 = time.monotonic()
    t_liste = int(time.time())  # alles, was die VM bis hierhin hatte, liegt nach diesem Lauf auch auf dem Laptop
    try:
        parser_state, vm_jetzt, remote = remote_listing()
    except Exception as e:  # Laptop offline o. ä. -> nächster Lauf
        log.warning("VM nicht erreichbar: %s", e)
        print("VM nicht erreichbar:", e)
        return 1
    mirror = parser_state not in ("active", "activating")
    warnung = gold_pruefen(remote, vm_jetzt)
    warnung |= dienstfehler_pruefen()

    get, tails, removed = [], [], 0
    for p, (size, mtime) in remote.items():
        local = DB / p
        st = local.stat() if local.exists() else None
        if p.startswith("1_bronze/abrufe/") and st and 0 < st.st_size < size:
            tails.append((p, st.st_size))
        elif p.startswith("1_bronze/"):
            if st is None or st.st_size != size:
                get.append(p)
        elif mirror and (st is None or st.st_size != size or abs(st.st_mtime - mtime) > 1):
            get.append(p)
    for p, size in tails:
        append_tail(p, size)
    for i in range(0, len(get), 2000):
        n = fetch_tar(get[i:i + 2000])
        if len(get) > 2000:
            log.info("  %d/%d Dateien (%ds)", min(i + 2000, len(get)), len(get), time.monotonic() - t0)
        if n < len(get[i:i + 2000]):
            log.warning("  nur %d von %d Dateien geliefert", n, len(get[i:i + 2000]))

    # lose Pakete von Tagen, deren Archiv vollständig vorliegt (gleiche Größe wie auf der VM), lokal löschen
    n_lose = 0
    for p, (size, _) in remote.items():
        if not (p.startswith("1_bronze/archiv/") and p.endswith(".tar")):
            continue
        local = DB / p
        if not local.exists() or local.stat().st_size != size:
            continue
        abo, tag = local.stem.rsplit("_", 1)
        lose = DB / "1_bronze" / "pakete" / abo / tag[:4] / tag[4:6] / tag[6:]
        if lose.is_dir():
            shutil.rmtree(lose)
            n_lose += 1
    if n_lose:
        log.info("lose Pakete von %d Abo-Tagen gelöscht (liegen im Archiv)", n_lose)

    # erst nach dem Holen löschen, damit die Tabellen nie leer dastehen; leere Ordner mit entfernen
    if mirror:
        for d in MIRROR:
            root = DB / d
            if not root.exists():
                continue
            for f in root.rglob("*"):
                if f.is_file() and f.relative_to(DB).as_posix() not in remote:
                    f.unlink()
                    removed += 1
            for sub in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                if not any(sub.iterdir()):
                    sub.rmdir()

    # Marke für vm/rohdaten_aufraeumen.sh: die VM darf nur löschen, was vor diesem Zeitpunkt entstanden ist
    try:
        ssh(f"mkdir -p {REMOTE_DB}/1_bronze/_state && touch -d @{t_liste} {REMOTE_DB}/1_bronze/_state/laptop_abgleich_ok")
    except Exception as e:  # ohne Marke löscht die VM nichts Neues - unkritisch
        log.warning("Abgleich-Marke nicht gesetzt: %s", e)

    if mirror:
        warnung |= rueckstand_pruefen()
        abfrage_db()
        schema_zahlen()
        betrieb_zahlen()

    msg = (f"{len(get)} Dateien geholt, {len(tails)} Protokolle ergänzt, {removed} gelöscht"
           f"{'' if mirror else ' (Tabellen übersprungen: Parser läuft)'}, {time.monotonic() - t0:.0f}s")
    log.info(msg)
    print(msg)
    return 2 if warnung else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log.exception("Sync fehlgeschlagen: %s", e)
        raise
