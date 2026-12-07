"""Use the sibling Pulse source contract, without loading config or querying any source."""
import datetime as dt
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "customer-pulse"))
from pulse import registry, ledger, quality  # noqa: E402
from pulse.util import atomic_write_json, decode_dynamic, read_json  # noqa: E402

WEEKS = 13


def num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def proxima_weeks(rows):
    """q23 returns one bag per stamp-qualified surrogate. Quarantine conflicting bags on both sides."""
    grouped, out, gaps = {}, {}, {}
    for r in rows:
        if not isinstance(r, dict):
            gaps[""] = "q23: Invalid regional row without an account; withheld."
            continue
        tenant = r.get("tenant")
        grouped.setdefault(tenant if isinstance(tenant, str) else None, []).append(r)
    for tenant, bags in grouped.items():
        r = bags[0]
        aid, slug, stamp = (r.get(k) for k in ("id", "slug", "stamp"))
        try:
            points = decode_dynamic(r.get("points"))
            if (len(bags) != 1 or not all(isinstance(v, str) and v.strip() == v and v for v in (tenant, aid, slug, stamp))
                    or stamp.lower() in ("dotcom", "github.com", "proxima")):
                raise ValueError("Missing or conflicting regional tenant/account identity")
            if (not isinstance(points, list) or not 1 <= len(points) <= WEEKS
                    or type(r.get("row_count")) is not int or r["row_count"] != len(points)):
                raise ValueError("Incomplete regional weekly series")
            weekly = {}
            for point in points:
                week = point.get("week") if isinstance(point, dict) else None
                if not isinstance(week, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", week) or week in weekly:
                    raise ValueError("Duplicate or invalid regional reporting week")
                dt.date.fromisoformat(week)
                values = {k: num(point.get(k)) for k in ("licensed", "users", "aiu", "gross", "billable")}
                if any(point.get(k) is not None and v is None for k, v in values.items()):
                    raise ValueError("Invalid regional weekly count or amount")
                if any(v is not None and (v < 0 or not v.is_integer()) for v in (values["licensed"], values["users"])):
                    raise ValueError("Invalid regional weekly user count")
                weekly[week] = {"tenant": tenant, "slug": slug, "stamp": stamp, "week": week, **values}
            out.setdefault(aid, []).extend(weekly.values())
        except ValueError as exc:
            for bag in bags:
                gaps[bag["id"] if isinstance(bag.get("id"), str) else ""] = f"q23: {exc}; affected tenant withheld."
    for points in out.values():
        points.sort(key=lambda p: (p["week"], p["tenant"]), reverse=True)
    return out, gaps


def audit(day, raw, meta, data_dir, *, regional_data=None):
    issues = [{**i, "critical": True} for i in quality.query_smoke()]
    for qid, contract in registry.query_contracts("copilot").items():
        if qid not in raw:
            if contract["critical"]:
                issues.append({"source": contract["id"], "message": "Critical query has no current-run result", "critical": True})
            continue
        previous = sorted(p for p in (Path(data_dir) / "raw").glob(f"*/{qid}.json")
                          if p.parent.name < day)
        prior = quality.dated_rows(read_json(previous[-1])) if previous else None
        if qid == "23":
            regional, gaps = regional_data if regional_data is not None else proxima_weeks(raw[qid])
            # Identity and value checks quarantine whole tenants, not their healthy neighbors.
            # The independent count-drop gate still compares the full incoming packets.
            problems = quality.row_count_issues(raw[qid], prior)
            if gaps and not regional:
                problems.append("No valid regional tenants; malformed or ambiguous rows withheld")
            elif gaps and not problems:
                issues.append({"source": contract["id"], "message": "Malformed or ambiguous regional tenants withheld",
                               "state": "partial", "critical": False})
        else:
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
        if any(i.get("state") == "partial" and i["source"] == contract["id"] for i in checks["issues"]):
            state = "partial"
        states.append({"feed": contract["id"], "label": contract["label"], "state": state,
                       "as_of": as_of, "collected_at": collected, "last_good": as_of or collected,
                       "sla_days": contract["sla_days"], "critical": contract["critical"]})
    saved = ledger.measurements(run["run_id"], states, str(Path(data_dir) / "ledger")) if run else None
    model.update(registry=registry.snapshot(), run_ledger=saved, quality=checks, source_freshness=states)
