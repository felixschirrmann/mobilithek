"""Code auf eine externe Festplatte sichern und ans Anschließen erinnern.

    .venv\\Scripts\\python scripts\\sicherung.py           (läuft als geplante Aufgabe "Mobilithek-Sicherung")
    .venv\\Scripts\\python scripts\\sicherung.py --jetzt   (ohne Wartezeit)

Einstellungen: config/sicherung.toml (nicht im Repo):
    ziel_kennung = "1A2B3C4D"            Laufwerkskennung (Befehl vol), nicht der Buchstabe
    lokal   = [".", "dashboard"]         Git-Ordner auf diesem Rechner
    entfernt = { name = "https://..." }  Git-Repos, die nur im Netz liegen
    issues  = "besitzer/repo"            GitHub-Issues als JSON (optional)
    dateien = ["BETRIEB.md", "config"]   Dateien und Ordner außerhalb von Git

Auf der Platte liegt nur die neueste Sicherung: mobilithek-sicherung/aktuell. Die neue entsteht in _neu und ersetzt die
vorige erst, wenn alles geprüft ist (jedes Repo testweise wiederhergestellt, Dateien verglichen). Fehlt eine Datei oder
ist sie leer, bricht der Lauf ab und die vorige Sicherung bleibt.
"""
from __future__ import annotations

import ctypes
import filecmp
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
STAND = BASE / "logs" / "sicherung.json"
ABSTAND = 7 * 86400  # Sicherung alle 7 Tage
MELDUNG_ABSTAND = 86400  # gleiche Meldung höchstens einmal am Tag
NO_WINDOW = 0x08000000

log = logging.getLogger("sicherung")


def lauf(*cmd, cwd=None) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       stdin=subprocess.DEVNULL, timeout=600, creationflags=NO_WINDOW, env=env)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} {cmd[1]}: {r.stderr.strip()[-300:]}")
    return r.stdout


def laufwerk(kennung: str) -> Path | None:
    nr = ctypes.c_uint32()
    for b in "DEFGHIJKLMNOPQRSTUVWXYZ":
        ok = ctypes.windll.kernel32.GetVolumeInformationW(f"{b}:\\", None, 0, ctypes.byref(nr), None, None, None, 0)
        if ok and f"{nr.value:08X}" == kennung.upper():
            return Path(f"{b}:\\")
    return None


def melden(text: str) -> None:
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
          "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
          "$n.Visible=$true;$n.ShowBalloonTip(15000,'Mobilithek-Sicherung',$env:MOBILITHEK_MELDUNG,'Info');"
          "Start-Sleep 16;$n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         env={**os.environ, "MOBILITHEK_MELDUNG": text}, creationflags=NO_WINDOW)
    except OSError as e:
        log.warning("Windows-Meldung nicht möglich: %s", e)


def stand_lesen() -> dict:
    try:
        return json.loads(STAND.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stand_merken(**neu) -> None:
    STAND.write_text(json.dumps({**stand_lesen(), **neu}), encoding="utf-8")


def einmal_taeglich(art: str, text: str) -> None:
    if time.time() - stand_lesen().get(art, 0) >= MELDUNG_ABSTAND:
        log.warning(text)
        melden(text)
        stand_merken(**{art: time.time()})


def bundle(quelle: Path, ziel: Path, tmp: Path) -> None:
    """Repo mit Verlauf als eine Datei ablegen und testweise wiederherstellen."""
    lauf("git", "bundle", "create", ziel, "--all", cwd=quelle)
    probe = tmp / f"probe_{ziel.stem}"
    lauf("git", "clone", "-q", ziel, probe)
    lauf("git", "fsck", "--no-progress", cwd=probe)
    if lauf("git", "rev-parse", "HEAD", cwd=quelle) != lauf("git", "rev-parse", "HEAD", cwd=probe):
        raise RuntimeError(f"{ziel.name}: Wiederherstellung hat einen anderen Stand")


def kopieren(name: str, neu: Path) -> None:
    quelle, ziel = BASE / name, neu / "dateien" / name
    dateien = [quelle] if quelle.is_file() else [p for p in quelle.rglob("*") if p.is_file()]
    if not dateien:
        raise RuntimeError(f"{name} fehlt oder ist leer")
    for f in dateien:
        if quelle.is_file() and not f.stat().st_size:
            raise RuntimeError(f"{name} ist leer")
        z = ziel if quelle.is_file() else ziel / f.relative_to(quelle)
        z.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, z)
        if not filecmp.cmp(f, z, shallow=False):
            raise RuntimeError(f"{f.name}: Kopie weicht ab")


def sichern(cfg: dict, wurzel: Path) -> None:
    wurzel.mkdir(exist_ok=True)
    aktuell, neu, alt = wurzel / "aktuell", wurzel / "_neu", wurzel / "_alt"
    if alt.exists() and not aktuell.exists():  # voriger Lauf brach beim Tauschen ab
        alt.rename(aktuell)
    for rest in (neu, alt):
        if rest.exists():
            shutil.rmtree(rest)
    neu.mkdir()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        for name in cfg["lokal"]:
            repo = (BASE / name).resolve()
            bundle(repo, neu / f"{repo.name}.bundle", tmp)
            offen = lauf("git", "diff", "HEAD", "--binary", cwd=repo)  # noch nicht committete Änderungen
            if offen:
                (neu / f"{repo.name}_nicht_committet.patch").write_text(offen, encoding="utf-8", newline="\n")
        for name, url in cfg.get("entfernt", {}).items():
            lauf("git", "clone", "-q", "--mirror", url, tmp / name)
            bundle(tmp / name, neu / f"{name}.bundle", tmp)
    if cfg.get("issues"):
        text = lauf("gh", "issue", "list", "-R", cfg["issues"], "--state", "all", "-L", "2000", "--json",
                    "number,title,body,comments,labels,state,milestone")
        if not json.loads(text):
            raise RuntimeError("Issues: leere Liste")
        (neu / "issues.json").write_text(text, encoding="utf-8")
    for name in cfg["dateien"]:
        kopieren(name, neu)
    (neu / "stand.txt").write_text(time.strftime("%Y-%m-%d %H:%M\n"), encoding="utf-8")
    if aktuell.exists():
        aktuell.rename(alt)
    neu.rename(aktuell)
    if alt.exists():
        shutil.rmtree(alt)


def main() -> int:
    (BASE / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=BASE / "logs" / "sicherung.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = tomllib.loads((BASE / "config" / "sicherung.toml").read_text(encoding="utf-8"))
    if "--jetzt" not in sys.argv and time.time() - stand_lesen().get("gesichert", 0) < ABSTAND:
        return 0
    platte = laufwerk(cfg["ziel_kennung"])
    if platte is None:
        einmal_taeglich("erinnert", "Letzte Sicherung ist über 7 Tage alt. Bitte die USB-Platte anschließen.")
        return 0
    try:
        sichern(cfg, platte / "mobilithek-sicherung")
    except Exception as e:
        log.exception("Sicherung fehlgeschlagen")
        einmal_taeglich("fehler", f"Sicherung fehlgeschlagen, die vorige bleibt erhalten: {e}"[:240])
        return 1
    stand_merken(gesichert=time.time(), fehler=0, erinnert=0)
    log.info("Sicherung fertig: %s", platte)
    melden("Sicherung fertig. Die USB-Platte kann ausgeworfen werden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
