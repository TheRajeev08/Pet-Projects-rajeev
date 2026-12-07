import { seriesChange } from "./model.mjs";
import { invoiceProduct } from "./seller-data.mjs";
import { escape as esc, badge, recordTree, sourceHref, sourceStatuses } from "./source-status.mjs";

const known = v => typeof v === "number" && Number.isFinite(v);
const text = v => v == null || v === "" ? "Unavailable" : String(v);
const number = v => known(v) ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : "Unavailable";
const money = v => known(v) ? `$${number(v)}` : "Unavailable";
const choose = (...values) => values.find(v => v !== null && v !== undefined);
const list = (account, key) => account.seller?.feeds?.[key]?.records || [];
const state = (account, key) => account.seller?.feeds?.[key]?.state || "missing";
const accountUrl = id => `#/account360/summary/account/${encodeURIComponent(id)}`;
const opportunityRows = model => {
    const value = model?.cca_opportunities || {};
    return Array.isArray(value) ? value : Object.values(value).flatMap(rows => Array.isArray(rows) ? rows : []);
};

export function accountEvidence(pulse, copilot, id) {
    const account = pulse.accounts.find(a => a.id === id);
    if (!account) return null;
    const other = copilot?.accounts?.find(a => a.id === id) || null;
    const enterprises = (copilot?.enterprises || []).filter(e => ["confirmed", "single"].includes(e.match?.confidence)
        && e.match?.candidates?.length === 1 && e.match.candidates[0].id === id);
    return { account, copilot: other, enterprises, date: pulse.date, generated_at: pulse.generated_at,
        copilot_date: copilot?.data_date || null, definitions: copilot?.definitions || {},
        copilot_sources: copilot?.sources || {}, copilot_asof: copilot?.asof || {},
        actions: (pulse.actions || []).filter(a => a.account_id === id),
        events: (pulse.events || []).filter(e => e.account_id === id),
        signals: (pulse.signals || []).filter(s => s.account_id === id),
        recommendations: (copilot?.recommendations?.items || []).filter(r => (r.account_id || r.salesforce_account_id) === id),
        opportunities: opportunityRows(copilot).filter(r => (r.sf_id || r.account_id) === id),
        statuses: pulse.registry ? sourceStatuses(pulse, copilot, pulse.registry, pulse.run_ledgers || [], undefined, id) : [] };
}

const fieldGroups = {
    book: ["id", "name", "in_book", "parent", "industry", "country", "type", "sfdc_url"],
    attributes: ["id", "name", "as_of", "arr", "renewal", "renewing_in_days", "open_pipeline_net_arr", "open_renewal_arr", "billing_ltm", "billing_lcm", "support", "flags"],
    q01: ["id", "name", "type", "industry", "country", "parent"],
    q02: ["id", "name", "segment", "region", "territory", "csm", "csa", "renewal", "deployment", "emu", "total_arr", "ghe_seats", "ghe_meu", "c360_assigned", "installed_1d28", "engaged_1d28", "c360_active_1d28"],
    q03: ["a7", "a28", "active_7d", "active_28d"], q04: ["accepted", "shown", "editors"], q05: ["engagement", "phase", "retention"],
    q06: ["h_assigned", "h_at_risk", "h_health", "h_health_cat", "h_grr_30d", "assigned", "at_risk", "health", "health_cat", "risk", "product_health", "commercial_health"],
    q07: ["gross", "billable", "aiu", "ubb_users", "mtd_gross", "mtd_billable", "projected_month_spend", "promo_util", "standard_util", "promo_pool"],
    q08: ["integrations"], q09: ["arr", "contracted_seats", "arr_series", "seats_series"], q11: ["models"], q12: ["linked_usage"],
    q16: ["forecast_bill", "forecast_bill_low", "forecast_bill_high", "forecast_above_pool", "entitlement_status", "ubb_insight"],
    q17: ["ghe_potential_seats", "ghe_som_annual", "ghas_potential_seats", "ghas_som_annual", "copilot_potential_seats", "copilot_som_annual"],
    q19: ["ccr"], q20: ["cca"], q22: ["feature_weekly"], q23: ["proxima_weekly", "proxima_weekly_warning"],
};

/** Source explorer shows normalized stored records, not invented raw-query output. */
export function evidenceRows(pulse, copilot, feed, account = null, filters = {}) {
    const accounts = pulse.accounts.filter(a => a.in_book !== false && (!account || a.id === account));
    const others = new Map((copilot?.accounts || []).map(a => [a.id, a]));
    const pick = (a, keys) => Object.fromEntries(keys.map(k => [k, a?.[k] ?? null]));
    let rows = accounts.map(a => {
        let value;
        if (feed.startsWith("seller.")) {
            const info = a.seller?.feeds?.[feed.slice(7)] || { state: "missing", records: [] };
            value = { ...info, records: (info.records || []).filter(r => (!filters.date || String(r.date).slice(0, 10) === filters.date)
                && (!filters.product || invoiceProduct(r.product) === filters.product)) };
        }
        else if (feed.startsWith("signals_")) value = (pulse.signals || []).filter(s => s.account_id === a.id && `signals_${s.source}` === feed);
        else if (feed === "contracts") value = { ghe: a.products?.ghe?.by_type, security: a.products?.ghas?.by_type, as_of: a.products?.ghe?.as_of };
        else if (["metered", "volume"].includes(feed)) value = a.products?.ghe;
        else if (["copilot", "copilot_seats"].includes(feed)) value = a.products?.ghcp;
        else if (feed === "ghas") value = a.products?.ghas;
        else if (fieldGroups[feed]) value = pick(feed.startsWith("q") ? others.get(a.id) : a, fieldGroups[feed]);
        else if (feed === "recommendations") value = accountEvidence(pulse, copilot, a.id).recommendations;
        else if (feed === "q21") {
            value = opportunityRows(copilot)
                .filter(r => r.sf_id === a.id || r.account_id === a.id);
        }
        else value = accountEvidence(pulse, copilot, a.id).enterprises;
        if (feed === "q07" && filters.date) {
            const week = (Date.parse(copilot?.asof?.["07"]) - Date.parse(filters.date)) / (7 * 86400000);
            value = { date: filters.date, ...Object.fromEntries(["aiu", "gross", "billable", "ubb_users"].map(k =>
                [k, Number.isInteger(week) && week >= 0 ? others.get(a.id)?.[k]?.[week] ?? null : null])) };
        }
        if (filters.field && fieldGroups[feed]?.includes(filters.field)) value = { [filters.field]: value?.[filters.field] ?? null, as_of: a.as_of };
        return { account_id: a.id, account_name: a.name, value: value ?? null };
    });
    if (filters.field === "renewing_90") rows = rows.filter(r => {
        const a = accounts.find(a => a.id === r.account_id);
        return a.renewing_in_days != null && a.renewing_in_days >= 0 && a.renewing_in_days <= 90;
    });
    else if (filters.field && fieldGroups[feed]?.includes(filters.field)) rows = rows.filter(r => r.value?.[filters.field] != null);
    if (filters.date && feed.startsWith("seller.")) rows = rows.filter(r => r.value.records.length);
    if (feed === "q10") rows = [{ account_id: null, account_name: "Portfolio observations (not account-additive)", value: copilot?.portfolio || null }];
    return { feed, rows, note: "Normalized stored model evidence. Unknown fields remain unavailable; historical and retained readings keep their source dates. No live query is run." };
}

function facts(values, feed, id, compact = false) {
    const display = value => compact && text(value).length > 120 ? text(value).slice(0, 117) + "..." : text(value);
    return `<dl class="brief-facts">${values.map(([label, value]) => `<div><dt>${esc(label)}</dt><dd><a href="${esc(sourceHref(feed, id))}">${esc(display(value))}</a></dd></div>`).join("")}</dl>`;
}
function details(label, value) {
    return `<details class="brief-details"><summary>${esc(label)}</summary>${recordTree(value, label)}</details>`;
}
function change(series, span) {
    const c = seriesChange(series, span);
    if (!c) return "Unavailable - no comparable dated observations";
    return `${c.delta >= 0 ? "+" : ""}${number(c.delta)} since ${c.since}, through ${c.as_of}`;
}
function read(a, key) {
    const rows = list(a, key);
    return `${rows.length ? `${rows.length} recorded` : "Unavailable / no recorded rows"}; ${state(a, key)}`;
}

export function renderBrief(payload, { compact = false } = {}) {
    if (!payload) return '<p class="empty">Account brief unavailable.</p>';
    const a = payload.account, c = payload.copilot || {}, p = a.products || {}, ready = a.seller?.ready || {};
    const open = payload.actions.filter(r => !["done", "dismissed"].includes(r.state)).sort((a, b) => (a.priority === "High" ? -1 : 1) - (b.priority === "High" ? -1 : 1));
    const risk = open.find(r => r.kind === "risk") || list(a, "risks").find(r => !String(r.status || "").toLowerCase().startsWith("closed"));
    const next = open[0];
    const heading = (title, feeds, body) => `<section class="panel brief-section" data-source="${esc(feeds.join(" "))}"><h2>${esc(title)}</h2>`
        + badge(payload.statuses || [], feeds, a.id) + body + "</section>";
    const feedDetails = keys => keys.map(key => `<h3>${esc(key.replaceAll("_", " "))}</h3><p>${esc(read(a, key))}</p>`
        + (compact ? "" : details(`All ${key.replaceAll("_", " ")} records`, a.seller?.feeds?.[key] ?? null))).join("");
    const identity = facts([["ARR [annual recurring]", money(a.arr)], ["Renewal", a.renewal], ["Runway", a.renewing_in_days == null ? null : `${a.renewing_in_days} days`],
        ["Account team", [c.csm && `CSM: ${c.csm}`, c.csa && `CSA: ${c.csa}`, c.account_team].filter(Boolean).join(" / ") || null],
        ["Health", choose(p.ghcp?.health?.category, c.health_cat)], ["Top risk", risk?.title], ["Next best action", next?.title]], "attributes", a.id, compact);
    const changes = facts([["GHE metered users · 7 days", change(p.ghe?.series?.metered, 7)], ["GHE metered users · 30 days", change(p.ghe?.series?.metered, 30)],
        ["Copilot assigned · 7 days", change(p.ghcp?.series?.assigned, 7)], ["Copilot assigned · 30 days", change(p.ghcp?.series?.assigned, 30)]], "metered", a.id, compact);
    const changesList = payload.events.filter(e => (Date.parse(payload.date) - Date.parse(e.date)) / 86400000 <= 30).slice(0, compact ? 2 : Infinity)
        .map(e => `<li>${esc(e.date)} · ${esc(text(e.text || e.kind).slice(0, compact ? 120 : Infinity))}${e.reverted ? " (reverted)" : ""}</li>`).join("");
    const products = [
        ["GHE", p.ghe?.contracted, choose(p.ghe?.metered, p.ghe?.ubu), p.ghe?.billing, p.ghe?.series?.metered, "metered"],
        ["Code Security", p.ghas?.by_type?.GHCS?.seats, p.ghas?.code_scanning, p.ghas?.licensing_model, null, "ghas"],
        ["Secret Protection", p.ghas?.by_type?.GHSP?.seats, p.ghas?.secret_scanning, p.ghas?.licensing_model, null, "ghas"],
        ["Code Quality", null, p.ghas?.code_quality?.committers, null, null, "ghas"],
        ["Copilot", p.ghcp?.contracted, p.ghcp?.assigned, null, p.ghcp?.series?.assigned, "copilot"],
    ];
    const productTable = `<div class="table-wrap"><table class="brief-products"><thead><tr><th>Product</th><th>Purchased seats</th><th>Consumed / assigned</th><th>Billing</th><th>Plain-English read</th></tr></thead><tbody>`
        + products.map(([name, bought, used, billing, series, feed]) => `<tr><th><a href="${esc(sourceHref(feed, a.id))}">${esc(name)}</a></th><td data-label="Purchased">${number(bought)}</td>`
            + `<td data-label="Consumed / assigned">${number(used)}</td><td data-label="Billing">${esc(text(billing))}</td><td data-label="Read">${known(bought) && known(used)
                ? used > bought ? "Usage exceeds recorded seats; confirm billing scope." : used < bought ? "Recorded usage is below purchased seats." : "Usage matches the recorded seats."
                : "Coverage is incomplete; do not infer zero adoption."}${series ? `<br>7d: ${esc(change(series, 7))}<br>30d: ${esc(change(series, 30))}` : " Trend unavailable."}</td></tr>`).join("")
        + "</tbody></table></div>";
    const copilotFacts = facts([["Active users · 28d", number(choose(p.ghcp?.funnel?.active_1d28, c.active_28d))],
        ["AI units · latest week", number(c.aiu?.[0])], ["Models observed", c.models?.length ? c.models.map(m => m.model).join(", ") : null],
        ["Code review", c.ccr?.status], ["Coding agent", c.cca?.status], ["Actions", read(a, "actions")]], "q07", a.id, compact);
    const signals = [...payload.signals, ...list(a, "risks")].sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));
    const timeline = signals.length ? `<ol class="brief-timeline">${signals.slice(0, compact ? 2 : Infinity).map(r => `<li>${esc(text(r.date))} · ${esc(text(r.title).slice(0, compact ? 180 : Infinity))}`
        + (compact ? "" : details("Evidence, risk and provenance", r)) + "</li>").join("")}</ol>` : "<p>Unavailable: no recorded risk or signal timeline.</p>";
    const contacts = list(a, "contacts");
    const people = `<p>Contacts: ${esc(read(a, "contacts"))}. Gong: ${esc(read(a, "gong"))}. Mail: ${esc(read(a, "emails"))}. SE issues: ${esc(read(a, "issues"))}.</p>`
        + `<ul>${(compact ? contacts.slice(0, 3) : contacts).map(r => `<li>${esc(text(r.name).slice(0, compact ? 60 : Infinity))} · ${esc(text(r.role || r.title).slice(0, compact ? 60 : Infinity))}${compact ? "" : ` · ${esc(text(r.email))}`}</li>`).join("")}</ul>`
        + (compact ? "" : feedDetails(["contacts", "gong", "emails", "issues", "notes", "partners", "timeline", "tech_stack"]));
    const coverage = payload.statuses || [];
    const footer = `<p>Present: ${coverage.filter(s => ["ok", "no_rows"].includes(s.state)).length}. Missing, stale or incomplete: ${coverage.filter(s => !["ok", "no_rows"].includes(s.state)).length}. Snapshot ${esc(payload.date)}.</p>`
        + (compact ? `<p>${esc(coverage.filter(s => !["ok", "no_rows"].includes(s.state)).slice(0, 5).map(s => `${s.label}: ${s.state}`).join("; "))}. Full source coverage and all records in Account 360.</p>`
            : `<ul>${(payload.statuses || []).map(s => `<li><a href="${esc(sourceHref(s.id, a.id))}">${esc(s.label)}</a>: ${esc(s.state)} · as of ${esc(s.as_of || "Unavailable")} · last good ${esc(s.last_good || "Unavailable")} · SLA ${s.sla_days}d</li>`).join("")}</ul>`);
    return `<article class="seller-brief${compact ? " meeting-prep" : ""}"><header><h1>${esc(text(a.name || a.id).slice(0, compact ? 120 : Infinity))}</h1><p>Seller brief · ${esc(payload.date)} · <a href="${esc(accountUrl(a.id))}">Account 360</a></p>`
        + (!compact ? `<a class="button" href="/meeting-prep?account=${encodeURIComponent(a.id)}" target="_blank" rel="noopener noreferrer">Printable one-page meeting prep</a>` : "") + "</header>"
        + (payload.copilotError ? `<p role="alert">Copilot snapshot unavailable: ${esc(payload.copilotError)}</p>` : "")
        + heading("Account at a glance", ["attributes", "q02", "copilot", "seller.risks"], identity)
        + heading("What changed · 7 / 30 days", ["metered", "copilot"], changes + (changesList ? `<ul>${changesList}</ul>` : "<p>No recorded seat-change events in the last 30 days.</p>"))
        + heading("Commercial", ["contracts", "seller.opportunities", "seller.budgets"], facts([["Pipeline net ARR", money(a.open_pipeline_net_arr)],
            ["Expected renewal ARR", money(a.open_renewal_arr)], ["Opportunities", read(a, "opportunities")], ["Budgets", read(a, "budgets")],
            ["Proofs of concept (retained)", read(a, "pocs")]], "seller.opportunities", a.id, compact)
            + (compact ? "" : feedDetails(["opportunities", "budgets", "pocs", "mrr", "selfserve", "hierarchy"])
                + details("All contracts and SKUs", p) + details("Collected commercial fields", ready)))
        + heading("Products", ["contracts", "ghas", "copilot", "q07", "q19", "q20", "seller.actions"], productTable + copilotFacts
            + (compact ? "" : feedDetails(["actions", "protection", "invoices", "model_cost"]) + details("Code Quality", p.ghas?.code_quality)
                + details("All Copilot metrics, models, surfaces and outcomes", c) + details("Confirmed enterprise impact and policies", payload.enterprises)))
        + heading("Signals & risks timeline", ["signals_gong", "signals_web", "seller.risks", "seller.support"], timeline
            + (compact ? "" : feedDetails(["risks", "sentiment", "success", "support", "services", "retention"]) + details("Recommendations", payload.recommendations)))
        + heading("People & activity", ["seller.contacts", "seller.gong", "seller.emails", "seller.issues"], people)
        + heading("Whitespace", ["q17"], facts([["GHE potential seats", number(ready.ghe_potential_seats ?? c.ghe_potential_seats)],
            ["Security potential seats", number(ready.ghas_potential_seats ?? c.ghas_potential_seats)],
            ["GHE SOM [model estimate]", money(ready.ghe_som_annual ?? c.ghe_som_annual)],
            ["Security SOM [model estimate]", money(ready.ghas_som_annual ?? c.ghas_som_annual)]], "q17", a.id, compact)
            + "<p>Parent estimates may repeat across children. Do not sum them or treat missing data as whitespace.</p>")
        + heading("Data coverage", ["book"], footer)
        + (compact ? "" : `<section class="panel" data-source="attributes"><h2>Complete stored account evidence</h2><p>Every available model field is retained here, including fields not promoted into the brief. Source records may be historical, stale or unavailable.</p>`
            + details("Pulse account - all fields", a) + details("Copilot account - all fields", payload.copilot) + details("All seat-change events", payload.events)
            + details("All actions", payload.actions) + details("All signals", payload.signals) + details("Coding agent opportunities", payload.opportunities)
            + details("Metric definitions", payload.definitions) + "</section>") + "</article>";
}

export function meetingPrepHtml(payload) {
    return `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${esc(payload.account.name)} - meeting prep</title>`
        + `<link rel="stylesheet" href="/brief-print.css"><body><p class="print-help">Use your browser's Print command. This is a local, read-only export; no email is sent. Full source detail stays in Account 360.</p>`
        + renderBrief(payload, { compact: true }) + "</body></html>";
}
