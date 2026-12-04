"""Feste Parquet-Schemas der silver-Tabellen (db/SCHEMA.md, Abschnitt 3)."""
import pyarrow as pa

TS = pa.timestamp("us", tz="UTC")
S, F, I, B = pa.string(), pa.float64(), pa.int32(), pa.bool_()

COMMON = [("sub", S), ("betreiber", S), ("fetched_utc", TS), ("source_file", S)]

STATUS_EVENTS = pa.schema(COMMON + [
    ("publication_time", TS), ("operator_bna", S), ("site_id", S), ("station_id", S), ("point_id", S),
    ("status", S), ("status_kategorie", S), ("operation_status", S), ("opening_status", S),
    ("last_updated", TS), ("current_power_kw", F), ("remaining_min", F), ("status_text", S),
    ("aus_gesamtstand", B),
])

# je Paket, das als Gesamtstand gekennzeichnet ist oder keinen messageContainer hat (dyn)
GESAMTSTAENDE = pa.schema(COMMON + [
    ("publication_time", TS), ("container", B), ("protokoll", S), ("n_lp", I), ("n_bekannt", I),
    ("vollstaendig", B), ("n_korrektur", I), ("n_nicht_gemeldet", I),
])

PREISE = pa.schema(COMMON + [
    ("quelle", S), ("point_id", S), ("rate_id", S), ("rate_last_updated", TS), ("rate_name", S),
    ("rate_policy", S), ("currency", S), ("price_type", S), ("value", F), ("tax_included", B),
    ("tax_rate", F), ("from_minute", I), ("to_minute", I), ("price_cap", F), ("valid_from", TS),
    ("valid_to", TS), ("time_from", S), ("time_to", S), ("days", S), ("payment_means", S),
    ("price_note", S), ("gueltig_ab", TS),
])

SCD = [("gueltig_von", TS), ("gueltig_bis", TS), ("hash", S)]

DIM_STANDORT = pa.schema(COMMON + SCD + [
    ("operator_bna", S), ("site_id", S), ("site_name", S), ("site_type", S), ("brand", S),
    ("operator_id", S), ("operator_name", S), ("owner_name", S), ("lat", F), ("lon", F), ("street", S),
    ("postcode", S), ("city", S), ("country", S), ("nuts", S), ("timezone", S), ("opening_hours", S),
    ("accessibility", S), ("last_updated", TS),
])

DIM_STATION = pa.schema(COMMON + SCD + [
    ("site_id", S), ("station_id", S), ("bnetza_id", S), ("total_max_kw", F), ("number_of_points", I),
    ("auth_methods", S), ("parking_spaces", I), ("roofed", B), ("illuminated", B), ("vehicle_categories", S),
    ("operator_id", S), ("operator_name", S), ("lat", F), ("lon", F), ("street", S), ("postcode", S),
    ("city", S), ("country", S), ("nuts", S), ("opening_hours", S), ("last_updated", TS),
])

DIM_LADEPUNKT = pa.schema(COMMON + SCD + [
    ("site_id", S), ("station_id", S), ("point_id", S), ("evse_id", S), ("current_type", S),
    ("max_power_kw", F), ("connectors", S), ("number_of_connectors", I), ("voltage", F), ("max_current", F),
    ("charging_mode", S), ("usage_type", S), ("green_energy", B), ("smart_charging", S), ("last_updated", TS),
])


def table(rows: list[dict], schema: pa.Schema) -> pa.Table:
    return pa.Table.from_pylist([{f.name: r.get(f.name) for f in schema} for r in rows], schema=schema)
