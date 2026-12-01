---
name: smedc-business-analysis
description: 根据企业智脑（SMEDC）的结构化经营数据生成经营诊断、周报或月报，并由智能体给出有数据依据的经营建议。 Use for tenant-neutral operating reports and evidence-backed advice.
---

# SMEDC Business Analysis

Generate operating diagnosis, weekly meeting, and monthly meeting reports from SMEDC structured data. The employee-owned agent performs the MCP calls through the user's authenticated launcher session; the local scripts validate saved SMEDC envelopes, aggregate launcher-managed partition extracts, and render self-contained HTML. After rendering the factual draft, the agent reads the report and its facts, develops business judgments, and embeds evidence-backed advisory feedback in the same HTML. Running the existing report scripts alone does not complete this workflow.

**Audience and completion rule — all report types:** Diagnosis, weekly, monthly, and partial reports are read directly by restaurant owners. Turn relevant analysis checks into useful business judgments or concrete recommendations: what may explain the pattern, what to check or try, and how the result changes the next action. Do this before deciding what prose to omit. Keep useful checks; removing warning words alone is not a substantive revision. Apply the same rule to agent-authored advice and shared report-template copy. Complete two layers: every current-period store gets meal-period, dish, and stall baseline analysis; only then select enterprise priorities. The 3–5 finding guideline limits enterprise findings, never store coverage. Weekly and monthly HTML share the fixed V4 dashboard with dedicated store, advice and customer voice pages. In diagnosis HTML, each store appears in its own initially collapsed card, three columns on desktop, and expands to the full report width. Data-unavailable sections get a brief truthful scope note, not invented analysis. The detailed writing criteria are in [the operating advisory guide](references/business_advisory.zh.md).

**Required prerequisite:** Use `smedc-mcp` for official SMEDC install, update, repair, login, and MCP session setup. Use the approved exact pin from the current core Skill, with MCP entry `smedc`. This companion does not maintain a separate installation version; never choose npm `latest` or derive a pin from service metadata.

**Release gate:** The core Skill owns the published and independently verified launcher pin. If its local copy is stale, follow its official update procedure within the employee-authorized scope before an authorized launcher upgrade. Generated plans use filtered range downloads, which require Launcher 0.8.0 or newer and the matching filtered range service deployment. Verify the connected service before executing a generated plan.

If `smedc-mcp` is not installed, do not begin report data access. Explain that it is required, identify the official source at <https://github.com/YinXiaoyu-1998/smedc-mcp-skill>, and offer to install it only if the employee explicitly authorizes that installation. Never install it silently. Never install or import `smedc-delivery-ledger` automatically.

## Optional bundle download mode

Range is the default. Add `--download-mode bundle` to `build_query_plan.py` only after the core-approved launcher is connected and the matching ZIP service deployment is known available. `--download-mode range` explicitly selects the foundation workflow. Tools/list alone cannot establish service availability: Launcher contracts are statically registered.

Bundle extracts use `download_structured_partitions` throughout.

1. Start with the generated range selector, `mode: "range"`, `delivery: "bundle"` and the
   persisted `idempotencyKey`. If the response is lost before it yields a request ID, retry the
   exact input with the same key.
2. For processing results, save `requestId` and follow `retryAfterSeconds`. Use
   `{mode: "resume", requestId}` to continue delivery or `{mode: "status", requestId}` to check
   progress only. Use the ID already saved in `downloadState` when resuming a prior run.
3. Save the full local response at `outputFile` after verification. A status response of
   `succeeded` or `empty` still needs delivery. Check MCP `isError` and preserve
   `failed`, `partial_failed` and `expired` as unsuccessful.

`record-result` accepts progress and verified local delivery responses. On stale or expired
bundle failures, `split-failed` renews the same scope with a fresh key, including a one-day
scope. Other failed batches use the existing date splitting rules. Merge and split preserve
the selected `downloadMode`. Re-merge older saved plans that declare `downloadMode: bundle`
to refresh their steps while retaining saved request IDs and keys. Regenerate mixed plans and
older bundle plans without an explicit mode.

If ZIP support is removed or unsupported, regenerate saved plans with `--download-mode range`. Do not silently retry a bundle failure as range. Authentication, integrity and source-scope failures stop the workflow; they must never be bypassed. Source filters and successful-local-batch validation/sharing/refcount cleanup apply identically to both modes.

## Boundaries

- Before querying report data, call `smedc_get_current_user` and save the full response as `current_user.json`.
- The only report-company source is `smedc_get_current_user.user.organizationName`. Missing, non-string, or blank organization names are a contract error; stop and tell the user their SMEDC account organization must be corrected.
- Do not infer a report company from display name, email/domain, filenames, partition `enterpriseName`, store names, configuration defaults, or examples.
- `enterpriseName` remains only the structured-data selector used for coverage and partition downloads.
- Use these SMEDC MCP tools for reports: `smedc_get_current_user`, `list_structured_datasets`, `describe_structured_dataset_coverage`, `download_structured_partitions`, `query_structured_dataset`, and, when an upload is still processing, `query_jobs`. Weekly and monthly customer voice additionally uses the authorized read-only `query_store_reviews`.
- Do not use direct HTTP, service databases, service configuration, or internal storage.
- Do not handle passwords or tokens.
- Do not request, reveal, copy, or persist presigned URLs. Let `download_structured_partitions` consume them inside the launcher and return a launcher-managed local directory.
- Do not ingest user-provided local CSV, XLSX, or workbook files as a compatibility report source.
- Do not add monthly profit or profit-rate reporting.
- Advisory analysis uses the same saved SMEDC facts and the current employee-owned agent. Do not send report data to a third-party analysis service, install consulting skills, or add an API/model credential dependency for this step.
- Recommendations do not authorize price changes, menu removals, campaign spending, staff changes, or messages to other people.

## Workflow

When associating dish sales with a dish catalog or authorized cost cards, read
[dish-name association rules](references/dish_name_association.zh.md): prefer
`matched_product_name`, then use `product_name` only when the first is empty or unmatched.
Keep multiple candidates ambiguous. For requested recipe/item/store analysis, read
[cost-card local CSV analysis](references/cost_cards.zh.md). Cost cards require a separately
verified service rollout and tenant configuration, in addition to the core-approved launcher. Weekly and monthly report runners apply the same name precedence and retain the match field and ambiguity status in durable facts. Their product panels preserve original item names separately even when linked names match: the current dishes contract has no independent quantity-unit field, so display “原品项单位”, never invent “份” or convert quantities. Source-labelled tableware, processing, packing and packaging charges are separate from physical-product rankings and demand rates; retain their quantities and income for reconciliation. These are fixed report rules, not tenant opt-ins.

1. Use `smedc-mcp` to install or verify its approved exact launcher pin, configure the `smedc` MCP entry, and complete login. Continue only after the authenticated MCP session exposes the business tools.

   If the same request first uploads a `business` or `dishes` source through the prerequisite skill, save the returned `jobRef` and call `query_jobs({query: {mode: "import_receipt", jobRef}})` until `published`. Treat `failed` as terminal and report the service error.

2. Create a run directory, for example `runs/2026-09-05-weekly/`, with durable evidence paths:

   ```text
   current_user.json
   registry_response.json
   coverage_business.json
   coverage_dishes.json
   coverage_dish_catalog.json
   coverage_in_store_orders.json
   query_manifest.json
   partition-extracts/
   query-results/
   bundle.json
   facts/
   advisory.json
   report.html
   ```

3. Call `smedc_get_current_user` and save the full returned envelope as `current_user.json`.

4. Call `list_structured_datasets` and save the full returned envelope as `registry_response.json`.

5. For weekly and monthly reports, read [the dashboard procedure](references/weekly-dashboard.md#堂食客流与估算翻台) before requesting coverage and preparing headcount exclusions. Call `describe_structured_dataset_coverage` once for each canonical dataset, in this order: `business`, `dishes`, `dish_catalog`. Save the envelopes as `coverage_business.json`, `coverage_dishes.json`, and `coverage_dish_catalog.json`. After selecting `enterpriseName`, obtain scoped business/dishes coverage, and scoped `in_store_orders` coverage for weekly and monthly reports, using that enterprise and the report's store selection. Save the order coverage as `coverage_in_store_orders.json`. Generated `coverageRequests[]` records these exact inputs; repeat coverage and regenerate the plan if the selection changes. Do not infer `storeIds` from coverage.

6. Choose the exact `enterpriseName` shown in both partition coverage responses, then run `python3 scripts/build_query_plan.py` with that selector, the saved current-user response, the requested report type, and date windows:

   ```bash
   REPORT_TYPE=weekly  # weekly, monthly or diagnosis
   python3 scripts/build_query_plan.py \
     --report-type "$REPORT_TYPE" \
     --current-user runs/RUN_ID/current_user.json \
     --current-start YYYY-MM-DD \
     --current-end YYYY-MM-DD \
     --previous-start YYYY-MM-DD \
     --previous-end YYYY-MM-DD \
     --yoy-start YYYY-MM-DD \
     --yoy-end YYYY-MM-DD \
     --enterprise-name "示例企业" \
     --store-name-contains "示例品牌" \
     --registry-response runs/RUN_ID/registry_response.json \
     --coverage-dir runs/RUN_ID \
     --output runs/RUN_ID/query_manifest.json
   ```

   Use `--report-type diagnosis`, `weekly`, or `monthly`. For an explicit list of stores, pass `--store-names` followed by their exact full names. Add `--store-name-contains` only when the employee requests a store-name scope; omit it for the complete enterprise. The option accepts 1–20 trimmed, NFC-normalized nonblank fragments of at most 255 characters each and keeps a store when its name contains any fragment (case-sensitive). The same filter applies before local aggregation to business, dishes, and available store orders across their reporting and history windows. `全体门店` in a filtered report means the selected stores' combined total. Every partition extract selector and scoped coverage request carries the same service-side selection. Local name checks validate the service result; a scoped download containing an out-of-scope store is a contract failure, not a reason to silently drop its rows. Do not narrow it using `storeIds` inferred from coverage, which can omit stores without merchant IDs. Do not apply a one-off filter only to the rendered report or only to the current period. Data coverage decides which modules can be shown; it must never change the requested reporting period.

7. Check `releaseGate` before executing any generated extract. Business slices stay within a natural month; dishes and store-order slices contain at most seven inclusive days. Adjacent/overlapping reporting windows are merged before slicing, so current/previous/YoY/year-trend coverage does not duplicate downloads.

   For each extract, follow its `steps[]` through the employee's ordinary MCP session:
   - For `downloadMode: range`, execute the single `download_structured_partitions` selector call with dataset, enterprise, dates and optional store filters. For explicitly selected `downloadMode: bundle`, follow the start and resume instructions in **Optional bundle download mode** above. Save the complete successful local download envelope at `outputFile`.
   - Check MCP `isError`; failed downloads stop materialization and never imply empty data. A range extract never requires a server-side preparation request.

8. The current `dish_catalog` coverage envelope reports `rowCount` and `lastUpdatedAt` across the account’s authorized enterprises. Record it as coverage evidence. Reports for a selected enterprise omit catalog-based attribution because the catalog query has no enterprise selector. Both meeting reports still show authorized original-item sales with the selected enterprise and store scope. Continue running the generated enterprise-scoped partition jobs.

9. Stream the downloaded canonical CSV partitions into local aggregate job results:

   ```bash
   python3 scripts/load_partition_extract.py \
     --manifest runs/RUN_ID/query_manifest.json \
     --registry-response runs/RUN_ID/registry_response.json \
     --responses-dir runs/RUN_ID
   ```

   Read the dashboard procedure for checking unusual party sizes across all downloaded dates. Pass the reviewed private ledger with `--headcount-exclusions` when applicable. Store-day facts keep only sanitized counts and sums.

10. Run `python3 scripts/assemble_query_bundle.py` to assemble the bundle:

   ```bash
   python3 scripts/assemble_query_bundle.py \
     --manifest runs/RUN_ID/query_manifest.json \
     --responses-dir runs/RUN_ID \
     --output runs/RUN_ID/bundle.json
   ```

11. Generate the factual draft for the selected report type. Weekly and monthly reports use the same command. Keep the value of `REPORT_TYPE` selected in step 6 through verification:

   ```bash
   python3 scripts/run_meeting_report.py --report-type "$REPORT_TYPE" --bundle runs/RUN_ID/bundle.json --current-user runs/RUN_ID/current_user.json --output-dir runs/RUN_ID/facts --report runs/RUN_ID/report.html
   ```

   The existing `run_weekly_report.py` and `run_monthly_report.py` commands invoke the same runner. For `REPORT_TYPE=diagnosis`, generate the factual draft with:

   ```bash
   python3 scripts/run_business_report.py --bundle runs/RUN_ID/bundle.json --current-user runs/RUN_ID/current_user.json --output-dir runs/RUN_ID/facts --report runs/RUN_ID/report.html
   ```

   For weekly or monthly reports only, append `--company "展示标题公司名"` when the user explicitly wants a different company name in the rendered title. This is a nonblank presentation-only override: still require and validate `--current-user`, keep `organizationName` in report metadata, and never use the override for authorization, enterprise/data selection, query planning, jobs, or partitions. Diagnosis reports do not accept this override.

   **Weekly and monthly store-size groups.** When the user supplies 大店/小店 assignments, save a separate user-owned JSON file and pass `--store-groups /absolute/path/store-groups.json` to the weekly or monthly report runner (or the corresponding profiler). Its shape is `{"schemaVersion":1,"groups":{"大店":["完整门店名称"],"小店":["另一完整门店名称"]}}`. Resolve the supplied names to exact full names from fresh SMEDC coverage, checking ambiguous matches with the user. This configuration changes peer grouping and thresholds, never data selection or authorization. A store may appear only once; unknown labels, blank names, and duplicate assignments fail validation. Unlisted stores remain visible as 未分组; never guess size from revenue. Preserve the configuration with the run and reuse the user's saved settings for scheduled reports. Do not put real enterprise presets in this tenant-neutral skill. Review and compare stores within the supplied groups; group totals still require comparable-period store sets. Without a configuration, all stores remain 未分组.

12. Read [the operating advisory guide](references/business_advisory.zh.md) and the generated report, its summary, and the relevant complete fact tables. The existing fixed-text insights, store labels, and opportunity scenarios are navigation aids, not the agent's conclusions or verified causes. Use whole breakfast/lunch/dinner meal-period totals for advisory judgments, rather than one-hour slots. Read each store's usable meal, product, and stall facts and author all three baseline sections, including stable or positive patterns. Then select enterprise priorities from that complete review. Time-of-day commentary alone is insufficient. Compare across sections before selecting the important problems and opportunities; do not merely paraphrase charts or apply a new set of fixed thresholds.

13. For weekly and monthly reports, follow [the V4 dashboard and customer voice procedure](references/weekly-dashboard.md) to collect readable in-scope reviews and prepare the dashboard headline and review analysis. Use the same report type throughout planning, rendering, preparation, attachment and verification. When review evidence is available, pass the same `--review-facts` file to prepare, attach and verify.

   ```bash
   python3 scripts/attach_business_advisory.py prepare --report-type "$REPORT_TYPE" --facts-dir runs/RUN_ID/facts --output runs/RUN_ID/advisory.json
   ```

   The schema-v2 file contains a `store_reviews` skeleton and a verified `context.store_coverage` for every current-period store, plus empty enterprise findings. Fill each supported section with `observation`, `judgment`, `next_step`, and same-store numeric `evidence`; preserve the generated availability and context. Complete meal-period, dishes, and stalls independently—one combined menu paragraph does not substitute for both dish and stall analysis. Unavailable sections keep a short scope note and no invented advice. The agent must then author `findings` and any useful `management_questions` according to the guide, preserving the generated context. Write directly to the restaurant owner: lead with the business judgment, likely causes, and useful next action. Each finding needs verified numeric evidence, a cause hypothesis, and a concrete action with an owner role, scope, review time, primary metric, guardrail, and stop/adjust condition. Consider competing explanations and limitations internally; include them only when they change the owner's decision. `alternative` and `caveat` are optional. Express uncertainty naturally with “可能” or “优先核实”; omit defensive disclaimers and lists of unavailable data or unsupported conclusions. Select only supported modules; normally focus on 3–5 enterprise findings and at most three enterprise priority actions; these limits do not cap store baseline coverage. Do not pad sparse reports. An empty current period must have no store reviews or advisory findings. If no enterprise priority is justified, keep the completed store baselines and leave enterprise findings empty; do not invent a priority to fill the section.

14. Embed the agent-authored feedback in the factual HTML:

   ```bash
   python3 scripts/attach_business_advisory.py attach --report-type "$REPORT_TYPE" --facts-dir runs/RUN_ID/facts --advisory runs/RUN_ID/advisory.json --report runs/RUN_ID/report.html
   ```

   This helper checks exact current-store coverage, three sections per store, fact-backed availability, same-store section evidence, context, unchanged saved facts, cited cells, and enterprise action completeness; it does not generate advice or prove the interpretation. Correct validation errors before handoff. Do not change fact tables to make a recommendation pass. The HTML displays business-language evidence; file paths, row numbers, and the facts fingerprint remain in `advisory.json`. Reattaching replaces the previous feedback. Rerendering the factual report removes feedback, so attach again after any rerender; changed facts require a fresh envelope and reconsidered judgments.

15. For weekly and monthly reports, rerun step 14 with `verify` in place of `attach` to validate the saved HTML against the same inputs. Review the final report with the guide's owner-facing acceptance criteria. For every relevant check, confirm that its business value survived as a judgment or action, with an observable check and a next decision; a softer sentence or deleted “不能” is not enough. Recommendations must address the actual observed pattern and explain why the proposed action comes first. Verify every current-period store has all three baseline sections with specific judgments and next steps where facts exist. Verify whole-meal evidence, actual dish and stall discussion, the V4 dashboard and its separate detail pages for weekly and monthly reports (three-column collapsed store cards for diagnosis), and separate enterprise priorities. Stable stores need useful retention or monitoring decisions, not manufactured problems. Check calculations and units, distinguish accounting drivers from causes, and keep recommendations consistent across sections. Keep useful qualified explanations, turn decision-relevant unknowns into practical checks, and omit unrelated unavailable-data commentary. Inspect the HTML when visual tools are available to confirm the feedback is readable and original interactions still work. Ordinary handoff leads with the completed HTML and briefly names the priority action. Mention omitted business sections only when needed to explain the delivered scope. If advisory work remains unfinished, say so explicitly; do not describe the factual draft as a completed advisory report.

Every runner cleans launcher extracts in a `finally` block. For a shared bundle it releases that report in the persisted consumer ledger; only the last consumer deletes the shared directory. An unavailable or malformed shared ledger never falls back to unconditional deletion.

## Shared Plans and Failure Recovery

Merge plans before data access, giving each report a distinct optional `reportId` (otherwise deterministic IDs are assigned):

```bash
python3 scripts/partition_download_plan.py merge --plans runs/WEEK/query_manifest.json runs/MONTH/query_manifest.json --output runs/shared_download_index.json --reports-dir runs/shared_reports
```

The saved JSON index owns each unique extract and its consumer/release/download state. `reports` contains independently materializable query plans with `extractRefs` and `sharedDownload`; `--reports-dir` saves those plans as JSON files. Use a common responses directory for their shared extract `outputFile` paths and deterministic per-report aggregate/result subdirectories and preserve `sharedDownload` through bundle assembly. Scope identity includes dataset, enterprise, organization, date range, and normalized filters. Same-scope overlapping report windows are subdivided at common coverage boundaries into bounded batches, even when weekly and monthly boundaries differ. Verified successful local batches remain intact; only uncovered dates need a new download. Different enterprises, organizations or store filters never share. Sharing and date splits preserve the selected `downloadMode` and its generated steps; range plans remain range, and explicitly selected bundle plans remain bundle. Execute only extracts that are not already verified `succeeded`. Reuse a successful batch only while its saved full envelope and local files pass validation; keep its response at the shared `outputFile`. Local partition store/date identities are deduplicated to prevent double counting; conflicting versions fail.

Record each saved local download envelope in the index, including errors:

```bash
python3 scripts/partition_download_plan.py record-result --index runs/shared_download_index.json --extract-id EXTRACT_ID --response runs/SAVED_RESPONSE.json
```

For a timed-out or oversized failed batch, record failure first, then replace it deterministically with two nonoverlapping date halves:

```bash
python3 scripts/partition_download_plan.py split-failed --plan runs/shared_download_index.json --extract-id EXTRACT_ID --output runs/shared_download_index.json
```

The failed parent is removed from every consumer reference; an already planned matching child retains its state and combines consumers. Only replacement children participate in aggregation. Saved shared reports resolve the current index, so a failed parent cannot be counted. A one-day failure stops and requires a narrower employee-approved store scope. Never guess merchant IDs, silently exclude stores or treat failures as missing business data.

If a shared report stops before a runner can finalize it, release it explicitly:

```bash
python3 scripts/partition_download_plan.py release-report --index runs/shared_download_index.json --report-id REPORT_ID
```

Release is idempotent; the ledger persists after source CSV cleanup. Release and result-recording CLI updates serialize on a local ledger lock (POSIX flock or Windows byte-range locking). Plan merging/splitting must finish before concurrent consumers read or release that ledger.

## 企业全景驾驶舱 KPI History

Weekly and monthly reports show the same six KPI cards for the enterprise and every current-period store, with the current value followed by the relative year-over-year and period-over-period changes. Open any card to see the rolling year. The daily view has 365 calendar positions with prior-year month/day alignment. The weekly view has 52 seven-day windows ending on the requested current and YoY endpoints. The monthly view has 12 complete calendar months, paired with the same months one year earlier. The report type determines the default history grain. Each view supports selecting a date range and shows current bars alongside prior-year points and lines. Missing values retain their calendar position and break the line. An unmatched February 29 has an empty prior slot.

Business, table-turnover and authorized settled dine-in facts come from store-day aggregates. Weekly and monthly planners request the covered portion of the shared current/prior history for store orders. Review the [calculation and coverage rules](references/weekly-dashboard.md#六项指标与同比环比) before writing operating judgments. Older saved bundles retain any supported current values and available trend positions. Generate a new plan and report to acquire expanded histories.

## Partial Reports

Data gaps are normal. Always build the best available partial or empty report, including when every query returns no rows.

- Hide charts, tables, navigation items, or analysis modules with no supporting facts.
- Apply the same rule to advisory modules. Missing dish data does not prevent business advice; missing comparison data prevents claims about changes. Do not fill advisory sections with generic advice to make the report look complete.
- Explain omitted sections only when needed to understand the report's actual scope, using a short business-language note. Do not add a list of unavailable business data or conclusions that were never part of the report. Apply the owner-facing recommendation rules to every supported advisory finding in partial reports as well.
- Never expose coverage tables, source file names, document/import IDs, query job IDs, internal dataset names, transport error codes, or raw MCP errors in the report.
- Do not fabricate zeros, fill gaps from old workbooks, or describe missing optional dish/catalog modules as service failures.
- Preserve failed or missing saved row-query MCP payloads as `QUERY_RESPONSE_ERROR` or `QUERY_RESPONSE_MISSING` notices during bundle assembly. Partition download failures stop materialization and require recovery; they never yield successful empty aggregates.

## Provenance and Cleanup

Ordinary handoff should lead with the HTML report and its priority recommendation. Mention an omitted section only when needed to explain the delivered scope. Keep technical provenance in the run directory: current user, registry, coverage, manifest, aggregate query results, bundle, facts, summaries, agent-authored advisory, and report. Launcher partition CSVs are temporary source data, not durable evidence. Advisory attachment uses durable facts and never requires another partition download or changes extract cleanup.

If any step fails after download but before a bundle reaches a report runner, immediately run:

```bash
python3 scripts/load_partition_extract.py --manifest runs/RUN_ID/query_manifest.json --responses-dir runs/RUN_ID --cleanup-only
```

Do not delete durable evidence before the user has the report. Do not use broad recursive deletion commands for cleanup.
