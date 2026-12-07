import os
import unittest
from unittest.mock import patch

import fixtures as fx
from pulse import collect, digest, ledger, model, quality, queries, registry, seller, seller_queries, signals
from pulse.util import atomic_write_json


class RegistryTest(fx.HomeCase):
    def test_all_queries_and_collectors_declared(self):
        self.assertTrue(registry.check_inventory())
        ids = {f["id"] for f in registry.feeds()}
        self.assertTrue({"seller." + f for f in seller_queries.FEEDS} <= ids)
        self.assertTrue({"seller." + f for f in seller.TOOLS} <= ids)
        self.assertTrue({"signals_" + f for f in signals.SOURCES} <= ids)
        self.assertTrue({"signals_store", "impact", "settings", "recommendations"} <= ids)
        self.assertEqual(quality.query_smoke(), [])
        for feed in seller_queries.FEEDS:
            self.assertFalse(quality.syntax_issues(seller_queries.render(feed, ["001000000000000000"], fx.DAY1, "synthetic")["query"]))
        for feed in registry.feeds():
            self.assertTrue(all(k in feed for k in ("system", "query_file", "owner", "grain", "primary_key", "cadence",
                                                    "sla_days", "fallback", "pii_class", "consumers")))

    def test_reserved_names_and_balancing(self):
        self.assertTrue(quality.syntax_issues("let latest = T; latest | count"))
        self.assertTrue(quality.syntax_issues("T | project kind = 'a'"))
        self.assertTrue(quality.syntax_issues('T | project x=pack("kind", kind)'))
        self.assertFalse(quality.syntax_issues("let latestRow=T; latestRow | join kind=inner T on id | project ['kind']='x'"))
        self.assertFalse(quality.syntax_issues("T | project message='kind', quoted=\"let latest = x\" // kind"))
        self.assertTrue(quality.syntax_issues("let a=T | count"))
        self.assertTrue(quality.syntax_issues("T | where x in (1, 2"))
        self.assertTrue(quality.syntax_issues("SELECT Id Account", "soql"))

    def test_keys_conflicts_and_row_drops(self):
        contract = registry.get("q15")
        self.assertIn("Null identity key", quality.row_issues(contract, [{}])[0])
        conflict = [{"slug": "one", "sf_id": "a"}, {"slug": "one", "sf_id": "b"}]
        self.assertTrue(quality.row_issues(contract, conflict))
        conflict[0]["stamp"], conflict[1]["stamp"] = "eu", "au"
        self.assertFalse(quality.row_issues(contract, conflict))
        self.assertTrue(quality.row_issues(contract, [{"slug": "one", "namespace": "proxima"}]))
        self.assertTrue(quality.row_issues(contract, [{"slug": "one"}], [{"slug": str(i)} for i in range(10)]))
        self.assertFalse(quality.row_issues(contract, [], []))

    def test_ledger_distinguishes_unexecuted_failed_and_success(self):
        run = {"run_id": "synthetic", "date": fx.DAY1, "started_at": fx.DAY1 + "T00:00:00Z"}
        qs = queries.load(self.cfg(), run["run_id"])
        q = next(q for q in qs if q["qid"] == "p02")
        failed = fx.start_complete("failed", fx.DAY1 + "T01:00:00Z", "query_kusto",
                                   {"query": q["query"], "database": q["db"]}, {})
        failed[-1]["data"]["success"] = False
        report = collect.collect(self.cfg(), run, qs, "synthetic", use_sf=False, events=failed)
        feeds = report["run_ledger"]["feeds"]
        self.assertEqual(feeds["book"]["state"], "planned")
        self.assertFalse(feeds["book"]["attempted"])
        self.assertEqual(feeds["contracts"]["state"], "failed")
        self.assertTrue(feeds["contracts"]["attempted"])
        good = fx.start_complete("good", fx.DAY1 + "T02:00:00Z", "query_kusto",
                                 {"query": q["query"], "database": q["db"]}, {"columns": [], "rows": []})
        report = collect.collect(self.cfg(), run, qs, "synthetic", use_sf=False, events=good)
        self.assertEqual(report["run_ledger"]["feeds"]["contracts"]["state"], "collected")
        self.assertFalse(report["run_ledger"]["feeds"]["contracts"]["failed"])
        self.assertEqual(ledger.load(run["run_id"])["run_id"], "synthetic")
        self.assertEqual(set(feeds), {f["id"] for f in registry.feeds()})
        self.assertEqual(feeds["seller.contacts"]["state"], "skipped")
        self.assertFalse(feeds["seller.contacts"]["planned"])
        dated = ledger.measurements(run["run_id"], [{"feed": "contracts", "as_of": "2026-10-24"}])
        self.assertEqual(dated["feeds"]["contracts"]["as_of"], "2026-10-24")
        self.assertEqual(ledger.load(run["run_id"])["feeds"]["contracts"]["last_good"], "2026-10-24")

    def test_packed_opportunities_and_unclassified_portfolio_rows(self):
        self.assertFalse(quality.row_issues(registry.get("q10"), [{"integration": None}]))
        self.assertTrue(quality.row_issues(registry.get("q21"), [{"rows": [{"owner_id": None}]}]))
        self.assertTrue(quality.row_issues(registry.get("q21"), [{"rows": [
            {"owner_id": "1", "sf_id": "a", "owner_type": "org"},
            {"owner_id": "1", "sf_id": "b", "owner_type": "org"}]}]))
        self.assertFalse(quality.row_issues(registry.get("q21"), [{"rows": [
            {"owner_id": "1", "sf_id": "a", "owner_type": "org", "stamp": "eu"},
            {"owner_id": "1", "sf_id": "b", "owner_type": "org", "stamp": "au"}]}]))

    def test_bad_critical_rows_block_build_and_digest_send(self):
        fx.write_day1(self.home)
        m, st = model.build(self.cfg(), fx.DAY1)
        m["sources"][0]["state"] = "failed"
        body, meta = digest.build_digest(m, self.cfg(), st, today=fx.DAY1)
        self.assertFalse(digest.needs_send(meta))
        self.assertIn("SEND BLOCKED", body["message"]["body"]["content"])
        with self.assertRaises(ValueError):
            digest.mark_sent(meta, "synthetic", force=True)
        with patch("pulse.quality.evaluate_pulse", return_value={"blocked": True, "issues": [
                {"source": "book", "message": "Null identity key", "critical": True}]}):
            with self.assertRaises(quality.QualityError):
                model.build(self.cfg(), fx.DAY1)

    def test_optional_warning_does_not_block_send(self):
        fx.write_day1(self.home)
        m, _ = model.build(self.cfg(), fx.DAY1)
        m["quality"] = {"blocked": False, "issues": [{"source": "q20", "message": "Missing row key", "critical": False}]}
        body, meta = digest.build_digest(m, self.cfg(), today=fx.DAY1)
        self.assertTrue(digest.needs_send(meta))
        self.assertIn("Non-critical source warnings", body["message"]["body"]["content"])

    def test_same_day_copilot_quality_failure_blocks_pulse_without_reading_live_home(self):
        cfg = self.cfg()
        cfg["copilot_home"] = os.path.join(self.home, "synthetic-copilot")
        atomic_write_json(os.path.join(cfg["copilot_home"], "data", "quality.json"), {
            "date": fx.DAY1, "issues": [{"source": "q07", "message": "Missing current-run result", "critical": True}]})
        fx.write_day1(self.home)
        with self.assertRaisesRegex(quality.QualityError, "q07"):
            model.build(cfg, fx.DAY1)
        self.assertTrue(quality.evaluate_pulse(cfg, "2035-01-01")["blocked"])
        atomic_write_json(os.path.join(cfg["copilot_home"], "data", "quality.json"), {
            "date": fx.DAY1, "issues": [], "blocked": False})
        self.assertFalse(quality.evaluate_pulse(cfg, fx.DAY1)["blocked"])
