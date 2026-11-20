"""Pipeline registry: name -> module exposing SOURCE and run(con, refresh, limit)."""
from importlib import import_module

PIPELINES = {
    "ltb_orders": "etl.pipelines.ltb_orders",
    "neighbourhood_profiles": "etl.pipelines.neighbourhood_profiles",
}


def get(name: str):
    if name not in PIPELINES:
        raise KeyError(f"unknown pipeline {name!r}; choose from {sorted(PIPELINES)}")
    return import_module(PIPELINES[name])
