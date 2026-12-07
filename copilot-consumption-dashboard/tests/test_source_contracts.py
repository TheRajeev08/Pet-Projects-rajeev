"""Synthetic quality gates and run provenance; no config, session or customer reads."""
import argparse
import contextlib
import io
import json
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
