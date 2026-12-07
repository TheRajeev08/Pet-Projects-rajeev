import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { accountEvidence, evidenceRows, renderBrief, meetingPrepHtml } from "../account-brief.mjs";
import { resolveRegistry, sourceStatuses, freshness, badge, registryView, ROUTE_SOURCES } from "../source-status.mjs";
import { hashFor, parseHash } from "../model.mjs";
import { createWorkspaceHome, workspaceModel, workspaceCopilotModel } from "./workspace-fixture.mjs";
import { startCanvasServer, createRefreshCoordinator, pulsePaths } from "../server.mjs";

const registry = resolveRegistry(JSON.parse(fs.readFileSync(new URL("../sources.json", import.meta.url), "utf8")));

test("UI feed declarations resolve to the versioned registry", () => {
    const ids = new Set(registry.feeds.map(f => f.id));
    for (const feed of Object.values(ROUTE_SOURCES).flat()) assert.ok(ids.has(feed), feed);
    for (const feed of registry.feeds) assert.ok(feed.sla_days >= 0 && feed.collection_sla_days >= 0);
});

test("freshness ages retained measurements independently and names mixed evidence", () => {
    const contract = registry.feeds.find(f => f.id === "q07");
    const stale = freshness(contract, { state: "ok", as_of: "2030-01-01", collected_at: "2030-01-20" }, "2030-01-20");
    assert.equal(stale.state, "stale");
    assert.equal(stale.last_good, "2030-01-01");
    const failed = freshness(contract, { state: "failed", as_of: "2030-01-19" }, "2030-01-20");
    assert.equal(failed.state, "failed");
    const html = badge([stale, { ...failed, id: "q06" }], ["q07", "q06"]);
    assert.match(html, /mixed dates/);
    assert.match(html, /Last good 2030-01-01/);
    assert.match(html, /stale, failed/);
});

test("regional source rows show only weekly evidence, with partial tenant coverage", () => {
    const pulse = { accounts: [{ id: "a", name: "Synthetic" }] };
    const points = [{ week: "2030-01-05", tenant: "regional", aiu: 12.5 }];
    const copilot = { accounts: [{ id: "a", aiu: [20], proxima_weekly: points, proxima_weekly_warning: "Tenant withheld" }],
        latest_quality: { date: "2030-01-06", issues: [{ source: "q23", state: "partial", message: "Tenant withheld" }] } };
    assert.deepEqual(evidenceRows(pulse, copilot, "q23", "a").rows[0].value,
        { proxima_weekly: points, proxima_weekly_warning: "Tenant withheld" });
    assert.equal(sourceStatuses(pulse, copilot, registry, [], "2030-01-06").find(s => s.id === "q23").state, "partial");
});

test("verified nonregional accounts are not licensing coverage gaps", () => {
    const account = (id, state) => ({ id, seller: { feeds: { proxima_licensing: { state, collected_at: "2030-01-06" } } } });
    const pulse = { accounts: [account("regional", "ok"), account("other", "not_applicable")] };
    const status = id => sourceStatuses(pulse, null, registry, [], "2030-01-06", id).find(s => s.id === "seller.proxima_licensing");
    assert.equal(status("other").state, "not_applicable");
    const book = status(null);
    assert.deepEqual([book.state, book.reporting, book.total], ["ok", 1, 1]);
});

test("unrelated skipped runs do not hide the latest planned attempt; all runs remain inspectable", () => {
    const runs = [
        { run_id: "attempt", date: "2030-01-01", started_at: "2030-01-01", feeds: { q07: { state: "failed", planned: true, attempted: true } } },
        { run_id: "other", date: "2030-01-02", started_at: "2030-01-02", feeds: { q07: { state: "skipped", planned: false } } },
        { run_id: "attempt", date: "2030-01-01", started_at: "2030-01-01", feeds: { q07: { state: "collected", planned: true } } },
    ];
    const statuses = sourceStatuses(null, null, registry, runs, "2030-01-02");
    const entry = statuses.find(s => s.id === "q07");
    assert.equal(entry.execution.state, "failed");
    assert.equal(entry.history.length, 2);
    assert.equal(entry.state, "failed");
    assert.match(registryView({ registry, source_status: statuses }, { filters: { feed: "q07" } }), /Per-run history \(2\)/);
});

test("the canvas source registry remains available without the surrounding repository", async t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "pulse-bundle-"));
    const home = path.join(root, "home"), bundle = path.join(root, "canvas");
    createWorkspaceHome(home);
    fs.cpSync(new URL("../", import.meta.url), bundle, { recursive: true,
        filter: file => !String(file).includes(`${path.sep}tests`) });
    const standalone = await import(pathToFileURL(path.join(bundle, "server.mjs")));
    const paths = standalone.pulsePaths(home);
    const server = await standalone.startCanvasServer({ paths, refresh: standalone.createRefreshCoordinator({
        modelPath: paths.model, launch: async () => { throw new Error("Synthetic test prohibits refresh"); } }) });
    t.after(async () => { await server.close(); fs.rmSync(root, { recursive: true, force: true }); });
    const response = await (await fetch(server.url + "api/model")).json();
    assert.equal(response.model.registry.schema_version, 1);
    assert.ok(response.model.registry.feeds.some(f => f.id === "q07"));
});

test("seller brief retains exact account fields and only uniquely attributed enterprise records", () => {
    const pulse = workspaceModel(), copilot = workspaceCopilotModel(pulse), id = pulse.accounts[0].id;
    pulse.accounts[0].extra_field = "<synthetic evidence>";
    copilot.enterprises.push({ slug: "ambiguous", match: { confidence: "ambiguous", candidates: [{ id }, { id: "other" }] } });
    const payload = accountEvidence(pulse, copilot, id);
    assert.equal(payload.account, pulse.accounts[0]);
    assert.equal(payload.copilot, copilot.accounts[0]);
    assert.ok(payload.enterprises.every(e => e.slug !== "ambiguous"));
    const html = renderBrief(payload);
    for (const label of ["Account at a glance", "What changed", "Commercial", "Products", "Signals &amp; risks timeline", "People &amp; activity", "Whitespace", "Data coverage"]) assert.ok(html.includes(label), label);
    assert.ok(html.includes("&lt;synthetic evidence&gt;"));
    assert.ok(html.includes("Coding agent opportunities"));
    assert.match(html, /Unavailable/);
    assert.match(meetingPrepHtml(payload), /brief-print.css/);
    assert.equal(accountEvidence(pulse, copilot, "unknown"), null);
});

test("source drill-downs honor chart date, product, account and contributing metric filters", () => {
    const pulse = workspaceModel(), copilot = workspaceCopilotModel(pulse);
    const id = pulse.accounts[1].id;
    const rows = evidenceRows(pulse, copilot, "q07", id, { date: copilot.asof["07"] }).rows;
    assert.equal(rows.length, 1);
    assert.equal(rows[0].value.aiu, copilot.accounts[1].aiu[0]);
    const renewals = evidenceRows(pulse, copilot, "attributes", null, { field: "renewing_90" }).rows;
    assert.ok(renewals.length > 0);
    assert.ok(renewals.every(r => r.value.renewing_in_days >= 0 && r.value.renewing_in_days <= 90));
    const invoices = pulse.accounts[0].seller.feeds.invoices.records;
    const stamp = invoices[0].date;
    const selected = evidenceRows(pulse, copilot, "seller.invoices", pulse.accounts[0].id, { date: stamp, product: "actions" });
    assert.ok(selected.rows.every(r => r.value.records.every(record => record.date === stamp && /actions/i.test(record.product))));
    const field = evidenceRows(pulse, copilot, "attributes", null, { field: "arr" });
    assert.ok(field.rows.every(r => r.value.arr != null));
});

test("shareable filter routes reject unknown state and preserve supported embedded/source filters", () => {
    const filters = { "signal.priority": "Notify", "seller.coverageState": "stale", "desk.q": "Synthetic", feed: "q07", date: "2030-01-01", injected: "ignored" };
    const route = parseHash(hashFor({ view: "data", filters }));
    assert.equal(route.filters["desk.q"], "Synthetic");
    assert.equal(route.filters.date, "2030-01-01");
    assert.equal(route.filters.injected, undefined);
});

test("read-only evidence endpoints use explicitly pinned synthetic models", async t => {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), "pulse-evidence-"));
    createWorkspaceHome(home);
    const paths = pulsePaths(home);
    const server = await startCanvasServer({ paths, refresh: createRefreshCoordinator({ modelPath: paths.model,
        launch: async () => { throw new Error("Synthetic test prohibits live refresh"); } }) });
    t.after(async () => { await server.close(); fs.rmSync(home, { recursive: true, force: true }); });
    const brief = await (await fetch(server.url + "api/account-brief?account=synthetic-0")).json();
    assert.equal(brief.account.id, "synthetic-0");
    assert.ok(brief.statuses.length > 50);
    const evidence = await (await fetch(server.url + "api/evidence?feed=attributes&account=synthetic-0&field=arr")).json();
    assert.equal(evidence.rows.length, 1);
    assert.equal(evidence.rows[0].value.arr, brief.account.arr);
    assert.equal((await fetch(server.url + "api/evidence?feed=undeclared")).status, 404);
    assert.equal((await fetch(server.url + "api/account-brief?account=unknown")).status, 404);
    assert.match(await (await fetch(server.url + "meeting-prep?account=synthetic-0")).text(), /one-page|meeting-prep|meeting prep/);
    fs.mkdirSync(path.join(home, "synthetic-copilot", "data"));
    fs.writeFileSync(path.join(home, "synthetic-copilot", "data", "quality.json"), JSON.stringify({
        date: brief.date, issues: [{ source: "q07", critical: true, message: "Synthetic rejected new collection" }] }));
    const refreshed = await (await fetch(server.url + "api/model")).json();
    assert.equal(refreshed.model.source_status.find(s => s.id === "q07").state, "failed");
    const embedded = await (await fetch(server.url + "copilot/api/model")).json();
    assert.equal(embedded.model.source_status.find(s => s.id === "q07").state, "failed");
});
