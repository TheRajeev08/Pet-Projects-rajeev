# Customer Pulse

A morning dashboard for the accounts you own in Salesforce. Each day it answers three questions across GitHub Enterprise (GHE), GitHub Advanced Security (GHAS) and GitHub Copilot:

- **What changed?** Contracted and used seats that were added or dropped since yesterday, per product.
- **What needs attention?** Risks, such as a renewal with falling usage or low adoption.
- **Where can I grow?** Opportunities, such as usage above contract or whitespace.

A daily automation refreshes the data, emails you a short digest of what is new, and updates a canvas in the GitHub Copilot app that you can click through for detail.

## What you see

| Tab | Shows |
| --- | --- |
| **Overview** | Separate ARR, observed Billed LTM, usage forecast and pipeline figures; product mix, 120-day renewal radar, actions and today's changes. |
| **Top 50** | Owned accounts ranked by ARR, observed billed LTM or renewal date; product billing/seats, closed-month consumption changes, health, SE issues, email and Gong-call recency, people/PoCs and recorded tech stack. Ties use name then ID; missing rank values go last. |
| **Account 360** | Full-page Summary, Commercial, Products & consumption, Security, Success & support and Activity sections. Open it from Top 50 or the existing account preview. |
| **Consumption** | Thirteen closed months of metered consumption billed USD per product (consumption invoices only, so not total product billing), matched-account comparisons and changes, plus metered, volume and Both customer counts. Metered comes from positive invoices on any channel (Zuora, azure) or metered MRR. Volume comes from license MRR or the GHE/GHAS contract and licensing models, each dated by its own source. GHE Cloud volume is labelled as family-level GHE licensing, which may include Server. Products without a volume source show Not available, and Copilot MRR without a Copilot invoice (invoice feed collected, including with no rows) is counted separately rather than as volume. Code Security, Secret Protection, Code Quality and bundled GHAS have separate views even without invoice rows. |
| **Copilot** | Embedded adoption dashboard: account plays, usage, surfaces, models, Impact, forecasts and modeled whitespace. Copilot code review (CCR), coding agent (CCA) and AI units by feature appear here for the book, in Impact for each enterprise, and in Account 360 and the account panel for accounts the data applies to. **Seats & actions** keeps Pulse's seat table, health mix, usage funnel, actions and changes. |
| **Impact** | The embedded dashboard's Copilot Impact view on its own tab: enterprise adoption phases, throughput, cost and ROI where the snapshot has them, and a clear empty state where it does not. It also shows CCR coverage and lead time, CCA adoption and EPI lift, AI units by feature, and coding agent opportunities. These are observational and do not attribute outcomes to Copilot. |
| **GHE** | Contracted seats, metered and billable users, adoption and explicitly observed zero-seat whitespace; missing product rows are not whitespace. |
| **GHAS** | Component-specific billing trends and customer billing models, GHAS/Code Quality usage, parent-model whitespace and account-level repository/commit protection. The `#/ghas` link remains compatible. |
| **Pipeline & renewals** | Monthly renewals, license opportunities, revenue retention, budgets and renewal risk alongside health, usage and support. |
| **Signals** | Evidence-backed Gong, public-web and optional ZoomInfo signals, plus read-only Gainsight risks and urgent/high support escalations with coverage dates. Existing local actions remain separate. |
| **Recommendations** | Existing live Salesforce Account Recommender evidence; exact duplicate signal evidence is collapsed without fuzzy product matching. |
| **Data** | Versioned source registry, per-run execution ledger, source evidence, account/source coverage, dates, failures and unavailable connections, plus detection rules and thresholds. |

Each product tab also lists that product's actions and seat changes. Click any account to open its detail panel: seats by product and type, its actions, its seat changes over the history window, Copilot health and usage, and account context such as billing and support.

The Copilot tab reads `model.json` and `dashboard.html` from `copilot_home` in Pulse config (default `~/CopilotConsumptionDashboard`). It embeds a same-origin dashboard at `/copilot/`; a fallback link opens it in its own tab. The account panel's **Open in Copilot dashboard** link selects that account in the embedded view. The standalone Copilot canvas is not replaced. All refresh buttons use Pulse's one configured refresh coordinator; no automation id is baked into the frontend.

Mark an action **Done** or **Dismiss** it once handled. The choice is stored locally (never in Salesforce), hides the action unless you tick *Show done*, and can be undone with **Reopen**.

Signals also appear in the account drawer and daily email. The header badge counts new verified High signals; **Needs verification** items stay in the feed but are excluded from the badge and email. Signals are emailed once, without the recurring-action reminder interval.

### Internal seller feeds

`seller-plan` and `seller-collect` add read-only internal data beneath an explicitly
selected `CP_HOME/seller/`. They do not send email, alter CRM records, mark actions,
change schedules, or install extensions. The existing refresh is unchanged unless
the optional collection stage in [REFRESH.md](REFRESH.md) is approved.

| Source | Coverage and limits |
| --- | --- |
| Existing Pulse / Copilot facts | AI-credit billing, Code Security/Secret Protection billing, parent-model GHE/Security potential seats/SOM and deployment. Parent estimates must not be summed across children. |
| `rev_source` | Consumption invoices, model costs, MRR, account-grain self-serve Team revenue, license opportunities, support and services. Team org names are not supplied by the account-grain fact. |
| C360 (experimental) | Actions rolling runner/job observations, repository/commit protection and revenue retention (not MAU retention). |
| Gainsight | Latest-per-entity risk CTAs, success-plan objectives/goals and timeline; dated sentiment. Sparse account matches can reflect parent/sibling CO attribution. |
| Revenue Salesforce tools / Contact SOQL | Account-linked issues, Gong participants, notes, partners and child accounts. Account 360 POCs are Salesforce Contacts, including contacts without email. Current issue status is not a historical status-transition log. |
| WorkIQ Outlook | Read-only email headers/threads over 180 days, searched per current (fresh, successfully collected) Salesforce Contact email. Only those verified contacts are stored as correspondents; other recipients are discarded. No bodies, drafts or sends. Capped/paginated results are rejected, not reported as complete. Outlook calendar is not read: the connector cannot scope calendar reads to attendees at source, so meetings come only from account-scoped Gong calls. Meetings without Gong recording are therefore not shown. |
| Enterprise budgets | Activity collects explicit enterprise/proxima namespace and slug via `get_salesforce_account`; the subsequent budgets group uses those mappings. Missing scope, omitted results or unrecognized responses are No data, not a guessed lookup. Per-user budgets are excluded. The API supplies no currency, so raw decimal amounts are labeled with unknown currency rather than inferred USD. |
| Regional licensing | Account 360 → Products shows daily Revenue licensing observations per verified Proxima tenant and stamp: GHE seats purchased/consumed, metered Code Security, Secret Protection and Code Quality committers, Copilot Business/Enterprise seats, and maximum committers (not purchased seats). Missing products are unknown. Counts are not added to Salesforce-account telemetry. |

The digest distinguishes “first observed” (previous count unknown) from adoption
after an observed zero. Regional licensing changes use exact counts. Salesforce
account telemetry alerts separately on aggregate GHAS, Code Security and Secret
Protection active committers, and Code Quality active committers and active repos.
A one-count move can qualify on a small account: nonzero-to-nonzero changes
must meet the configured percentage. Omitted eligible security/licensing rows
are not marked emailed. Account 360 → Copilot shows q23 regional billing weeks
alongside, never added to, the q07 account trend.
| Tech stack | Separately approved reads of linked SE issues (open and closed), their comments and nonprivate account-scoped Gong calls. Dated quotes distinguish reported use from evaluation, plans, history and mentions; proofs of concept are not a source. |

Account entitlement has not been established by the mere existence of a source.
Readiness labels distinguish already-collected fields from new internal feeds.
Missing rows show **No data**, never an invented zero. Failed/stale rows remain
inspectable but are excluded from current enrichment totals. Dollar figures carry
`[ARR]`, `[Billed]`, `[Usage est.]` or `[Model est.]`; distinct `[MRR]`, `[Booked]`,
`[Budget]`, `[Services est.]` and salary `[Assumption]` labels prevent conflating those measures.
Services expected revenue is identified separately from bookings. Invoiced units
remain separate by product, billing source and unit of measure; model actor counts
are never summed across slices. Billed LTM is an observed subtotal, with month
coverage; p06 LTM aggregates remain available when monthly invoices are absent.
Thirty/ninety-day billing views compare one/three **closed calendar months**, not
daily spend. Customer-admin reporting, alert severity/counts, per-user/team data,
customizations and agent outcomes are not added by these feeds.

Before live rollout, approve the extension update, private-to-published model
refresh and optional daily read-only collection change separately. Development
uses synthetic fixtures/private homes, never the installed extension or live raw,
model, snapshot or action-state files.

## How it works

### Source contracts and freshness

[`canvas/sources.json`](canvas/sources.json) is the shared v1 contract for both dashboards,
bundled inside the canvas so standalone installation does not need a repository checkout. Defaults
are resolved in this order: global, group, feed. Each feed declares its system,
query/collector, maintainer, grain/key, cadence, measurement and collection SLAs,
fallback, PII class, criticality and consumers. All existing p01-p06 and q01-q23
query files are checked against it; adding a query without a declaration fails
the inventory check. Regional usage requires a source surrogate and explicit stamp;
licensing snapshots require a verified inventory link and the returned canonical slug
and stamp. Legacy enterprise packets without stamp-scoped attribution are withheld.

Run ledgers live privately in `CP_HOME/state/ledger/` and the Copilot data directory's
`ledger/`. They distinguish planned-but-unexecuted, attempted, collected, failed
and skipped; feeds outside a run's scope are explicitly not scheduled. Validated
measurement dates are persisted separately from collection times. The Data page
shows the latest planned attempt and history, without allowing an unrelated skipped
run to hide a failure. Legacy or external collectors without run evidence remain
unrecorded/not scheduled, never inferred successful from the existence of rows.

Before building, offline query smoke checks catch malformed delimiters and the
known reserved `latest` / bare `kind` identifiers. They are **not a Kusto/Salesforce
compiler** and cannot validate remote tables, permissions or semantics. Additional
checks reject null keys, conflicting attribution (including packed q21 rows) and
row counts below 50% of a prior collection of at least ten rows. Critical quality
failures retain the previous dashboard; optional malformed feeds are withheld
with warnings. For q23, invalid tenants are withheld individually; a source-wide
row-count drop still withholds the feed. Copilot writes its dated quality result before publishing, so an
unresolved failed Copilot build also blocks Pulse's build/send path until a
successful quality result replaces it.

Digest generation lists critical missing/failed/stale Pulse feeds and quality
failures in a **SEND BLOCKED** header. `needs_send` is false and even forced
`mark-sent` refuses such a digest. Optional failures remain warnings. This does
not change schedules or send mail; the runbook still owns the sending decision.

### Seller brief and source drill-downs

Account 360 Summary leads with the account/renewal/team/risk/action, then 7/30-day
changes, commercial context, products, signals, people/activity, whitespace and
coverage. All stored account fields remain in expandable evidence sections.
Unknown values stay unavailable, and enterprise evidence uses only unique confirmed
Salesforce mappings. **Printable one-page meeting prep** opens a read-only HTML
summary; long text and activity lists are abbreviated there, with the full evidence
retained in Account 360.

Tiles and sections label source dates and SLA state, including mixed dates and
last-good readings. Metric links lead to normalized stored rows, account context
and retained source links; they never run a live query. Seller chart points carry
their date/product/account into the source explorer. Observational charts without
an exact point drill are explicitly read-only, with exact-value/source links.
Search, sort and supported filters are encoded in the URL for reload/share/back.

```mermaid
flowchart LR
  A[Daily automation] --> B[pulse.py render]
  B --> C[Revenue MCP<br/>Kusto p02–p06]
  B --> D[Salesforce CLI<br/>p01 book of accounts]
  C --> E[pulse.py collect<br/>reads this session's log]
  D --> E
  E --> S[pulse.py signals-plan<br/>Gong, public web, optional ZoomInfo]
  S --> T[pulse.py signals-ingest<br/>validate evidence and classify]
  T --> F[pulse.py build<br/>seat changes, actions and signals]
  F --> G[(~/CustomerPulse<br/>model.json, status.json)]
  G --> H[Customer Pulse canvas]
  F --> I[pulse.py digest] --> J[WorkIQ sendMail<br/>to you]
```

| Query | Database | Used for |
| --- | --- | --- |
| `p01_universe.soql` | Salesforce | Your book: accounts you own, with type, industry, country and parent |
| `p02_contracted.kql` | service_sales_analytics | Contracted seats and ARR per product type per day |
| `p03_ghe_usage.kql` | rev_source | GHE metered users, volume billable users and GHEC monthly users |
| `p04_copilot.kql` | rev_source | Copilot assigned and at-risk users per day, latest health scores and contracted Copilot seats |
| `p05_ghas_cq.kql` | c360 | GHAS active committers per day and Code Quality usage |
| `p06_attributes.kql` | c360 | Account attributes: ARR, next renewal, adoption, Copilot usage funnel, product flags, billing and support |

Queries are templated with your owner id and a per-run nonce. `collect` only accepts a result whose query text matches the rendered file exactly and that ran in this session after the run started, so results from other sessions or edited queries are never mixed in.

C360's owned-account and attribute queries anchor their ten-day lookback to its latest published snapshot within the past 45 days, not to the refresh date. This preserves available attributes during an upstream publishing delay without treating them as fresh: status still uses the actual measurement date. A collected attributes feed with no dated C360 rows is marked suspect, not OK. Refreshing Pulse cannot advance an upstream measurement date; a stale feed can need its source pipeline restored.

Seat changes are compared day to day per product. A change that is undone within a few days is shown struck through, and a day whose load looks partial is held back rather than reported as churn. Sources that reload their whole recent history each day (GHE billable users and Copilot seats) are merged across days, so a late refresh adds the missing days without re-dating earlier ones. A zero-total placeholder a source leaves on an earlier date is never read as seats dropping to zero, and never replaces the real value an earlier refresh captured for that date. A contracted-seat drop is High only when it is large in seats, or large in percentage and at least a few seats, so a 1 → 0 change on a small account stays Medium. The Data tab explains each rule with your current thresholds.

The email lists only what is new since the last one sent: High items first, then seat changes and other actions, with up to ten per section and "+N more in the dashboard" beyond that. On a busy day it shows fewer per section to stay within the mail size limit. If the automation runs again the same day and nothing new has appeared, no second email is sent.

## Setup

1. **Sign in to Salesforce with the CLI.** p01 runs through `sf`; if it is unavailable the runbook falls back to the Revenue MCP.
   ```bash
   sf org login web --alias pulse-github --instance-url https://github.my.salesforce.com
   ```
2. **Create your config** in `~/CustomerPulse/config.json` (set `CP_HOME` to use another folder):
   ```bash
   python3 customer-pulse/pulse.py init-config \
     --owner-id <your 18-character Salesforce user id> \
     --owner-name "<your name as shown in Salesforce>" \
     --digest-to <your work email>
   ```
   `config.example.json` lists every key. Thresholds can be overridden under `thresholds`.
3. **Install the canvas.** See [canvas/README.md](canvas/README.md).
4. **Create the daily automation** in the GitHub Copilot app with a prompt such as *"Follow customer-pulse/REFRESH.md"*, with the revenue-mcp-server and workiq MCP servers available. Then store its id so the canvas Refresh button can start it:
   ```bash
   python3 customer-pulse/pulse.py init-config --workflow-id <automation id>
   ```

The automation builds from the default branch, so changes to this folder only take effect once merged.

## Commands

| Command | Does |
| --- | --- |
| `pulse.py render --new-run` | Starts a run and writes the queries to run, with their database and file. |
| `pulse.py collect` | Runs p01 through `sf` and saves this run's MCP results. Exit code 2 lists what is missing. |
| `pulse.py signals-plan` | Prints fixed account-scoped tool tasks and a strict record schema; default budget 25 calls. |
| `pulse.py signals-ingest --stdin` | Ingests a JSON array of <=5 records; `--source-status gong=ok` (or failed/not_connected) records source health. |
| `pulse.py build` | Rebuilds `model.json` and `status.json`. Exit code 1 keeps the previous dashboard; 3 means another run holds the lock. |
| `pulse.py digest` / `digest --mark-sent` | Writes today's email body, then records it as sent once the send appears in the session log. |
| `pulse.py status` | Prints each source's freshness. |
| `pulse.py privacy-scan [--all]` | Blocks staged lines that contain one of your account names or a Salesforce record id. |

See [REFRESH.md](REFRESH.md) for the exact steps the automation follows.

## Privacy

This repository is public. Config, raw query results, history and output all live in `~/CustomerPulse/`, never in the repo, and tests use synthetic data only. Before committing, run the privacy scan, or install it as a pre-commit hook:

```bash
hook="$(git rev-parse --git-path hooks)/pre-commit"
printf '#!/bin/sh\nexec python3 customer-pulse/pulse.py privacy-scan\n' > "$hook" && chmod +x "$hook"
```

Signal snippets (at most 300 characters), provenance, source status and company-id cache are stored atomically under `~/CustomerPulse/signals/`. Signals older than 180 days are rejected/pruned on ingest and pruned again on build even if collection failed. LinkedIn is never accessed. External content is treated only as data and is HTML-escaped in email and rendered as text in the canvas; links require HTTPS. Unavailable signals never block telemetry build or the email. Optional sources that have never run do not downgrade telemetry health, but remain visible in Data.

Set `gong_email` with `pulse.py init-config --gong-email <your Gong participant address>`; it is independent of `digest_to`. The `signals` config block deep-merges defaults: top 50 by ARR, 10 web accounts/day, three-day participant lookback, weekly account sweep, three calls/account, 25 daily tool calls, ZoomInfo disabled, 180-day retention and 300-character evidence. Smaller retention/snippet limits are allowed; privacy caps cannot be raised. Competitor aliases can be edited using `signals.competitors` (brand -> array of word-boundary phrases); omitted aliases use `pulse/signals.py`. Theme keyword rules and suggested GitHub plays are also in that module.

ZoomInfo is **Not connected** until enabled and connected separately. Enrichment can consume credits; the planner caches exact-name company matches from session results and batches at most ten ids. If a budget defers tasks, the report must call it out. Do not mark a partially completed source OK.

## Tests

From the repository root, pin both data roots away from real customer files:

```bash
export CP_HOME="$PWD/.synthetic-test-home/pulse"
export CCD_HOME="$PWD/.synthetic-test-home/copilot"
(cd customer-pulse && python3 -m unittest discover -s tests)
(cd copilot-consumption-dashboard && python3 -m unittest discover -s tests)
node --test customer-pulse/canvas/tests/ customer-pulse/canvas/copilot/tests/
node copilot-consumption-dashboard/tests/test_ask_engine.js
```

The canvas suite includes a real headless-Chrome crawl at 390px and 1440px with a
temporary browser profile and synthetic model roots. It visits all primary routes
and Account 360 tabs, clicks metric/row/point targets or checks explicit read-only
affordances, checks reloadable filters and document overflow, and prints the meeting
prep to verify one A4 page. Chrome must already be installed (`CHROME_BIN` overrides
the platform default); no browser package or download is required.

## Signals classification

Competitors are matched on word boundaries, including GitGuardian. Claude models inside Copilot are not competitors; bare Claude requires explicit coding-tool context. Fixed themes cover agentic SDLC, organization-wide skills, productivity/AI ROI, AppSec/supply chain, platform engineering, modernization, CI/CD speed and code quality. Each has a concrete GitHub play. Gong calls without a competitor or theme are skipped (a GitHub mention alone is not a signal there).

The engine verifies quoted evidence against matching tools in the current session after planning, binds Gong evidence to the call id/account/date, and requires a returned citation for web links. It never accepts an agent-supplied priority, reason, play or confidence. See [REFRESH.md](REFRESH.md) for the non-blocking signals step between collection and build.
