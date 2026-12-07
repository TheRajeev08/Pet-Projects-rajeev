"""Synthetic quality gates and run provenance; no config, session or customer reads."""
import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_dashboard as builder
import refresh
import source_contracts as contracts
from test_refresh import QUERY, STAMP, hook


class SourceContractsTest(unittest.TestCase):
    def test_critical_gate_and_optional_quarantine(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = {qid: [{"Id" if qid == "01" else "id": "synthetic"}] for qid in ("01", "06", "07", "09")}
            raw["20"] = [{"owner_id": None}]
            meta = {qid: {"rows": 1} for qid in raw}
            result = contracts.audit("2030-01-02", raw, meta, folder)
            self.assertFalse(result["blocked"])
            self.assertNotIn("20", raw)
            self.assertNotIn("20", meta)
            self.assertEqual(result["issues"][0]["source"], "q20")
            raw.pop("07")
            with self.assertRaises(contracts.quality.QualityError):
                contracts.audit("2030-01-02", raw, meta, folder)
            self.assertTrue(json.loads((Path(folder) / "quality.json").read_text())["blocked"])

    def test_same_day_prior_run_is_not_current_evidence(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(builder, "DATA", folder):
            root = Path(folder)
            (root / "raw/2030-01-02").mkdir(parents=True)
            (root / "active_run.json").write_text(json.dumps({"run_id": "new", "date": "2030-01-02"}))
            for qid, run in (("06", "old"), ("07", "new")):
                (root / f"raw/2030-01-02/{qid}.json").write_text(json.dumps({
                    "run_id": run, "result": {"rows": [{"id": "synthetic"}]}}))
            with contextlib.redirect_stderr(io.StringIO()):
                _, raw, meta = builder.load_raw("2030-01-02")
            self.assertEqual(set(raw), {"07"})
            self.assertEqual(set(meta), {"07"})

    def test_enterprise_evidence_requires_both_stamp_contract_and_run(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(builder, "DATA", folder), \
                patch.object(refresh, "DATA", folder), contextlib.redirect_stderr(io.StringIO()):
            day = "2030-01-02"
            root = Path(folder)
            contracts.atomic_write_json(root / "active_run.json", {"date": day, "run_id": "current"})
            def packet(date, qid, run, scoped):
                contracts.atomic_write_json(root / "raw" / date / f"{qid}.json", {
                    "run_id": run, **({"identity_contract": "stamp-scoped-v1"} if scoped else {}),
                    "result": {"rows": [{"slug": "synthetic"}]}})
            packet(day, "13", "earlier", True)
            packet(day, "14", "current", False)
            packet(day, "15", "current", True)
            packet("2030-01-01", "13", "yesterday", True)
            packet("2030-01-01", "14", "yesterday", False)
            _, raw, meta = builder.load_raw(day)
            self.assertEqual(set(raw), {"15"})
            self.assertEqual(refresh.owned_slugs(day), [])
            self.assertEqual(builder.carry_forward(day, raw, meta), {"13": "2030-01-01"})
            self.assertEqual(set(raw), {"13", "15"})

    def test_regional_quarantine_survives_collection_audit_and_publication(self):
        day, aid = "2030-01-06", "synthetic"
        run = {"date": day, "run_id": "regional", "started_at": day + "T00:00:00Z"}
        q = {**QUERY, "qid": "23", "query": "// qid:23 db:rev_source\nsynthetic_regional"}
        good = {"id": aid, "tenant": "good", "stamp": "region-a", "slug": "tenant", "row_count": 1,
                "points": [{"week": "2030-01-05", "users": 2, "aiu": "12.50", "gross": "0"}]}
        conflict = {**good, "tenant": "ambiguous"}
        event = hook(query=q["query"], result={"columns": [], "rows": [None, good, conflict, {**conflict, "id": "other"}]})
        event["timestamp"] = day + "T01:00:00Z"
        with tempfile.TemporaryDirectory() as folder, patch.object(builder, "DATA", folder), \
                patch.object(refresh, "DATA", folder), patch.object(refresh, "queries", return_value=[q]), \
                patch.object(refresh, "iter_events", return_value=[event]), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            root = Path(folder)
            contracts.atomic_write_json(root / "active_run.json", run)
            contracts.atomic_write_json(root / "raw/2030-01-05/23.json", {"result": {"rows": [None]}})
            refresh.cmd_collect(argparse.Namespace(date=day, session="synthetic"))
            for qid, rows in {"01": [{"Id": aid, "Name": aid}], "06": [], "09": [],
                              "07": [{"id": aid, "asof": "2030-01-04", "cols": "wk,ai_units,max_daily_users",
                                      "s": [0, 20, 1]}]}.items():
                contracts.atomic_write_json(root / "raw" / day / f"{qid}.json", {"run_id": run["run_id"],
                                            "collected_from": event["timestamp"], "result": {"rows": rows}})
            out = root / "dashboard.html"
            with patch.object(sys, "argv", ["build_dashboard.py", "--date", day, "--out", str(out)]):
                builder.main()
            model = json.loads((root / "model.json").read_text())
            account, = model["accounts"]
            self.assertEqual((account["aiu"][0], account["ubb_users"][0]), (20, 1))
            point, = account["proxima_weekly"]
            self.assertEqual((point["tenant"], point["week"], point["aiu"], point["users"], point["gross"], point["billable"]),
                             ("good", "2030-01-05", 12.5, 2, 0, None))
            self.assertIn("withheld", account["proxima_weekly_warning"])
            self.assertIn('"tenant":"good"', out.read_text())
            self.assertNotIn('"tenant":"ambiguous"', out.read_text())
            self.assertEqual(model["asof"]["07"], "2030-01-04")
            self.assertEqual(model["run_ledger"]["feeds"]["q23"]["as_of"], point["week"])
            self.assertEqual(next(s["state"] for s in model["source_freshness"] if s["feed"] == "q23"), "partial")
            quality = json.loads((root / "quality.json").read_text())
            self.assertFalse(quality["blocked"])
            self.assertEqual([(i["source"], i["state"]) for i in quality["issues"]], [("q23", "partial")])

    def test_regional_source_wide_quarantine_when_all_invalid_or_row_count_collapses(self):
        with tempfile.TemporaryDirectory() as folder:
            prior = Path(folder) / "raw/2030-01-01/23.json"
            good = {"id": "a", "tenant": "key", "slug": "synthetic", "stamp": "region", "row_count": 1,
                    "points": [{"week": "2029-12-29", "users": 2}]}
            for rows, previous, expected in (([None], [], "No valid regional tenants"),
                                              ([good], [{**good, "tenant": str(i)} for i in range(10)], "Large row-count drop")):
                with self.subTest(expected=expected):
                    contracts.atomic_write_json(prior, {"result": {"rows": previous}})
                    raw = {"01": [{"Id": "a"}], "06": [], "07": [], "09": [], "23": rows}
                    meta = {"23": {"rows": len(rows)}}
                    checks = contracts.audit("2030-01-02", raw, meta, folder)
                    self.assertFalse(checks["blocked"])
                    self.assertIn(expected, checks["issues"][0]["message"])
                    self.assertEqual(set(raw), {"01", "06", "07", "09"})
                    self.assertNotIn("23", meta)

    def test_collector_scopes_attempts_to_run_and_records_rejections(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(refresh, "DATA", folder), \
                patch.object(refresh, "queries", return_value=[QUERY]), patch.object(refresh, "owned_slugs", return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            run = {"run_id": "new", "date": "2030-01-02", "started_at": STAMP, "session": "synthetic"}
            contracts.atomic_write_json(Path(folder) / "active_run.json", run)
            args = argparse.Namespace(session="synthetic", date=run["date"])
            older = hook()
            older["timestamp"] = "2030-01-02T03:04:04Z"
            for events, expected in (([older], "planned"), ([hook(result={"columns": [], "rows": [{}] * 1000})], "failed"),
                                     ([hook(result={"isError": True, "error": "Synthetic query compiler error"})], "failed")):
                with patch.object(refresh, "iter_events", return_value=events):
                    with self.assertRaises(SystemExit):
                        refresh.cmd_collect(args)
                saved = contracts.ledger.load("new", str(Path(folder) / "ledger"))
                self.assertEqual(saved["feeds"]["q17"]["state"], expected)
            with self.assertRaisesRegex(ValueError, "this session"):
                refresh.cmd_collect(argparse.Namespace(session="other", date=run["date"]))

    def test_measurement_date_does_not_advance_to_collection_date(self):
        with tempfile.TemporaryDirectory() as folder:
            run = {"run_id": "new", "date": "2030-01-02", "started_at": STAMP}
            contracts.atomic_write_json(Path(folder) / "active_run.json", run)
            contracts.ledger.record(run, ["q07"], "collected", folder=str(Path(folder) / "ledger"))
            model = {"data_date": run["date"], "asof": {"07": "2029-12-01"},
                     "sources": {"07": {"collected_from": STAMP}}, "missing_sources": []}
            contracts.enrich(model, folder, {"issues": []})
            state = next(s for s in model["source_freshness"] if s["feed"] == "q07")
            self.assertEqual(state["state"], "stale")
            self.assertEqual(model["run_ledger"]["feeds"]["q07"]["as_of"], "2029-12-01")
