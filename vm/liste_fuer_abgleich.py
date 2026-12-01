"""Dateiliste der VM für scripts/sync_vm.py: Pfad, Größe, Änderungszeit (Tab-getrennt, relativ zu db/).

Rohdaten: die Tagesarchive aus 1_bronze/archiv und lose Pakete nur für Tage ohne Archiv (laufender Tag).
Dazu 1_bronze/abrufe, 2_silver und 3_gold vollständig. Zwischendateien (*.tmp) fehlen.

    .venv/bin/python vm/liste_fuer_abgleich.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "db"


def dateien(ordner: Path):
    stack = [ordner]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False) and not e.name.endswith(".tmp"):
                        st = e.stat()
                        yield Path(e.path), st.st_size, st.st_mtime
        except FileNotFoundError:  # während des Laufs gelöscht
            continue


def main() -> int:
    out = sys.stdout
    archiv = DB / "1_bronze" / "archiv"
    gepackt = set()
    for p, s, t in dateien(archiv):
        if p.suffix == ".tar":
            abo, tag = p.stem.rsplit("_", 1)
            gepackt.add((abo, tag))
        out.write(f"{p.relative_to(DB).as_posix()}\t{s}\t{t:.3f}\n")
    pakete = DB / "1_bronze" / "pakete"
    for tag in pakete.glob("*/*/*/*"):
        abo, y, m, d = tag.relative_to(pakete).parts
        if (abo, f"{y}{m}{d}") in gepackt:
            continue
        for p, s, t in dateien(tag):
            out.write(f"{p.relative_to(DB).as_posix()}\t{s}\t{t:.3f}\n")
    for ordner in (DB / "1_bronze" / "abrufe", DB / "2_silver", DB / "3_gold"):
        for p, s, t in dateien(ordner):
            out.write(f"{p.relative_to(DB).as_posix()}\t{s}\t{t:.3f}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
