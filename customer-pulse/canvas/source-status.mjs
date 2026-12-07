// Pure registry projection shared by the server, source explorer and individual evidence badges.
export const escape = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const date = value => typeof value === "string" && /^\d{4}-\d\d-\d\d/.test(value) ? value.slice(0, 10) : null;
const days = (a, b) => a && b ? (Date.parse(a) - Date.parse(b)) / 86400000 : null;
export const sourceHref = (feed, account = null, extra = {}) => `#/data?${new URLSearchParams({ feed, ...(account ? { aid: account } : {}), ...extra })}`;

export function resolveRegistry(document) {
    if (document.schema_version !== 1) throw new Error("Unsupported source registry");
    return { schema_version: 1, regional_identity: document.regional_identity, feeds: document.feeds.map(feed =>
        ({ ...document.defaults, ...document.groups?.[feed.group], ...feed })) };
}

export function freshness(contract, info = {}, today) {
    const asOf = date(info.as_of), collected = date(info.collected_at || info.raw_date);
    const age = days(today, contract.freshness_basis === "collection" ? collected : asOf || collected);
    const collectionAge = days(today, collected);
    let state = info.state || "missing";
    if (["ok", "collected", "available", "no_rows"].includes(state)) {
        if (age === null) state = "undated";
        else if (age > contract.sla_days || (collectionAge !== null && collectionAge > contract.collection_sla_days)) state = "stale";
        else if (state !== "no_rows") state = "ok";
    }
    return { ...info, id: contract.id, label: contract.label, state, as_of: asOf, collected_at: collected,
        last_good: date(info.last_good) || asOf || collected, sla_days: contract.sla_days,
        collection_sla_days: contract.collection_sla_days, critical: contract.critical };
}

export function sourceStatuses(pulse, copilot, registry, ledgers = [], today = new Date().toISOString().slice(0, 10), account = null) {
    return registry.feeds.map(contract => {
        let info;
        if (contract.group === "seller") {
            const key = contract.id.slice(7);
            const accounts = account ? pulse?.accounts?.filter(a => a.id === account) : pulse?.accounts;
            const rows = (accounts || []).map(a => a.seller?.feeds?.[key] || { state: "missing" });
            const dates = rows.map(r => date(r.as_of)).filter(Boolean).sort();
            const collected = rows.map(r => date(r.collected_at)).filter(Boolean).sort();
            const states = rows.map(r => freshness(contract, r, today).state).filter(s => s !== "not_applicable");
            const state = !states.length && rows.length ? "not_applicable" : new Set(states).size === 1 ? states[0] : "partial";
            info = { state, as_of: dates[0], newest_as_of: dates.at(-1),
                collected_at: collected[0], rows: rows.reduce((n, r) => n + (r.records?.length || 0), 0),
                reporting: states.filter(s => s === "ok").length, total: states.length };
        } else if (contract.group === "pulse" || contract.group === "signal") {
            info = pulse?.sources?.find(s => s.feed === contract.id);
        } else if (contract.query_id) {
            const id = contract.query_id, meta = copilot?.sources?.[id];
            info = copilot?.source_freshness?.find(s => s.feed === contract.id) || {
                state: !meta || copilot?.missing_sources?.includes(id) ? "missing" : copilot?.stale_sources?.[id] ? "stale" : "ok",
                as_of: copilot?.asof?.[id], collected_at: meta?.collected_from, rows: meta?.rows };
        } else if (contract.id === "recommendations") {
            info = { ...copilot?.recommendations, as_of: copilot?.recommendations?.collected_from };
        } else {
            const entities = (copilot?.enterprises || []).filter(e => !account || (
                ["confirmed", "single"].includes(e.match?.confidence) && e.match?.candidates?.length === 1 && e.match.candidates[0].id === account));
            const payloads = entities.map(e => contract.id === "settings" ? e.settings : e.impact).filter(Boolean);
            const stamps = entities.map(e => contract.id === "settings" ? e.settings?.collected_from : e.collected_from).filter(Boolean).sort();
            info = { state: payloads.length ? payloads.length === entities.length ? "ok" : "partial" : "missing",
                collected_at: stamps[0], rows: payloads.length };
        }
        const history = [...new Map(ledgers.filter(l => l?.feeds?.[contract.id]).reverse().map(l => [l.run_id, l])).values()]
            .sort((a, b) => String(b.started_at).localeCompare(String(a.started_at)));
        const run = history.find(l => l.feeds[contract.id].planned) || history[0];
        const execution = run?.feeds[contract.id];
        if (execution?.planned && info?.state !== "not_applicable" && ["planned", "attempted", "failed", "skipped"].includes(execution.state)
            && (!account || contract.group !== "seller") && run.date >= (date(info?.collected_at || info?.raw_date) || "")) {
            info = { ...info, state: execution.state };
        }
        const latestIssue = copilot?.latest_quality?.issues?.find(i => i.source === contract.id);
        if (latestIssue && copilot.latest_quality.date >= (date(info?.collected_at || info?.raw_date) || "")) {
            info = { ...info, state: latestIssue.state === "partial" ? "partial" : "failed", reason: latestIssue.message };
        }
        return { ...freshness(contract, info, today), execution: execution || null, run_id: run?.run_id || null,
            run_date: run?.date || null, history: history.map(l => ({ run_id: l.run_id, date: l.date, ...l.feeds[contract.id] })) };
    });
}

export function badge(statuses, feeds, account = null) {
    const selected = statuses.filter(s => feeds.includes(s.id));
    const dates = selected.map(s => s.as_of || s.last_good).filter(Boolean).sort();
    const gaps = selected.filter(s => !["ok", "no_rows"].includes(s.state));
    const labels = [...new Set(gaps.map(s => s.state))].join(", ");
    const caption = !selected.length ? "Source unavailable" : gaps.length ? labels : "Within SLA";
    const stamp = !dates.length ? "unavailable" : dates[0] === dates.at(-1) ? dates[0] : `${dates[0]} to ${dates.at(-1)} (mixed dates)`;
    return `<span class="evidence-badge ${gaps.length ? "evidence-warning" : ""}" data-evidence-badge>`
        + `As of ${escape(stamp)} · ${escape(caption)}`
        + (gaps.some(s => s.last_good) ? ` · Last good ${escape(gaps.map(s => s.last_good).filter(Boolean).sort()[0])}` : "")
        + ` · <a href="${escape(sourceHref(feeds[0] || "book", account))}">Source rows</a></span>`;
}

export function recordTree(value, label = "Collected fields") {
    if (value === null || value === undefined || value === "") return '<span class="none">Unavailable</span>';
    if (typeof value !== "object") {
        if (typeof value === "string" && /^https:\/\//.test(value)) {
            try { return `<a href="${escape(new URL(value).href)}" target="_blank" rel="noopener noreferrer">Source record</a>`; }
            catch { /* Invalid source strings remain escaped text. */ }
        }
        return escape(typeof value === "boolean" ? value ? "Yes" : "No" : value);
    }
    if (Array.isArray(value)) {
        if (!value.length) return '<span class="none">No recorded rows (not zero)</span>';
        return `<ol class="evidence-records">${value.map((r, i) => `<li>${recordTree(r, `${label} ${i + 1}`)}</li>`).join("")}</ol>`;
    }
    return `<dl class="evidence-fields">${Object.entries(value).map(([key, v]) => `<div><dt>${escape(key.replaceAll("_", " "))}</dt>`
        + `<dd>${v && typeof v === "object" ? `<details><summary>${escape(key.replaceAll("_", " "))} details</summary>${recordTree(v, key)}</details>` : recordTree(v, key)}</dd></div>`).join("")}</dl>`;
}

export function registryView(model, ui) {
    const registry = model.registry;
    if (!registry) return '<section class="panel"><h1>Source registry unavailable</h1><p>Rebuild with the versioned registry.</p></section>';
    const selected = ui.filters?.feed;
    const statuses = model.source_status || [];
    const entries = registry.feeds.filter(f => (!selected || f.id === selected) && (!ui.query || `${f.label} ${f.system}`.toLowerCase().includes(ui.query.toLowerCase())));
    return `<section class="page-head"><h1>Source registry & run ledger</h1><p>Registry v${registry.schema_version}. Planned is not failed. Measurement dates never advance on a refresh.</p></section>`
        + `<p>${escape(registry.regional_identity)}</p><p><a href="#/data">All sources</a></p>`
        + entries.map(f => {
            const s = statuses.find(s => s.id === f.id) || {}, run = s.execution;
            return `<section class="panel source-contract" data-source="${escape(f.id)}"><h2><a href="${escape(sourceHref(f.id, ui.filters?.aid))}">${escape(f.label)}</a></h2>`
                + badge(statuses, [f.id], ui.filters?.aid)
                + `<dl class="evidence-fields">${Object.entries({ System: f.system, Owner: f.owner, Query: f.query_file || f.collector,
                    Grain: f.grain, "Primary key": f.primary_key.join(" + "), Cadence: f.cadence, "Measurement SLA": `${f.sla_days} days`,
                    "Collection SLA": `${f.collection_sla_days} days`, Fallback: f.fallback, "PII class": f.pii_class, Consumers: f.consumers.join(", "),
                    "Critical for sending": f.critical ? "Yes" : "No", "Latest run": s.run_id || "Not recorded",
                    "Execution state": run?.state === "planned" ? "Planned, unexecuted" : run?.state || "Not planned / legacy snapshot",
                    "Run date": s.run_date, "Run detail": run?.reason }).map(([k, v]) => `<div><dt>${escape(k)}</dt><dd>${escape(v ?? "Unavailable")}</dd></div>`).join("")}</dl>`
                + (run ? `<p>Planned: ${!!run.planned} · Attempted: ${!!run.attempted} · Collected: ${!!run.collected} · Failed: ${!!run.failed} · Skipped: ${!!run.skipped} · As of: ${escape(s.as_of || run.as_of || "Unavailable")}</p>` : "")
                + (s.history?.length ? `<details><summary>Per-run history (${s.history.length})</summary>${recordTree(s.history)}</details>` : "")
                + (selected ? `<div data-source-results><h3>Stored evidence rows</h3>${ui.evidenceLoading ? "<p>Loading source rows...</p>" : ui.evidenceError ? `<p role="alert">${escape(ui.evidenceError)}</p>`
                    : sourceRowsHtml(ui.evidence, ui.filters) }</div>` : `<a href="${escape(sourceHref(f.id))}">Inspect accounts and source evidence</a>`)
                + "</section>";
        }).join("");
}

export function sourceRowsHtml(payload, filters = {}) {
    if (!payload) return "<p>No source rows loaded.</p>";
    const rows = payload.rows.filter(r => (!filters.aid || r.account_id === filters.aid));
    return `<p>${escape(payload.note)}${filters.date ? ` Selected chart date: ${escape(filters.date)}.` : ""}</p>`
        + `<p>${rows.length} stored account / source rows. Retained values are labelled; this is not a sum of current rows.</p>`
        + rows.map(row => `<article class="evidence-row"><h4>${row.account_id ? `<a href="#/account360/summary/account/${encodeURIComponent(row.account_id)}">${escape(row.account_name)}</a>` : escape(row.account_name || "Unattributed enterprise")}</h4>`
            + `<details${filters.aid ? " open" : ""}><summary>Inspect source fields and record links</summary>${recordTree(row.value)}</details></article>`).join("")
        + (!rows.length ? '<p class="empty">Unavailable: no matching stored source rows.</p>' : "");
}

export const ROUTE_SOURCES = {
    overview: ["book", "contracts", "attributes", "seller.invoices", "q07"],
    top50: ["book", "attributes", "seller.invoices"], account360: ["attributes", "contracts", "copilot", "ghas"],
    consumption: ["seller.invoices", "seller.mrr"], pipeline: ["attributes", "seller.opportunities", "seller.budgets"],
    ghe: ["contracts", "metered", "volume"], ghas: ["contracts", "ghas", "seller.protection"],
    copilot: ["copilot", "copilot_seats", "q07", "q19", "q20", "q22"], impact: ["q13", "impact", "q19", "q20"],
    "copilot-detail": ["q02", "q06", "q07", "q09", "q19", "q20", "q22"],
    signals: ["signals_gong", "signals_web", "seller.risks", "seller.support"],
    recommendations: ["recommendations"], data: [],
};

/** Give metric blocks explicit source provenance and make account rows keyboard-operable.
 * Charts without a point drill are explicitly read-only; their adjacent exact table remains available.
 */
export function decorateEvidence(root, model, view, account = null) {
    const statuses = model.source_status || [];
    const defaults = view === "data" ? (model.registry?.feeds || []).filter(f => f.group === "seller").map(f => f.id)
        : ROUTE_SOURCES[view] || ["q02", "q06", "q07"];
    for (const tile of root.querySelectorAll(".kpi, .workspace-metrics > div, .product-card, .panel, .product-trend, .metric-strip .metric, .fact, .detail-section, .stat-card, .billing-counts > div,.ci-card,.chart-panel,.side-section")) {
        if (tile.querySelector(":scope > [data-evidence-badge]") || tile.classList.contains("source-contract")) continue;
        const feeds = (tile.dataset.source || tile.closest("[data-source]")?.dataset.source)?.split(" ") || defaults;
        if (!feeds.length) continue;
        const ownLink = tile.matches("a,button") || tile.closest("a,button");
        const html = badge(statuses, feeds, account);
        if (ownLink) {
            const wrapper = document.createElement("span");
            wrapper.innerHTML = html;
            wrapper.querySelectorAll("a").forEach(a => a.replaceWith(a.textContent));
            tile.append(wrapper.firstElementChild);
        } else {
            tile.insertAdjacentHTML("beforeend", html);
            const number = tile.querySelector(":scope > .kpi-value, :scope > dd:not(.metric-note), :scope > .metric-value, :scope > .value, :scope > strong");
            if (number && !number.querySelector("a, button")) {
                const a = document.createElement("a");
                a.href = sourceHref(feeds[0], account, tile.dataset.field ? { field: tile.dataset.field } : {});
                a.title = "Inspect the contributing source rows";
                a.append(...number.childNodes);
                number.append(a);
            }
        }
    }
    for (const row of root.querySelectorAll("tbody tr")) {
        if (row.hasAttribute("data-account") || row.hasAttribute("data-row-href")) continue;
        const link = row.querySelector('a[href^="#/account360/"], a[data-account], a[href^="#/account/"], a[href^="#/enterprise/"]');
        if (link) {
            row.dataset.rowHref = link.getAttribute("href");
            row.tabIndex = 0;
            row.setAttribute("role", "link");
            row.setAttribute("aria-label", `Open ${link.textContent.trim()}`);
        } else {
            row.dataset.noninteractive = "Read-only source observation; not an account aggregate";
            row.title = row.dataset.noninteractive;
            const table = row.closest("table");
            if (!table.caption) {
                const caption = table.createCaption();
                caption.className = "chart-affordance";
                caption.textContent = "Read-only observed rows; use source links for provenance.";
            }
        }
    }
    for (const chart of root.querySelectorAll("svg")) {
        for (const point of chart.querySelectorAll("circle, rect")) {
            if (point.closest("a") || point.hasAttribute("data-chart-point")) continue;
            point.dataset.noninteractive = "Read-only trend; use the exact values and source rows";
            point.setAttribute("aria-label", point.dataset.noninteractive);
        }
        if (!chart.closest("a") && !chart.parentElement.querySelector(":scope > .chart-affordance")) {
            const note = document.createElement("small");
            note.className = "chart-affordance";
            note.textContent = chart.querySelector("a") ? "Select a point for source rows." : "Read-only trend. Exact values and source rows below.";
            chart.after(note);
        }
    }
    for (const point of root.querySelectorAll(".bar-row,.ci-dot")) {
        point.dataset.noninteractive = "Read-only observed comparison; use adjacent exact values and source rows";
        point.title = point.title ? `${point.title}. ${point.dataset.noninteractive}` : point.dataset.noninteractive;
        const chart = point.closest("figure");
        if (chart && !chart.querySelector(".chart-affordance")) {
            const note = document.createElement("small");
            note.className = "chart-affordance";
            note.textContent = point.dataset.noninteractive;
            chart.append(note);
        }
    }
}

export function evidenceRowEvent(event) {
    const row = event.target.closest?.("[data-row-href]");
    if (!row || event.target.closest("a,button,input,select,summary")) return;
    if (event.type === "click" || (event.type === "keydown" && ["Enter", " "].includes(event.key))) {
        event.preventDefault();
        location.hash = row.dataset.rowHref;
    }
}
