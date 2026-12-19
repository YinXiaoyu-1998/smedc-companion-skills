---
name: smedc-delivery-ledger
description: 向企业智脑（SMEDC）上传原始配送收货单、查询每日台账 PDF 的生成状态和 ZIP 下载，或管理关联的检疫照片。 Use for daily delivery ledger archives and receipt-linked certificates.
---

# SMEDC Delivery Ledger

Coordinate original receipt uploads, receipt-linked photos, and service-generated daily PDF archives
through the employee's authenticated `smedc` MCP session. Each PDF covers one exact store and
purchase date, including **all existing receipts and linked photos for that full day**. Its fixed
body is the service's eleven-column `food-purchase-ledger-cn-v2` statutory table; photos follow the
body by receipt ID. A requested month means the daily PDFs in that month, not a local monthly file.
No ledger rows means no empty PDF.

## Prerequisite And Pending Rollout

Use `smedc-mcp` for official installation, updates, repair, and browser login. Use the
approved exact pin from the current core Skill, with MCP entry `smedc`. The core Skill owns
the published and independently verified installation version; this companion keeps no separate pin.
If its local copy is stale, follow its official update procedure within the employee-authorized scope
before an authorized launcher upgrade. Never choose npm `latest` or change the pin from service metadata.
This archive workflow also requires service archive delivery enabled.

If the core Skill is missing, stop before ledger/photo access, identify
<https://github.com/YinXiaoyu-1998/smedc-mcp-skill>, and install only with employee authorization.
Never install another companion automatically. Before using the cutover workflow, verify the
approved launcher and matching service expose the required branches. Use
`download_ledger_pdf_bundle` for local files or an employee ZIP link. If archive delivery is
disabled, report the blocker. Original uploads and photo operations may proceed through their
approved tools when independently requested.
Read the core Skill's `references/ledger-pdf-tools.md` for strict inputs and error semantics.

## Boundaries

- Use MCP only; no direct HTTP, database, storage, service configuration, passwords, or tokens.
- Admin role is required for original/photo uploads. Preparing a download requires
  service-authorized access to the existing PDFs. Employee agents, including admins, cannot
  trigger PDF generation through MCP or another API; do not bypass these boundaries.
- Do not fabricate, edit, or substitute a ledger: no locally generated PDF/XLSX/CSV standing in
  for an official one, no dynamic row export to rebuild it, no appending to monthly files, and no
  retired exporter scripts. Use the PDFs extracted by the launcher. No
  OCR, photo conversion/classification, authenticity judgment, business analysis, or sibling
  runtime imports.
- Do not overwrite or edit existing receipts. `RECEIPT_ID_CONFLICT` stays a conflict; explain it
  without changing receipt IDs, reshaping input, deleting old data, or treating it as an update.
- Raw `delivery_ledger` detail, aggregates, source coverage and original CSV/XLSX signing are
  disabled for all roles. Use the `query_jobs` `import_receipt` branch to confirm your upload and
  `describe_ledger_pdf_coverage` for authorized PDF readiness; do not query raw ledger coverage
  or try old aggregate selectors. Other datasets are unaffected.
- Ordinary supplier-catalog updates do not trigger historical PDF refresh. Internal operator
  regeneration uses the then-current catalog; employee agents must not request historical refresh.

## Shelf-life changes

Use the core Skill's shelf-life catalog workflow for `query_shelf_life_catalog` (all active
employees) and `upload_shelf_life_catalog` (admin only). Confirm the matching tools and service
before use. Administrators can also edit or delete entries in 供应链 → 保质期管理.
Changes update matching active rows for today in Shanghai and the preceding 29 purchase dates.
Deletion clears those values. The service queues only affected daily PDFs automatically.
A successful catalog update confirms the changes and queue counts. Check authorized coverage
before claiming an updated PDF is ready. Original receipts and earlier dates remain unchanged.

## Upload, Refresh And Download

1. Confirm the authenticated session and current admin role before reading files for upload.
   Check that the connected host's `upload_structured_dataset` input contract supports
   `delivery_ledger`. `list_structured_datasets` lists readable datasets, not upload permissions:
   the ledger's absence there is expected and must not block an authorized upload. If the upload
   tool/contract is absent or the backend denies the request, report that actual blocker.
   Send each original complete receipt CSV/XLSX using `upload_structured_dataset` with
   `dataset: "delivery_ledger"`, `enterpriseName`, file,
   stable `idempotencyKey`, and only an explicit user-specified `confidentialityLevel` (otherwise
   omit it). Prefer path upload. Do not send date bounds or snapshotDate, normalize receipt data,
   or convert photos into a table.
2. Keep the returned `jobRef` and call `query_jobs({query: {mode: "import_receipt", jobRef}})`
   until `importBatch.status=applied`. Treat acceptance and other pending states as processing. An applied
   import returns `affectedLedgerPartitions` (also in its applied `importBatch`); collect those
   server facts only after actual application. Replays may return the same facts; deduplicate them.
3. For user-requested photo changes, upload each JPG/JPEG/PNG with
   `upload_quarantine_certificate`, one `receiptId`, stable `idempotencyKey`, and only explicit
   classification. Photos do not require an existing receipt. Query with
   `query_quarantine_certificates` using 1–100 explicit `receiptIds`. Archive one visible photo
   with `archive_quarantine_certificates` and `sourceDocumentId`; archive by `receiptId` only for
   an admin's explicit bulk request. After successful synchronous photo upload/archive, collect
   top-level `affectedLedgerPartitions`; archive also returns `archivedCount`. Do not invent dates
   for a photo with no affected ledger. Eligible photo originals use
   `get_source_document_download_url`; return its link without fetching the bytes.
4. After every requested import is actually `applied` and requested photo changes have succeeded,
   confirm the data upload. Use visible `affectedLedgerPartitions` only to summarize the exact
   affected stores/dates; deduplicate them without guessing hidden dates or broadening the scope.
   Do not submit a generation request. The service automatically updates the affected daily PDFs.
   Explain that upload completion does not mean PDF completion. A suitable user-facing reply is:
   “系统会自动更新台账，完成后即可下载；是否就绪以查询结果为准。”
   Keep internal scheduling details out of user-facing replies. Do not infer a fixed run time or
   promise completion within 24 hours; give a completion window only if the service explicitly
   provides one. The ZIP retention period is not an update deadline.
5. For a user-requested download, call `describe_ledger_pdf_coverage` and paginate visible facts
   (200 per page). If a partition is pending, missing, or stale, report that its latest PDF awaits
   automatic updates. Do not claim an old PDF contains new receipts/photos or repeatedly prepare
   ZIPs to force rendering. Recheck coverage when the user returns; do not keep an agent
   polling overnight or set up reminders unless the user asks.
6. Call `download_ledger_pdf_bundle` with `mode: "range"`, the exact `storeNames` and date
   selection, and a stable `idempotencyKey`. Choose `delivery: "local"` for local files or
   `delivery: "link"` for an employee ZIP link. The range call packages existing ready PDFs.
7. For `queued` or `running`, retain `requestId` and follow `retryAfterSeconds`. For a progress
   check, send `{mode: "status", requestId}`. To continue delivery, send
   `{mode: "resume", requestId, delivery}`. Inspect the authorized partition outcomes before
   claiming success.
8. Deliver the verified files identified by `localDirectory`, `fileCount` and relative paths, or
   give the employee the returned `downloadUrl`, expiry and scope. The employee opens the link.
   Do not fetch or extract the ZIP from that link. The link lasts up to **15 minutes** and the ZIP
   is retained **24 hours**. Resume with `delivery: "link"` for a fresh signature. If the ZIP
   expired, start a new range request with a new key.

Automatic PDF updates are the normal workflow after uploads and photo changes.
Internal operator CLI backfill/recovery belongs to service operations, not this employee Skill.

## Scope And Failure Handling

Dates must be real `YYYY-MM-DD` calendar dates (years 1000–9999). Choose exactly one of explicit
`dates` or inclusive `startDate`/`endDate`; ranges must be ordered. Each call accepts at most
**50 stores**, **366 dates**, and **5,000 actual partitions** enforced by the server. Use bounded
chunks when necessary, preserving each store's actual date set; do not broaden scope to fill a
limit. Only coverage may omit stores. Coverage cursors are opaque continuations used with the same scope. Inputs are flat strict objects; do not send organization IDs, force/renderer flags,
local paths, binary data, or base64 to PDF tools. Reuse a key only for the same operation/scope;
changed scope or new preparation after terminal failure needs a new key.

- `partial_failed`: report the exact visible successful and failed scopes from the returned
  partitions. Recheck coverage before starting a new range request with a new key.
- `failed` or `expired`: report the safe error and affected visible scope.
- `superseded` partition: report that the request was replaced; recheck current coverage before
  preparing another ZIP. Never count it as success, guess another request ID, or trigger generation.
- `empty` partition: no ledger PDF exists for that day; do not generate an empty document.
- `unavailable`, forbidden, or missing: report the safe result. Current permission to every ledger,
  supplier, and certificate source is required on coverage, status, prepare, and each fresh URL.
  Earlier access grants no permission now. Do not infer hidden counts/source IDs or drop photos to
  get a less restricted PDF.
- `LEDGER_PDF_NOT_READY`: explain that the latest PDF awaits an automatic update.
  Preparation/download never causes rendering; retry only after readiness is established.
- `LEDGER_PDF_BUNDLE_STALE`: the old prepared bundle cannot be reused. Recheck coverage and wait
  for automatic updates if needed, then prepare with a new key and obtain a fresh URL.
- `LEDGER_PDF_NOT_ENABLED`: stop the PDF workflow and report pending rollout;
  `LEDGER_DETAIL_DISABLED` does not authorize a local detail/export workaround.

Preserve upload idempotency: original uploads reuse a key only for identical bytes/metadata;
photos only for identical bytes, receipt ID, and classification. Map “对账单编号”, “单据号”, and
“收货单号” to `receiptId`; do not change that public field name.
