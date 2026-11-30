"""VM -> Laptop: neue Rohdaten und den aktuellen Stand der Tabellen von der Cloud-VM holen.

    .venv\\Scripts\\python scripts\\sync_vm.py      (läuft als geplante Aufgabe "Mobilithek-Sync")

Ziel-VM: Umgebungsvariable MOBILITHEK_VM oder Datei config/vm_host.txt (z. B. "ubuntu@1.2.3.4", nicht im Repo).

- db/1_bronze/pakete:      fehlende Dateien holen. Lokal wird nie gelöscht (die VM darf alte Rohdaten aufräumen).
- db/1_bronze/abrufe/*.csv: nur das neu angehängte Ende holen.
- db/2_silver, db/3_gold:  Spiegel der VM (Geändertes holen, auf der VM Gelöschtes lokal löschen).
                           Wird übersprungen, solange der Parser auf der VM läuft.
"""
from __future__ import annotations

import logging
import os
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


def remote_listing() -> tuple[str, dict[str, tuple[int, float]]]:
    out = ssh(f"cd {REMOTE_DB} && systemctl is-active mobilithek-parser.service; "
              "find 1_bronze/pakete 1_bronze/abrufe 2_silver 3_gold -type f -printf '%p\\t%s\\t%T@\\n' 2>/dev/null; true",
              capture_output=True, text=True).stdout.splitlines()
    files = {}
    for line in out[1:]:
        p, s, t = line.split("\t")
        if not p.endswith(".tmp"):  # Zwischendateien des Parsers
            files[p] = (int(s), float(t))
    return out[0].strip(), files


def fetch_tar(paths: list[str]) -> None:
    """Dateien als tar-Strom holen und unter db/ auspacken (Zeitstempel bleiben erhalten)."""
    # Exit-Code 1 = Datei wuchs beim Lesen (Sammler hängt an) -> harmlos, Rest kommt beim nächsten Lauf
    proc = subprocess.Popen(SSH + [f"cd {REMOTE_DB} && tar --warning=no-file-changed -cf - -T -"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, creationflags=NO_WINDOW)

    def feed():
        proc.stdin.write("".join(p + "\n" for p in paths).encode())
        proc.stdin.close()

    threading.Thread(target=feed, daemon=True).start()
    with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
        for m in tf:
            tf.extract(m, DB, filter="data")
    if proc.wait() not in (0, 1):
        raise RuntimeError(f"tar auf der VM endete mit {proc.returncode}")


def append_tail(path: str, local_size: int) -> None:
    data = ssh(f"tail -c +{local_size + 1} {REMOTE_DB}/{path}", capture_output=True).stdout
    with open(DB / path, "ab") as f:
        f.write(data)


def main() -> int:
    (BASE / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=BASE / "logs" / "sync.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    if not HOST:
        log.error("Ziel-VM unbekannt: MOBILITHEK_VM setzen oder %s anlegen", HOST_FILE)
        return 1
    t0 = time.monotonic()
    try:
        parser_state, remote = remote_listing()
    except Exception as e:  # Laptop offline o. ä. -> nächster Lauf
        log.warning("VM nicht erreichbar: %s", e)
        print("VM nicht erreichbar:", e)
        return 1
    mirror = parser_state not in ("active", "activating")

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
    if mirror:
        for d in MIRROR:
            for f in (DB / d).rglob("*") if (DB / d).exists() else []:
                if f.is_file() and f.relative_to(DB).as_posix() not in remote:
                    f.unlink()
                    removed += 1

    for p, size in tails:
        append_tail(p, size)
    for i in range(0, len(get), 2000):
        fetch_tar(get[i:i + 2000])

    msg = (f"{len(get)} Dateien geholt, {len(tails)} Protokolle ergänzt, {removed} gelöscht"
           f"{'' if mirror else ' (Tabellen übersprungen: Parser läuft)'}, {time.monotonic() - t0:.0f}s")
    log.info(msg)
    print(msg)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log.exception("Sync fehlgeschlagen: %s", e)
        raise
