"""Versioned source contracts, shared by both builders. No customer data or network reads."""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = ROOT / "customer-pulse" / "canvas" / "sources.json"


@lru_cache(maxsize=1)
def document():
    with REGISTRY_PATH.open(encoding="utf-8") as file:
        doc = json.load(file)
    if doc.get("schema_version") != 1:
        raise ValueError("Unsupported source registry version")
    return doc


def feeds(group=None):
    doc = document()
    result = [{**doc["defaults"], **doc["groups"][f["group"]], **f} for f in doc["feeds"]]
    return [f for f in result if group is None or f["group"] == group]


def get(feed):
    return next(f for f in feeds() if f["id"] == feed)


def snapshot():
    return {"schema_version": document()["schema_version"], "feeds": feeds(),
            "regional_identity": document()["regional_identity"]}


def query_contracts(group):
    return {f["query_id"]: f for f in feeds(group) if f["query_id"]}


def check_inventory():
    declared = {f["query_file"] for f in feeds() if f["query_file"]} | set(document()["query_includes"])
    actual = {str(p.relative_to(ROOT)) for folder in ("customer-pulse", "copilot-consumption-dashboard")
              for p in (ROOT / folder / "queries").iterdir() if p.suffix in (".kql", ".soql")}
    missing = actual - declared
    absent = {p for p in declared if not (ROOT / p).is_file()}
    if missing or absent:
        raise ValueError(f"Source registry drift: undeclared={sorted(missing)}, absent={sorted(absent)}")
    ids = [f["id"] for f in feeds()]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate source registry IDs")
    return True
