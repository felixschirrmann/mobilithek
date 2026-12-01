"""Abos aus config/config.toml: je Quelle (Name ohne _dyn/_stat) Sammelanbieter ja/nein und aktives dyn-Abo."""
import os
import tomllib

import pyarrow as pa


def model(dbt, session):
    dbt.config(materialized="table")
    with open(os.environ["MOBILITHEK_CONFIG"], "rb") as f:
        subs = tomllib.load(f).get("subscription", [])
    q = {}
    for s in subs:
        b = s["name"].rsplit("_", 1)[0] if s["name"].endswith(("_dyn", "_stat")) else s["name"]
        e = q.setdefault(b, {"aggregator": False, "dyn_abo": False})
        e["aggregator"] |= bool(s.get("aggregator", False))
        e["dyn_abo"] |= s.get("kind") == "dynamic" and s.get("enabled", True)
    return pa.table({"betreiber": pa.array(list(q), pa.string()),
                     "aggregator": pa.array([v["aggregator"] for v in q.values()], pa.bool_()),
                     "dyn_abo": pa.array([v["dyn_abo"] for v in q.values()], pa.bool_())})
