"""Private, per-tenant observations from Revenue get_licensing_summary (not historical billing)."""
import datetime as dt
import glob
import os
import re

from . import paths, sources
from .util import atomic_write_json, read_json


def slug(value):
    if not isinstance(value, str):
        return None
    value = value.lower().removesuffix(".ghe.com")
    return value if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value) else None


PRODUCTS = {
    "GitHub Enterprise": {"purchased": "ghe_purchased", "consumed": "ghe_consumed"},
    "Advanced Security Code Security": {"metered_consumed": "code_security"},
    "Advanced Security Secret Protection": {"metered_consumed": "secret_protection"},
    "Code Quality": {"metered_consumed": "code_quality"},
}
FEATURES = {"Copilot Business": "copilot_business", "Copilot Enterprise": "copilot_enterprise"}
MEASURES = {
    "ghe_purchased": ("ghe", "purchased seats"), "ghe_consumed": ("ghe", "consumed seats"),
    "code_security": ("ghas", "Code Security metered committers"),
    "secret_protection": ("ghas", "Secret Protection metered committers"),
    "code_quality": ("ghas", "Code Quality metered committers"),
    "copilot_business": ("ghcp", "Business seats"), "copilot_enterprise": ("ghcp", "Enterprise seats"),
    "maximum_committers": ("all", "maximum committers"),
}


def _count(v):
    if v is None:
        return None
    if type(v) is not int or v < 0:
        raise ValueError("Invalid licensing count; expected a nonnegative integer")
    return v


def decode(task, result):
    args = task["args"]
    stamp = result.get("stamp") if isinstance(result, dict) else None
    name = slug(args["slug"])
    if (args["namespace"] != "proxima" or not name or not isinstance(stamp, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", stamp) or stamp.lower() in ("dotcom", "github.com", "proxima")
            or slug(result.get("slug")) != name or result.get("error") or result.get("isError")
            or result.get("namespace", "proxima") != "proxima"
            or ("salesforce_account_id" in result and sources.sfid18(result["salesforce_account_id"]) != task["account_ids"][0])
            or (task.get("stamp") and task["stamp"] != stamp)):
        raise ValueError("Proxima licensing identity mismatch or missing stamp/slug; withheld")
    counts = {"maximum_committers": _count(result.get("maximum_committers"))}
    for field in ("products", "product_features"):
        items = result.get(field)
        if items is None:
            continue
        if not isinstance(items, list):
            raise ValueError("Unrecognized licensing product list")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ValueError("Unrecognized licensing product")
            if field == "products":
                mapping = PRODUCTS.get(item["name"], {})
                values = item.get("licenses")
            else:
                mapping = {"seats": FEATURES[item["name"]]} if item["name"] in FEATURES else {}
                values = item
            for key, measure in mapping.items():
                if measure in counts or not isinstance(values, dict):
                    raise ValueError("Duplicate or malformed licensing measure")
                counts[measure] = _count(values.get(key))
    if all(v is None for v in counts.values()):
        raise ValueError("No recognized licensing counts; coverage unknown")
    return {"id": f"proxima:{stamp}:{name}", "slug": name, "stamp": stamp, "namespace": "proxima",
            "account_id": task["account_ids"][0], **{k: counts.get(k) for k in MEASURES}}


def save_day(cfg, day, rows):
    """Same-day targeted collections replace only their successful tenant observations."""
    path = os.path.join(paths.history_dir(cfg), "proxima", day + ".json")
    data = read_json(path) or {}
    for row in rows:
        data.setdefault(row["account_id"], {})[row["id"]] = row
    atomic_write_json(path, data)


def events(cfg, today, account_ids):
    from .seats import observed_changes

    start = (dt.date.fromisoformat(today) - dt.timedelta(days=cfg["history_days"])).isoformat()
    series = {}
    files = sorted(glob.glob(os.path.join(paths.history_dir(cfg), "proxima", "*.json")), reverse=True)
    needed = set()
    for path in files:
        day = os.path.basename(path)[:-5]
        if day > today:
            continue
        if day < start and not needed:
            break
        data = read_json(path)
        for aid in account_ids & data.keys():
            for tenant, row in data[aid].items():
                for measure in MEASURES:
                    value, key = row.get(measure), (aid, tenant, measure)
                    if value is None:
                        continue
                    if day >= start:
                        needed.add(key)
                    elif key not in needed:
                        continue
                    else:
                        needed.remove(key)
                    series.setdefault(key, []).append((day, value))
    out = []
    for (aid, tenant, measure), observations in series.items():
        out.extend(e for e in observed_changes(aid, MEASURES[measure][0], measure, observations[::-1],
                                               cfg["thresholds"], scope=tenant) if e["date"] >= start)
    return out
