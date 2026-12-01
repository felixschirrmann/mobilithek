"""Abostart aus dem letzten Gold-Stand: einmal festgestellt, bleibt er (polls.csv wird später rotiert)."""
import os
from pathlib import Path

import pyarrow.parquet as pq

LEER = "SELECT NULL::VARCHAR betreiber, NULL::TIMESTAMPTZ abostart WHERE false"


def model(dbt, session):
    dbt.config(materialized="table")
    gold = Path(os.environ["MOBILITHEK_GOLD"])
    alt = gold / "dim_abo.parquet"
    if not alt.exists():
        alt = gold / "abos.parquet"  # Name bis 30.11.2026
    if not alt.exists():
        return session.sql(LEER)
    # Spalte hieß bis 30.11.2026 "betreiber", seitdem "quelle"
    col = "quelle" if "quelle" in pq.ParquetFile(alt).schema_arrow.names else "betreiber"
    return session.sql(f"SELECT {col} AS betreiber, abostart FROM read_parquet('{alt.as_posix()}')")
