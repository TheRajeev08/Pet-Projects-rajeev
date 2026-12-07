"""Private per-run ledger. Planning, execution and last-good evidence are separate facts."""
import os
import re

from . import paths, registry
from .util import atomic_write_json, iso_now, read_json


def path(run_id, folder=None):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", str(run_id)):
        raise ValueError("Invalid run ledger ID")
    return os.path.join(folder or os.path.join(paths.state_dir(), "ledger"), f"{run_id}.json")


def load(run_id, folder=None):
    return read_json(path(run_id, folder)) if run_id else None


def start(run, feed_ids, folder=None):
    doc = load(run["run_id"], folder) or {
        "schema_version": 1, "registry_version": registry.document()["schema_version"],
        "run_id": run["run_id"], "date": run["date"], "started_at": run["started_at"], "feeds": {}}
    for contract in registry.feeds():
        doc["feeds"].setdefault(contract["id"], {"state": "skipped", "planned": False, "attempted": False,
                                               "collected": False, "failed": False, "skipped": True, "as_of": None,
                                               "reason": "Not scheduled in this run"})
    for feed_id in feed_ids:
        registry.get(feed_id)
        if not doc["feeds"][feed_id]["planned"]:
            doc["feeds"][feed_id].update(state="planned", planned=True, skipped=False, reason=None)
    atomic_write_json(path(run["run_id"], folder), doc, indent=2)
    return doc


def record(run, feed_ids, state, *, folder=None, as_of=None, rows=None, reason=None, collected_at=None):
    if state not in ("planned", "attempted", "collected", "failed", "skipped"):
        raise ValueError("Unknown ledger state")
    doc = start(run, feed_ids, folder)
    for feed in feed_ids:
        old = doc["feeds"][feed]
        old.update({"state": state, "attempted": old["attempted"] or state in ("attempted", "collected", "failed"),
                    "collected": old["collected"] or state == "collected", "failed": state == "failed",
                    "skipped": state == "skipped", "reason": reason, "updated_at": iso_now()})
        if state == "collected":
            old.update({"as_of": as_of, "rows": rows, "collected_at": collected_at or iso_now(),
                        "last_good": as_of or (collected_at or iso_now())[:10]})
    atomic_write_json(path(run["run_id"], folder), doc, indent=2)
    return doc


def measurements(run_id, statuses, folder=None):
    """Persist validated model dates, never substitute the build date for measurement time."""
    doc = load(run_id, folder)
    if not doc:
        return None
    for item in statuses:
        entry = doc["feeds"].get(item["feed"])
        if entry and entry["collected"]:
            entry["as_of"] = item.get("as_of")
            entry["last_good"] = item.get("last_good") or item.get("as_of")
    atomic_write_json(path(run_id, folder), doc, indent=2)
    return doc


def for_query(qid, group="pulse"):
    return [f["id"] for f in registry.feeds(group) if f["query_id"] == qid]
