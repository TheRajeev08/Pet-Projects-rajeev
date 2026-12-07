"""Keep execution failure, unexecuted plans and stale/held measurement dates distinct."""
import datetime as dt

from .sources import trailing_unhealthy
from . import registry

FEEDS = tuple((f["id"], f["query_id"], f["label"], f.get("healthy_key"), f["sla_days"])
              for f in registry.feeds("pulse"))
RANK = {"ok": 0, "stale": 1, "suspect": 2, "failed": 3, "missing": 4, "not_connected": 1,
        "planned": 1, "attempted": 1, "skipped": 1}


def feed_status(src, today, th, ledger=None):
    """Return a list of feed dicts with state, as_of and a short message."""
    out = []
    for feed, qid, label, key, sla in FEEDS:
        f = src["files"].get(qid)
        run_feed = (ledger or {}).get("feeds", {}).get(feed, {})
        st = {"feed": feed, "qid": qid, "label": label, "state": "ok", "as_of": None, "messages": [],
              "raw_date": f and f["raw_date"], "via": f and f["via"], "rows": f and f["rows"], "held": [],
              "sla_days": sla, "critical": registry.get(feed)["critical"], "run_state": run_feed.get("state", "unrecorded")}
        if not f:
            st["state"] = run_feed.get("state", "missing")
            if st["state"] == "collected":
                st["state"] = "missing"
            st["messages"].append("never collected")
            out.append(st)
            continue
        if f["raw_date"] < today or (ledger and f.get("run_id") != ledger["run_id"]):
            st["state"] = run_feed.get("state", "skipped")
            if st["state"] == "collected":
                st["state"] = "suspect"
            st["messages"].append(f"not collected in this run; last-good collection {f['raw_date']}")
        if key:
            healthy = src["healthy"].get(key) or set()
            meta = src["meta"].get(key) or []
            st["as_of"] = max(healthy) if healthy else None
            n = trailing_unhealthy(meta, healthy)
            if n:
                held = [d for d, _, _ in meta[-n:]]
                st["held"] = held
                why = src["unhealthy_why"][key].get(held[-1], "incomplete")
                days = "latest day" if n == 1 else f"latest {n} days"
                st["messages"].append(f"{days} held back by the circuit breaker ({why})")
                if n >= th["suspect_alert_days"] and st["state"] == "ok":
                    st["state"] = "suspect"
            if not healthy:
                st["messages"].append("no complete days in the window")
                if st["state"] == "ok":
                    st["state"] = "suspect"
        elif feed == "book":
            st["as_of"] = f["raw_date"]
        elif feed == "attributes":
            dates = [a.get("measurement_date") for a in src["attrs"].values() if a.get("measurement_date")]
            st["as_of"] = max(dates) if dates else None
            if not dates:
                st["messages"].append("no dated C360 attributes in the source")
                if st["state"] == "ok":
                    st["state"] = "suspect"
        if st["as_of"] and st["state"] == "ok":
            age = (dt.date.fromisoformat(today) - dt.date.fromisoformat(st["as_of"])).days
            if age > sla:
                st["state"] = "stale"
                st["messages"].append(f"latest usable data is {age} days old (SLA {sla} days)")
        st["last_good"] = st["as_of"] or st["raw_date"]
        out.append(st)
    return out


def overall(feeds, build_error=None):
    if build_error:
        return "failed"
    worst = max((RANK[f["state"]] for f in feeds if not f.get("optional")), default=0)
    return {0: "ok", 1: "stale", 2: "suspect", 3: "failed", 4: "missing"}[worst]
