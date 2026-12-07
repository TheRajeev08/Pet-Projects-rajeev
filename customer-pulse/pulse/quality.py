"""Offline smoke checks, not a substitute for the upstream KQL/SOQL compiler."""
import datetime as dt
import json
import os
import re
from pathlib import Path

from . import registry


class QualityError(ValueError):
    pass


def syntax_issues(text, language="kql"):
    # Strip literals/comments, but retain operators and unquoted identifiers.
    code = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/|\[['\"][^'\"]*['\"]\]|'(?:''|\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", " ", text)
    errors = []
    stack = []
    for char in code:
        if char in "({[":
            stack.append(char)
        elif char in ")}]":
            if not stack or stack.pop() != {")": "(", "}": "{", "]": "["}[char]:
                errors.append("Unbalanced delimiters")
                break
    if stack:
        errors.append("Unclosed delimiter")
    if language == "soql":
        if not re.search(r"\bSELECT\b[\s\S]+\bFROM\s+\w+", code, re.I):
            errors.append("SOQL requires SELECT fields FROM object")
        if "|" in code or re.search(r"\blet\s+\w+\s*=", code, re.I):
            errors.append("KQL syntax in SOQL")
    else:
        if re.search(r"\blet\s+(latest|kind)\s*=", code, re.I):
            errors.append("Reserved KQL identifier in let binding (latest/kind); rename or quote it")
        without_join_option = re.sub(r"\b(join|union)\s+kind\s*=\s*\w+", r"\1", code, flags=re.I)
        if re.search(r"\bkind\b", without_join_option, re.I):
            errors.append("Bare KQL kind identifier; use ['kind']")
        for binding in re.finditer(r"\blet\s+\w+\s*=", code):
            if ";" not in code[binding.end():]:
                errors.append("Unterminated let binding")
    return list(dict.fromkeys(errors))


def query_smoke():
    registry.check_inventory()
    files = {f["query_file"] for f in registry.feeds() if (f["query_file"] or "").endswith((".kql", ".soql"))}
    files.update(registry.document()["query_includes"])
    issues = []
    for name in sorted(files):
        text = (registry.ROOT / name).read_text(encoding="utf-8")
        text = re.sub(r"\{\{\w+\}\}", "synthetic", text)
        issues.extend({"source": name, "message": msg} for msg in syntax_issues(text, Path(name).suffix[1:]))
    return issues


def row_issues(contract, rows, previous=None):
    issues = []
    if contract["id"] == "q21":
        def unpack(items):
            packed = [r.get("rows", []) for r in items]
            return [r for value in packed for r in (json.loads(value) if isinstance(value, str) else value)]
        try:
            rows, previous = unpack(rows), unpack(previous) if previous is not None else None
            contract = {**contract, "row_key": "owner_id"}
        except (ValueError, TypeError):
            return ["Malformed packed opportunity rows"]
    if any(not isinstance(row, dict) for row in rows):
        return ["Malformed source row"]
    key = contract.get("row_key")
    if key and any(not r.get(key) for r in rows):
        issues.append(f"Null identity key: {key}")
    identities = {}
    for row in rows:
        identity = row.get(key) if key else row.get("owner_id")
        if identity in (None, "__meta__"):
            continue
        stamp = row.get("stamp") or row.get("data_residency_stamp")
        if row.get("namespace") == "proxima" and not stamp:
            issues.append("Regional enterprise missing explicit identity stamp")
        attribution = row.get("sf_id") or row.get("salesforce_account_id")
        if key == "Id":
            attribution = row.get("Name")
        if attribution:
            scoped = (identity, stamp, row.get("owner_type"))
            if scoped in identities and identities[scoped] != attribution:
                issues.append("Conflicting account attribution for one source identity")
            identities[scoped] = attribution
    return list(dict.fromkeys(issues)) + row_count_issues(rows, previous)


def row_count_issues(rows, previous):
    limits = registry.document()["quality"]
    if previous is not None and len(previous) >= limits["minimum_baseline_rows"] and len(rows) < len(previous) * limits["minimum_row_ratio"]:
        return [f"Large row-count drop: {len(rows)} vs {len(previous)} previous rows"]
    return []


def measurement_date(doc):
    dates = [str(row[key])[:10] for row in dated_rows(doc) for key in ("asof", "as_of", "measurement_date", "source_date")
             if isinstance(row, dict) and row.get(key) and re.match(r"^\d{4}-\d\d-\d\d", str(row[key]))]
    return max(dates, default=None)


def dated_rows(doc):
    result = (doc or {}).get("result") or {}
    columns = [c if isinstance(c, str) else c.get("name") for c in result.get("columns", [])]
    return [dict(zip(columns, r)) if isinstance(r, list) else r
            for r in result.get("records", result.get("rows", []))]


def evaluate_pulse(cfg, today):
    from . import sources, paths
    from .util import read_json

    issues = [{**i, "critical": True} for i in query_smoke()]
    # This file is written before the Copilot builder publishes a model, including on failure.
    copilot_home = Path(paths.copilot_model_path(cfg)).parent
    copilot_cfg = read_json(copilot_home / "config.json") or {}
    quality_file = Path(os.path.expanduser(copilot_cfg.get("data_dir") or str(copilot_home / "data"))) / "quality.json"
    copilot_quality = read_json(quality_file)
    if isinstance(copilot_quality, dict) and copilot_quality.get("date") and copilot_quality["date"] <= today:
        issues.extend(copilot_quality.get("issues", []))
    for qid, contract in registry.query_contracts("pulse").items():
        day, doc = sources.latest_raw(cfg, qid, upto=today)
        if doc is None:
            continue
        older = [d for d in sources.raw_dates(cfg, qid) if d < day]
        previous = dated_rows(read_json(sources.raw_path(cfg, older[-1], qid))) if older else None
        issues.extend({"source": contract["id"], "message": msg, "critical": contract["critical"]}
                      for msg in row_issues(contract, dated_rows(doc), previous))
    return {"issues": issues, "blocked": any(i["critical"] for i in issues)}


def age(day, today):
    try:
        return (dt.date.fromisoformat(today[:10]) - dt.date.fromisoformat(day[:10])).days
    except (TypeError, ValueError):
        return None


def send_blockers(model, status=None, today=None):
    contracts = {f["id"]: f for f in registry.feeds()}
    blockers = [f"{s['label']}: {s['state']}" for s in model.get("sources", [])
                if contracts.get(s["feed"], {}).get("critical") and s["state"] != "ok"]
    blockers += [f"{i['source']}: {i['message']}" for i in model.get("quality", {}).get("issues", []) if i["critical"]]
    if (status or {}).get("build_error"):
        blockers.append("Latest build failed; previous dashboard retained")
    if today and model.get("date") != today:
        blockers.append("Dashboard was not built for today")
    return blockers
