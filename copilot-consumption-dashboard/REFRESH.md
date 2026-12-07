# Daily refresh runbook (for the Copilot agent)

Follow these steps exactly. The session running them must have the **revenue-mcp-server** MCP connected. All paths are relative to `copilot-consumption-dashboard/`.

Config, data and output live in `~/CopilotConsumptionDashboard/`, outside the repo. **Never copy them into the repo or commit them.** They contain customer data and the repo is public. Don't modify any repository files during a refresh.

## Extraction failures and data-only repairs

- Query 17 uses `rev_source.salesforce_parent_account_monthly_tam_som_fact`.
  An unresolved-table semantic error needs catalog/schema verification and a code
  repair, not repeated unchanged queries. A later access-denied retry does not
  establish that authentication caused the original failure.
- If `query_kusto` is unavailable, report the affected extraction as blocked.
  Do not substitute another dataset or relabel historical results as newly read.
- For an authorized data-only repair, render and execute the affected queries
  verbatim, collect from the same session through step 3, then build through
  step 5. Existing collected results remain available; do not fetch unrelated
  signals, reinstall the skill, or send email.
- Report the repaired query's collection timestamp and actual source date
  separately from the dashboard build time, and identify any carried-forward
  results. A new HTML timestamp alone does not demonstrate fresh extraction.
- An isolated worktree fix does not update the recurring source checkout.
  Report that integration boundary without changing automation.

## Daily refresh

1. **Render the queries**
   ```bash
   python3 refresh.py render
   ```
   This prints one block per numbered file in `queries/` (01–23), like `=== 07 · query_kusto · database=rev_source ===`, followed by the query text. If it reports missing config, stop and tell the user to create `~/CopilotConsumptionDashboard/config.json` from `config.example.json`.

   Rendering creates a private `data/active_run.json` and per-feed `data/ledger/`
   entry. KQL headers include the run ID. Collect in that same session and after
   that run's start; a previous run's same-day raw file is not current evidence.
   Re-rendering starts a new run, so execute its required queries rather than
   reusing an earlier nonce.

   Queries 19–21 read `rev_source_dependencies` (19) and `service_sales_analytics` (20, 21). Their columns were taken from the upstream table definitions, not from `getschema`. Before the first collection, run `<table> | getschema` once for each table named in their header comments. If a column is missing or renamed, report the query as blocked and repair it in code. Don't edit the printed text during a refresh.

2. **Run every query verbatim**
   - `query_salesforce` blocks → `revenue-mcp-server-query_salesforce` with the SOQL exactly as printed.
   - `query_kusto` blocks → `revenue-mcp-server-query_kusto` with the `database` from the header and the query text **exactly as printed**, including the leading `// qid:NN …` comment line.
   - Do not edit, reformat, summarise or add `take` limits. The collector matches on exact text.
   - Parallel calls are fine. If a call returns "Tool … does not exist" or a transient error, retry that query once.

3. **Collect the results from this session's log**
   ```bash
   python3 refresh.py collect
   ```
   Exit code 2 means some queries weren't found (it lists the IDs). Re-run just those queries verbatim, then run `collect` again.

   `collect` reads only this session's log (from `COPILOT_AGENT_SESSION_ID`) and never falls back to other sessions. When running it outside the session that ran the queries, pass `--session <id>`.
   It accepts successful execution-pair and post-tool-hook events, preserving the
   tool timestamp and exact query match. Malformed or capped Kusto results are
   reported and not collected.

   `customer-pulse/canvas/sources.json` is the shared source/SLA contract. Offline
   syntax/identifier, identity-conflict and row-drop checks precede publication.
   Missing or invalid critical feeds block the build; malformed optional feeds
   are withheld with warnings. `data/quality.json` records the dated decision,
   including failures, for the subsequent Pulse digest gate. A smoke check cannot
   validate remote schemas or permissions. Do not repair quality failures by
   relabelling collection dates or bypassing the gate.

4. **Fetch Copilot Impact and feature settings per enterprise**
   ```bash
   python3 refresh.py slugs
   ```
   Query 13 supplies the owned slugs. For each **outstanding** line, call only
   the named feeds: `impact` → `revenue-mcp-server-get_copilot_impact`,
   `settings` → `revenue-mcp-server-get_copilot_feature_settings`, both with
   `namespace: "enterprise"`. Parallel batches of roughly eight are fine.
   Collect `feature_disabled` and `low_or_no_usage` as returned; they are not
   failed calls. Run `python3 refresh.py collect` and `python3 refresh.py slugs`
   again. A definitive **not found** is a reported terminal gap for that slug
   and feed **today**, not a successful payload and not a request to retry.
   Retry a transient failure once; if still outstanding, report it as missing.
   The next daily refresh checks ownership and availability again.

   Feature settings are what let the dashboard tell *"CLI is switched off"* apart from *"CLI is on and nobody uses it"*, so skipping them leaves the surface gaps blank rather than wrong.

   **Salesforce Account Recommender:** call `revenue-mcp-server-get_account_recommendations`
   once with `owner: "therajeev08"`, `status: ["New", "Working", "Saved", "Stale"]`,
   and `limit: 100`. Run `python3 refresh.py collect` again in the same session.
   The feed is read-only and separate from Pulse signals, actions, and email. If the
   call fails, report it; a missing feed is unknown and an older collected feed
   retains its original timestamp. If the returned count reaches 100, report possible
   truncation: this endpoint offers no pagination.

5. **Build the dashboard**
   ```bash
   python3 build_dashboard.py --summary
   ```
   Any `WARNING … 1000 rows` line means a query hit the row cap. Report it, because the query needs splitting.

   Query **18** supplies enterprise model usage for Impact (separate from account-grain query 11).
   It packs stamp/integration-model slices into one row per owned enterprise and reports a shared
   source cutoff for latest 7d, prior 7d and latest 28d. The builder rejects duplicate dimension
   keys, ambiguous enterprise identity, incomplete arrays and non-reconciling totals. A rejection
   is an extraction/data-integrity failure, not zero usage; do not remove the guards or shorten
   the model list to make a build succeed. Blank model names remain unattributed allocation.
   Missing q18 stays unknown; carried q18 retains its original collection time and source cutoff.
   Recollect q13–15 and q18–21 after upgrading: legacy raw files without the
   stamp-scoped identity contract are not reused. Only verified GitHub.com slugs
   from q13 are eligible for enterprise Impact/settings calls. A numeric enterprise
   ID alone does not distinguish regions; never substitute a name match or reroute
   an ambiguous record to another namespace.
   The panels label source cutoffs older than three days as stale, independently of build time.

   Queries **19–22** feed the code review, coding agent and AI-units-by-feature panels (the warehouse tables behind the Copilot AIU, CCR and CCA reports):
   - **q19** gives monthly CCR coverage, penetration and lead time per owned enterprise. The current month is month to date.
   - **q20** gives monthly CCA adoption and the latest EPI by complexity per enterprise or organization owner.
   - **q21** gives the latest CCA expansion opportunity and new-logo readiness.
   - **q22** gives weekly AI units and gross usage value by feature per account.

   **q23** reads `rev_source.proxima_enterprise_account_weekly_ubb_summary_fact`
   by its Salesforce mapping; the regional dimension joins on its supplied
   stamp-qualified surrogate, never a numeric owner ID. Account details show up
   to 13 reporting weeks per tenant. The fact is weekly (documented latency:
   168 hours), not a current licensing snapshot. Report q23 quarantine warnings:
   ambiguous/incomplete tenant series are withheld without blocking other sources.
   A missing q23 may be carried with its original date or remain unknown.

   Rates are recomputed from summed counts, never averaged across owners. CCR rows that can't be reconciled to one enterprise are withheld and counted. Each source keeps its own collection state (collected, no rows, carried with its original date, or missing), and a missing source is unknown, not zero. The panels don't link to Power BI and don't claim the outcomes are caused by Copilot.

6. **Refresh the chat skill** (keeps the `copilot-dashboard-ask` skill in sync with this code)
   ```bash
   python3 ask.py install-skill
   ```

7. **Report back** in a few lines:
   - the headline line printed by the builder;
   - the top 5–8 changes, prioritising `bad`/`warn`;
   - Impact and feature-settings payload counts, terminal not-found gaps by
     slug/feed, and anything still outstanding, separately;
   - the path `~/CopilotConsumptionDashboard/dashboard.html`;
   - any missing sources or warnings.
