"""Use the sibling Pulse source contract, without loading config or querying any source."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "customer-pulse"))
from pulse import registry, ledger, quality  # noqa: E402
from pulse.util import atomic_write_json, read_json  # noqa: E402


def audit(day, raw, meta, data_dir):
    issues = [{**i, "critical": True} for i in quality.query_smoke()]
    for qid, contract in registry.query_contracts("copilot").items():
        if qid not in raw:
            if contract["critical"]:
                issues.append({"source": contract["id"], "message": "Critical query has no current-run result", "critical": True})
            continue
        previous = sorted(p for p in (Path(data_dir) / "raw").glob(f"*/{qid}.json")
                          if p.parent.name < day)
        prior = quality.dated_rows(read_json(previous[-1])) if previous else None
        problems = quality.row_issues(contract, raw[qid], prior)
        for problem in problems:
            issues.append({"source": contract["id"], "message": problem, "critical": contract["critical"]})
        if problems and not contract["critical"]:
            # Do not publish malformed optional rows as current evidence.
            raw.pop(qid)
            meta.pop(qid, None)
    result = {"date": day, "issues": issues, "blocked": any(i["critical"] for i in issues)}
    atomic_write_json(Path(data_dir) / "quality.json", result)
    if result["blocked"]:
        raise quality.QualityError("; ".join(f"{i['source']}: {i['message']}" for i in issues if i["critical"]))
    return result


def enrich(model, data_dir, checks):
    run = read_json(Path(data_dir) / "active_run.json")
    states = []
    for contract in registry.feeds("copilot"):
        qid = contract["query_id"]
        if not qid:
            continue
        meta = model.get("sources", {}).get(qid, {})
        as_of = model.get("asof", {}).get(qid)
        collected = meta.get("collected_from")
        elapsed = quality.age(as_of or collected, model["data_date"])
        state = "missing" if qid in model.get("missing_sources", []) else "ok"
        collection_age = quality.age(collected, model["data_date"])
        if meta.get("carried_from") or (elapsed is not None and elapsed > contract["sla_days"]) or (
                collection_age is not None and collection_age > contract["collection_sla_days"]):
            state = "stale"
        if not as_of and not collected:
            state = "missing"
        states.append({"feed": contract["id"], "label": contract["label"], "state": state,
                       "as_of": as_of, "collected_at": collected, "last_good": as_of or collected,
                       "sla_days": contract["sla_days"], "critical": contract["critical"]})
    saved = ledger.measurements(run["run_id"], states, str(Path(data_dir) / "ledger")) if run else None
    model.update(registry=registry.snapshot(), run_ledger=saved, quality=checks, source_freshness=states)
