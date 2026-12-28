# Three runbooks on WorkBuddy

The authoritative business definitions stay in the upstream workflow
references (`execution.md`, `runtime.md` and `review-execution-policy.md`); the WorkBuddy overlay copies of those references carry a priority
notice pointing here. When any upstream paragraph about browser choice, login
state, save dialogs, download waits or host tools conflicts with this adapter,
`HOST_MAP.md` and this file win. This file contains no tenant data: stores,
source accounts, recipients, brand facts and schedules are read from the frozen
central snapshot at run time.

## Common start (every invocation)

1. Host `automation_update` triggers one conversation. One trigger = one
   invocation; continuation turns of the same run are not new runs.
2. `python3 workbuddy/scripts/wb_state.py resume --root <runRoot>` verifies the
   hash chain of the local state. If an open run exists, keep its `runId`,
   window and binding. Only when the central status confirms no unfinished run
   may `init` open a new one.
3. Read current identity, frozen configuration, designated installation and
   permission card through native tools. Re-check the current business settings,
   control, assignment epoch and lease before any external write. Upgrade the
   official launcher and workflow package if the service reports incompatible versions.
4. Central `upload` / `download` / `review_sync` / `review_publish`
   actions go through the native claim/check/record sequence. A long stage
   renews the lease at each bounded step; an unknown result is never replayed.
5. Browser source reads use BrowserSkill and a single Agent Window session.
   Check daemon and extension connectivity from WorkBuddy, then verify the source
   account, group/brand, exact store names and date filters in the report.
   Choose the trigger before acting. For the confirmed business-report iframe,
   follow `workbuddy/references/browser-skill.md` §6 to dispatch once, confirm a
   new task or download, and validate the matching original file. On pages with
   supported geometry, a direct `bsk download <trigger> --out <path>` already
   clicks the control. If a source dependency is unavailable, mark the affected
   stage blocked, retain the remaining scope and report the run as partial.
6. Each stage saves verified evidence (exact filters, original files, hashes,
   readback) then updates progress with `save-progress`. Missing or partial
   scope stays pending; a blocked stage uses `mark-blocked`.
7. Close with `wb_state.py close --outcome ...` only after the central run is
   closed and read back. Workflow email is disabled even when a legacy
   snapshot, prompt or checkpoint requests it. Never inspect, authorize or
   call mail tools. Keep old addresses and receipts as history. Read only
   central action records for unresolved email and preserve their evidence.
   Do not resend, recreate a pending task, or treat it as a WeCom receipt.

## 1. Daily Meituan ingestion

Window: previous complete business day. Only the datasets enabled in
`snapshot.configuration.datasets`, each independently recoverable.

- `business` / `dishes` / `in_store_orders` / `takeaway_orders` /
  `combo_sales` / `delivery_ledger` map to the same source skills as upstream. Use `settled_only` for in-store orders. For takeaway, select valid orders across all platforms and statuses. Preserve the
  `全量数据` / `全量菜品` selections, full result
  exports, async export IDs, bounded waits and per-page reconciliation.
- For `combo_sales`, run the installed download skill’s workbook verifier with the frozen day and store scope. Report requested stores without rows separately.
- Verify exact columns, row counts, filter evidence, SHA-256 and original
  source store before upload. Never rewrite store names from a mapping.
- Upload only through the core skill's contract; only `published`/`applied`
  receipts permit confirmation and per-file cleanup. Receipt-ledger mappings
  (naturalKey / jobRef / actionId) are retained outside the cleanup set.
- Bind uploads to the claimed central action with `workflowAction`. Save the returned `jobRef`
  and check `query_jobs` in `import_receipt` mode. Use action mode after a lost response or receipt
  conflict. An applied receipt on the verified conflict link can be skipped.
  Preserve rejected upload receipts and record the terminal outcomes centrally.
- Zero-result is recorded as `observed_zero` with evidence; it is distinct from
  a missing source, a failed download or a missing column.

### Daily summary submission and recovery

Save one complete daily summary in the run directory. Keep one observation per
dataset, exact store and date, followed by all unresolved entries. A single
request supports 100 entries and 262144 bytes of UTF-8 JSON. Larger summaries
require the candidate launcher 0.37.0 and a service supporting both
`summaryBatch` and `summaryPage`. Check the installed capabilities after release.
On unsupported versions, retain the full summary and report the version gap.

1. Compute `summaryHash` as lowercase SHA-256 of the complete canonical JSON
   (recursively sorted object keys, original array order, compact JSON in UTF-8).
   Partition observations then unresolved entries by both limits. Keep the
   same phase, status and cleanup on each page. The full summary can use up to
   2048 pages and 32 MiB.
2. With the live run binding, use native `manage_workflow_run` and pass each
   page as `operation.summary`. Include `operation.summaryBatch` with
   `summaryHash`, zero-based `index`, `pageCount`, `totalItems` and `target`
   (`record_summary` for progress, `finish` for closure). Use `kind=record_summary`
   until the last page and `kind=target` on the last one. Check each intermediate
   acknowledgement against the run ID and all batch fields. Renew the lease as needed.
3. Verify the returned run, or read the same workflowId and runId with
   `get_workflow_status` after an interruption. When the run has `summaryPage`,
   start at offset zero and pass `summaryPage: {summaryHash, offset: nextOffset}`
   until nextOffset is null. Verify page order and identity, item total, full
   summary hash and actual closure before marking the run finished. For an
   unfinished run, resume with the saved unchanged summary and current binding.
   Identical prefix pages are idempotent. Stop on conflicts or unverified outcomes.

### Menu sources in the daily run

Use the installed workflow’s source mapping and recovery steps in `references/execution.md`
and the same `workflow.py execution-plan`, `menu-intent` and `menu-zero` as Codex. Keep a conflicting zero query open until the operator checks the actual scope and explicitly confirms replacement. Run them from the workflow
skill root. Fetch `get_workflow_status` with workflowId and runId before each weekly step.
Check the execution date in Asia/Shanghai, independently of the previous business day.
Only collect `due` or conclusively `failed` weekly scopes. Reconcile `pending` by action ID.
Do not start another schedule, assume Monday succeeded, or issue an additional group check per store.
Keep one original per store and day for item sales, two complete event days and a separate
exclusive-cutoff file for redemptions. Use the group account for headquarters and group cost cards. The separate weekly
`store_cost_cards` source uses the cost-card skill’s single-store mode. Verify the exact ERP
store, original filename, observation date and full SKU count. Use the partition receipt
for this source, keeping the group `cost_cards` row-import receipt separate.

Use the BrowserSkill procedures in the installed export skill, then run its verifier.
On WorkBuddy call the native SMEDC tools directly with the prepared intent and live lease binding.
The Codex adapter functions in the upstream reference describe the sequence only.
Keep the returned action/job IDs and minimal evidence in `wb_state.py` progress.
A group catalog is complete only after all batches and central confirmation. After checking
the original action, only a pending headquarters workbook may resume in place using the same
run, action, unchanged original and a fresh lease check. The service verifies prior batches.
For WorkBuddy readiness pass `host=workbuddy`, record the actual task ID, workspace reference,
RRULE, Asia/Shanghai timezone, state and verification time. Omit unavailable model fields.
An unresolved branch must not prevent other sources from continuing.

## 2. Meituan / Dianping review operations

Window: previous day + today. Read `executionPolicy` and the review skill's
scheduled-run reference before collecting.

- Generate the round `task.json` from the frozen snapshot; iterate the exact
  `sourceIdentityMappings` (account, POI, channel). Do not cross-expand by
  channel. Preserve existing replies, skip rating-only rows, keep the nine
  columns, exact time/score, source reply and feedbackId. Sync all collection stores and channels.
  Draft only for eligible rows when automatic replies are enabled and the
  store is on the reply whitelist. Never request approval for collection-only rows.
- `review_sync`: freeze the complete identity, payload and existingId; claim,
  then read back every page and compare full fields before recording.
- Follow the generated WeCom guide for independent review draft handoff and scheduled ingestion summaries.
  Retain the frozen workbook and the new-draft list. A failed or uncertain
  WeCom handoff must not trigger a fallback or block authorized publication.
- `review_publish`: require `publication.enabled`, a store on
  `publication.storeNames`, and a selected collection channel. Claim/check, publish,
  read back the real merchant reply, then record `provider_readback`. A
  `partialOverlap` only occupies the listed identities; never resend the batch.
- Archive/cleanup still requires the full seven-gate success check plus the
  central unresolved-action proof. Verify only applicable WeCom notifications.

## 3. Weekly business report

Window: previous natural week. Use the existing business-analysis chain in
order: `build_query_plan` → official range download → `load_partition_extract`
→ `assemble_query_bundle` → `run_weekly_report` → advisory prepare/attach/verify. When using reviews, pass the same `--review-facts` through all three advisory steps.

- Preserve the original launcher envelope, file names and manifest order for
  `workflow.py download-proof`. Range has no request ID. Bundle uses the
  `requestId` from its final response. For server WeCom delivery, each selected
  store needs seven days of query coverage and report-week partitions for
  both business and dishes.
- Pass exact full store names; apply exact-match filtering again after
  extraction. Similar long names must not enter the result. Groups come from
  the central `groups` field; each store belongs to one group only.
- Keep the existing association, quantity and tableware-fee rules. Keep data
  gaps, partial reads and failures distinct.
- Only a report that passes fact/advisory/HTML integrity checks may enter
  delivery. Respect the saved WeCom settings and retain the verified HTML.
- For `wecomDelivery.mode="server"` (the WeCom mode WorkBuddy supports), read
  the frozen snapshot and preserve its delivery mode on migration. Require
  at least workflow package 1.2.0 and launcher 0.34.0 for server reports,
  meeting the installed manifest's higher minimum when applicable,
  `capability.serverWecom === true`, and a report week starting on or after the
  configured Monday `effectiveFrom`. Do not look for a local WeCom CLI, Secret
  or recent conversations, and do not create `wecom` actions. After
  verify_final, read `get_workflow_status.runs[].wecomHandoff` for this run.
  Only when it is pending with no digest and the lease is valid, call the native `manage_workflow_run` with
  `{kind:"handoff_weekly", installationId, runId, assignmentEpoch, controlVersion, artifactHash, filePath}`
  where `filePath` is the absolute path of the retained final HTML. On a lost
  response, read the original run back before any retry; require a matching
  artifactHash and state accepted, confirmed, partial, unknown or blocked
  before finishing host duties. A partial server state is not a host
  failure and does not justify another run for the same window. The WorkBuddy
  copy of `references/wecom.md` has the details.
- For legacy `host` mode, WorkBuddy has no local WeCom CLI path: report that
  channel blocked and point to a verified Codex installation; do not install or
  invoke wecom-cli. Retain the final HTML locally, including when WeCom
  is disabled.

## Reporting

A normal successful run leaves a short result. Report precisely which stage
was blocked and why, which evidence files were retained, and the exact pending
scope. Never describe a local delivery as a sent
message, and never describe a local state file as a central receipt.

### 可选乐才

本包核实本机官方 launcher 不低于 0.40.0 后，在列表与详情的 query 及 get_workflow_status、record_workflow_action 的 get 请求顶层逐页传 lecaiAware:true。旧版或版本不明时省略，沿用原工作流。随乐才检查提交本次安装 version 作为 operation.expectedVersion，保留其他检查，冲突后重新核验。日结按 collect.py preflight 先查询再登记。只有整段收档标志且未全收档时，先拆查前六天和昨天，继续按日期和节点拆查。已登记范围不重导。缺行节点按日单独核对零值。原 intent 无回执或明确失败时，仅在服务许可后按原动作和同一文件恢复。unknown 只查证。

当 `readyForPartial:true` 且其他来源实做完成、读完原轮动作没有失败或未知时，用原生 manage_workflow_run.finish 提交 `{...plan.partialSummary, observations}`。保留本轮实际 observations、未决原因和 retained。按原 runId 读回 finishedAt、partial 和完整摘要后，用原工作目录运行 `python3 workbuddy/scripts/wb_state.py close --root <runRoot> --outcome partial`，保留清单与原件。未确认前不关本地状态、不重发。原窗口已结束时不重开，下一正常轮对新七日范围内延期店日复查。

手动“读取乐才门店”按工作流技能的 `references/lecai.md` 在本机 browser-skill 会话读取组织架构与日结树，再用原生工具提交候选目录。不要求启用乐才。只在同一每日轮有冻结的 lecaiWindow 时按 工作流技能的 `references/execution.md` 乐才执行规则 核对工作流包、服务能力、当前官方 launcher、乐才企业与实际下载证据。使用本机 browser-skill 的 Agent Window，先核对 bsk 能否取得原件，未通过目标宿主小样本验证时记为未就绪，继续原美团任务。运行同一 collect.py 和 workflow.py 校验脚本，写入只能走原生 MCP，按原 actionId 查询服务确认。旧任务与已有通知均不扩大范围。本地附人效的报告不进入企微交接。
