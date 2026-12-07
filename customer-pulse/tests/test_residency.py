"""Synthetic seller-plan -> session result -> private history -> Pulse model/digest."""
import datetime as dt
import json
import os
from unittest.mock import patch

import fixtures as fx
from pulse import collect, digest, ledger, model, paths, residency, seller
from pulse.util import atomic_write_json, read_json

A, B = "001XXXXXXXXXXXXAAA", "001XXXXXXXXXXXXBBB"
LINK = {"slug": "tenant.ghe.com", "namespace": "proxima"}


def summary(seats=2):
    return {"slug": "tenant", "stamp": "region-a", "maximum_committers": 9,
            "products": [{"name": "GitHub Enterprise", "licenses": {"purchased": seats, "consumed": 1}},
                         {"name": "Advanced Security Code Security", "licenses": {"metered_consumed": seats}},
                         {"name": "Advanced Security Secret Protection", "licenses": {"metered_consumed": 0}},
                         {"name": "Code Quality", "licenses": {"metered_consumed": 0}}],
            "product_features": [{"name": "Copilot Business", "seats": 3}, {"name": "Copilot Enterprise", "seats": 0}]}


class ResidencyTests(fx.HomeCase):
    def setUp(self):
        super().setUp()
        self.day = dt.date.today().isoformat()
        self.prior = (dt.date.today() - dt.timedelta(days=2)).isoformat()
        fx.write_raw(self.home, self.day, "p01", fx.universe([fx.sf_account(A, "Synthetic One"), fx.sf_account(B, "Synthetic Two")]))
        self.inventory([LINK], [{"namespace": "enterprise", "slug": "tenant"}])

    def inventory(self, a, b):
        atomic_write_json(seller.store_path(), {"schema": 1, "accounts": {aid: {"github_accounts": {
            "state": "ok", "collected_at": self.day + "T00:00:00Z", "rows": rows}} for aid, rows in ((A, a), (B, b))}})

    def plan(self, **kw):
        m, _ = model.build(self.cfg(), self.day)
        return seller.plan(m, self.cfg(), self.day, "licensing", session="test", **kw)

    def collect(self, plan, payload):
        t, = plan["tasks"]
        return seller.collect_plan(self.cfg(), "licensing", "test", results=[
            (plan["started_at"], "revenue-mcp-server-get_licensing_summary", t["args"], payload)], use_sf=False)

    def test_scoped_plan_collection_baseline_and_digest_replay(self):
        plan = self.plan()
        t, = plan["tasks"]
        self.assertEqual((t["account_ids"], t["tool"], t["args"]), ([A], "get_licensing_summary", LINK))
        self.assertEqual(plan["skipped"][0]["state"], "not_applicable")
        self.assertEqual(ledger.load(plan["run_id"])["feeds"]["seller.proxima_licensing"]["state"], "planned")
        self.assertEqual(self.plan(resume=True), plan)
        log = os.path.join(self.home, "events.jsonl")
        with open(log, "w") as f:
            for name, args, value in (("get_licensing_summary", LINK, 2), ("unrelated-get_licensing_summary", LINK, 80),
                                      ("get_licensing_summary", {**LINK, "namespace": "enterprise"}, 90)):
                print(json.dumps({"type": "hook.start", "timestamp": plan["started_at"], "data": {"hookType": "postToolUse",
                    "input": {"toolName": name, "toolArgs": args,
                              "toolResult": {"resultType": "success", "structuredContent": summary(value)}}}}), file=f)
        with patch.object(collect, "events_path", return_value=log):
            self.assertEqual(seller.collect_plan(self.cfg(), "licensing", "test")["collected"], 1)
        m, st = model.build(self.cfg(), self.day)
        events = m["events"]
        self.assertEqual({e["measure"] for e in events}, {"ghe_purchased", "ghe_consumed", "code_security", "copilot_business", "maximum_committers"})
        self.assertTrue(all(e["kind"] == "first_observed" and e["from"] is None and e["delta"] is None for e in events))
        body, meta = digest.build_digest(m, self.cfg(), st)
        self.assertIn("previous count unknown", body["message"]["body"]["content"])
        self.assertEqual(next(e["to"] for e in events if e["measure"] == "code_security"), 2)
        self.assertIn("proxima:region-a:tenant", body["message"]["body"]["content"])
        self.assertEqual(seller.load()["accounts"][B]["proxima_licensing"]["state"], "not_applicable")
        atomic_write_json(model.notified_path(), {"items": {i: {"first": self.day} for i in meta["ids"]}})
        self.collect(plan, summary())
        again, _ = model.build(self.cfg(), self.day)
        self.assertEqual([e["id"] for e in events], [e["id"] for e in again["events"]])
        self.assertFalse(any(e["new"] for e in again["events"]))

    def test_all_measures_diff_per_stamp_not_from_missing_or_failed_reads(self):
        plan = self.plan()
        t, = plan["tasks"]
        before = residency.decode(t, summary())
        before.update(dict.fromkeys(residency.MEASURES, 0))
        residency.save_day(self.cfg(), self.prior, [before])
        current = summary()
        current["products"][2]["licenses"]["metered_consumed"] = 1
        current["products"][3]["licenses"]["metered_consumed"] = 1
        current["product_features"][1]["seats"] = 1
        self.collect(plan, current)
        m, st = model.build(self.cfg(), self.day)
        self.assertEqual({e["measure"] for e in m["events"]}, set(residency.MEASURES))
        self.assertTrue(all(e["kind"] == "new_product" and e["since"] == self.prior for e in m["events"]))
        self.assertTrue(all(e["gap_days"] == 2 and e["from"] == 0 for e in m["events"]))
        for limit in (1, 0):
            with patch.object(digest, "MAX_ITEMS", limit):
                body, meta = digest.build_digest(m, self.cfg(), st)
                displayed = {e["id"] for e in m["events"] if digest._event_when(e)[0] in body["message"]["body"]["content"]}
                self.assertEqual(set(meta["ids"]), displayed)
                self.assertEqual(len(displayed), limit)
        # A long row can exhaust the byte budget even when the row cap has room.
        original = m["events"][0]["text"]
        m["events"][0]["text"] = original * digest.MAX_BODY_BYTES
        _, meta = digest.build_digest(m, self.cfg(), st)
        self.assertEqual(meta["ids"], [])
        plan = self.plan()
        for bad in ({"error": "failed"}, {**current, "stamp": "dotcom"}, {**current, "stamp": "region-b"},
                    {**current, "slug": "other"}, {**current, "salesforce_account_id": B}, {**current, "maximum_committers": True}):
            self.assertEqual(self.collect(plan, bad)["missing"], 1)
        self.assertEqual(seller.load()["accounts"][A]["proxima_licensing"]["state"], "failed")
        history = read_json(os.path.join(paths.history_dir(self.cfg()), "proxima", self.day + ".json"))
        self.assertEqual(list(history[A]), ["proxima:region-a:tenant"])
        del current["products"][2:]
        self.collect(plan, current)
        m, _ = model.build(self.cfg(), self.day)
        self.assertFalse({"code_quality", "secret_protection"} & {e["measure"] for e in m["events"]})

    def test_first_digest_after_a_missed_day_reports_first_observation_once(self):
        plan = self.plan()
        row = residency.decode(plan["tasks"][0], summary())
        residency.save_day(self.cfg(), self.prior, [row])
        self.collect(plan, summary())
        m, st = model.build(self.cfg(), self.day)
        self.assertTrue(all(e["date"] == self.prior and e["from"] is None for e in m["events"]))
        _, meta = digest.build_digest(m, self.cfg(), st)
        self.assertEqual(len(meta["ids"]), 5)
        atomic_write_json(model.notified_path(), {"items": {key: {"first": self.day} for key in meta["ids"]}})
        again, _ = model.build(self.cfg(), self.day)
        self.assertFalse(any(e["new"] for e in again["events"]))

    def test_ambiguous_names_never_plan_a_lookup_even_for_targeted_account(self):
        self.inventory([LINK], [{**LINK, "slug": "TENANT"}])
        plan = self.plan(account_id=A)
        self.assertEqual(plan["tasks"], [])
        self.assertIn("Ambiguous", plan["skipped"][0]["reason"])
        with self.assertRaisesRegex(ValueError, "mapping"):
            seller.decode({"feed": "github_accounts", "account_ids": [A]}, {"Id": A})
        with self.assertRaisesRegex(ValueError, "verified Salesforce"):
            seller.plan({"accounts": []}, {}, self.day, "licensing")

    def test_partial_tenant_reads_preserve_verified_sibling_and_reject_inventory_drift(self):
        self.inventory([LINK, {**LINK, "slug": "tenant-two"}], [])
        plan = self.plan(account_id=A)
        t, missing = plan["tasks"]
        seller.collect_plan(self.cfg(), "licensing", "test", results=[], use_sf=False)
        self.assertNotIn("attempted_at", seller.load()["accounts"][A]["proxima_licensing"])
        success = (plan["started_at"], t["tool"], t["args"], summary())
        seller.collect_plan(self.cfg(), "licensing", "test", results=[success], use_sf=False)
        self.assertEqual(ledger.load(plan["run_id"])["feeds"]["seller.proxima_licensing"]["state"], "attempted")
        report = seller.collect_plan(self.cfg(), "licensing", "test", {missing["id"]: "not_authorized"},
                                    [success, (plan["started_at"], missing["tool"], missing["args"],
                                               {**summary(), "slug": "tenant-two"})], use_sf=False)
        self.assertEqual((report["collected"], report["missing"]), (1, 1))
        feed = seller.load()["accounts"][A]["proxima_licensing"]
        self.assertEqual((feed["state"], [r["slug"] for r in feed["rows"]]), ("partial", ["tenant"]))
        self.assertEqual(ledger.load(plan["run_id"])["feeds"]["seller.proxima_licensing"]["state"], "failed")
        self.assertEqual(len(read_json(os.path.join(paths.history_dir(self.cfg()), "proxima", self.day + ".json"))[A]), 1)
        self.inventory([], [LINK])
        with self.assertRaisesRegex(ValueError, "inventory changed"):
            seller.collect_plan(self.cfg(), "licensing", "test", results=[], use_sf=False)

    def test_expiring_known_regional_account_outside_rotation_revalidates_mapping_only(self):
        book = [fx.sf_account(f"001{i:012d}AAA", f"Synthetic {i:02}") for i in range(12)]
        aid = book[-1]["Id"]
        fx.write_raw(self.home, self.day, "p01", fx.universe(book))
        m, _ = model.build(self.cfg(), self.day)
        old = (dt.date.today() - dt.timedelta(days=8)).isoformat() + "T00:00:00Z"
        atomic_write_json(seller.store_path(), {"schema": 1, "accounts": {aid: {
            "github_accounts": {"state": "ok", "collected_at": old, "rows": [LINK]}}}})
        self.assertFalse(self.plan()["tasks"])
        activity = seller.plan(m, self.cfg(), self.day, "activity", session="test")
        self.assertEqual(activity["mapping_only"], [aid])
        self.assertEqual(len(activity["accounts"]), 10)
        self.assertNotIn(aid, activity["accounts"])
        extra, = [t for t in activity["tasks"] if aid in t["account_ids"]]
        self.assertEqual((extra["tool"], extra["args"]), ("get_salesforce_account", {"account_id": aid}))
        for group in ("budgets", "mail"):
            self.assertNotIn(aid, seller.plan(m, self.cfg(), self.day, group)["accounts"])
        def revalidate(links):
            rows = [(activity["started_at"], t["tool"], t["args"], {"Id": t["args"]["account_id"],
                     "github_accounts": links if t == extra else []}) for t in activity["tasks"] if t["feed"] == "github_accounts"]
            seller.collect_plan(self.cfg(), "activity", "test", results=rows, use_sf=False)
        revalidate([LINK])
        self.assertEqual(ledger.load(activity["run_id"])["feeds"]["seller.github_accounts"]["rows"], 1)
        licensing = self.plan()
        self.assertEqual([(t["account_ids"], t["args"]) for t in licensing["tasks"]], [([aid], LINK)])
        self.collect(licensing, summary())
        seller.collect_plan(self.cfg(), "activity", "test", results=[], use_sf=False)
        self.assertFalse(self.plan()["tasks"], "a failed revalidation cannot reuse retained links")
        revalidate([])
        removed = self.plan(account_id=aid)
        self.assertEqual((removed["tasks"], removed["skipped"][0]["state"]), ([], "not_applicable"))
