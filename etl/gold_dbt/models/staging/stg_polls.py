"""Abrufprotokoll der dyn-Abos (db/1_bronze/abrufe/polls*.csv).
Je Datei einzeln gelesen: Laptop-Protokoll endet mit LF, VM-Protokoll mit CRLF.
(dbt rendert diese Datei mit Jinja: keine doppelten geschweiften Klammern und keine Backslashes verwenden.)"""
import os
from pathlib import Path

LEER = "SELECT NULL::TIMESTAMPTZ ts_utc, NULL::VARCHAR name, NULL::INTEGER http WHERE false"
SPALTEN = ("{'ts_utc': 'TIMESTAMPTZ', 'name': 'VARCHAR', 'http': 'INTEGER', 'bytes': 'BIGINT', "
           "'ms': 'BIGINT', 'file': 'VARCHAR', 'error': 'VARCHAR'}")


def model(dbt, session):
    dbt.config(materialized="table")
    files = sorted(Path(os.environ["MOBILITHEK_ABRUFE"]).glob("polls*.csv"))
    if not files:
        return session.sql(LEER)
    teile = [f"""SELECT ts_utc, name, http FROM read_csv('{f.as_posix()}', header = true, quote = '"', escape = '"',
                 strict_mode = false, columns = {SPALTEN})
             WHERE ends_with(name, '_dyn')""" for f in files]
    return session.sql(" UNION ALL ".join(teile))
