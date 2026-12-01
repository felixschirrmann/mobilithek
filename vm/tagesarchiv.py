"""Rohdaten-Tagesarchive: je Abo und abgeschlossenem Tag (UTC) eine tar-Datei.

    db/1_bronze/pakete/<abo>/<JJJJ>/<MM>/<TT>/*   ->   db/1_bronze/archiv/<abo>/<JJJJ>/<abo>_<JJJJMMTT>.tar

Mitglieder liegen relativ zu pakete/: `tar -xf <archiv> -C db/1_bronze/pakete` stellt die Ordner wieder her.
Nicht zusätzlich komprimiert (die Pakete sind schon gzip). Läuft täglich nach Mitternacht UTC vor dem Aufräumen
(mobilithek-aufraeumen.service); ein vorhandenes Archiv wird nicht neu geschrieben.

    .venv/bin/python vm/tagesarchiv.py
"""
from __future__ import annotations

import os
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
PAKETE = BASE / "db" / "1_bronze" / "pakete"
ARCHIV = BASE / "db" / "1_bronze" / "archiv"


def archiv_pfad(abo: str, y: str, m: str, d: str) -> Path:
    return ARCHIV / abo / y / f"{abo}_{y}{m}{d}.tar"


def main() -> int:
    t0 = time.monotonic()
    heute = datetime.now(timezone.utc).strftime("%Y%m%d")
    neu = n_dateien = n_bytes = 0
    for tag in sorted(PAKETE.glob("*/*/*/*")):
        if not tag.is_dir():
            continue
        abo, y, m, d = tag.relative_to(PAKETE).parts
        if f"{y}{m}{d}" >= heute:  # laufender Tag: der Sammler schreibt noch hinein
            continue
        ziel = archiv_pfad(abo, y, m, d)
        if ziel.exists():
            continue
        dateien = sorted(p for p in tag.iterdir() if p.is_file())
        if not dateien:
            continue
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_name(ziel.name + ".tmp")  # *.tmp überspringt der Abgleich
        with tarfile.open(tmp, "w", format=tarfile.PAX_FORMAT) as tf:
            for p in dateien:
                tf.add(p, arcname=p.relative_to(PAKETE).as_posix())
        with tarfile.open(tmp) as tf:
            n = sum(1 for mem in tf if mem.isfile())
        if n != len(dateien):
            tmp.unlink()
            raise RuntimeError(f"{ziel.name}: {n} statt {len(dateien)} Dateien im Archiv")
        os.replace(tmp, ziel)
        neu += 1
        n_dateien += n
        n_bytes += ziel.stat().st_size
    print(f"=== {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} Tagesarchive: {neu} neu, {n_dateien} Dateien, "
          f"{n_bytes / 1048576:.0f} MB, {time.monotonic() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
