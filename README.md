# SMEDC Companion Skills

Independently installable workflows for SMEDC (Small and Medium Enterprises Data Center).
Each `skills/<name>/` subtree owns its guidance, references, scripts, configuration and tests.
[中文说明](README.zh.md).

## Skills

| Skill | Purpose and prerequisites |
| --- | --- |
| [smedc-workflows](skills/smedc-workflows/SKILL.md) | [Read visible Lecai stores](skills/smedc-workflows/references/lecai.md) before enabling attendance. Independently select daily ingestion, review operations or the weekly enterprise cockpit; versioned Codex and WeCom adapters, readiness, bounded migration and recovery. Requires compatible released service/launcher; installation does not enable tasks. |
| [smedc-business-analysis](skills/smedc-business-analysis/SKILL.md) | Operating diagnosis and the weekly or monthly Enterprise Cockpit in offline HTML from authorized SMEDC data; requires the core Skill and an authenticated session. |
| [smedc-delivery-ledger](skills/smedc-delivery-ledger/SKILL.md) | Original receipt uploads, linked quarantine photos and service-generated daily PDF/ZIP delivery; requires the core Skill and enabled archive delivery. No local ledger generation. |
| [smedc-inspection](skills/smedc-inspection/SKILL.md) | Read and fill authorized inspection sheets, attach photos, and create active or draft templates. Check the tools required for the requested action and the current store or template permission. |
| [smedc-profit-statements](skills/smedc-profit-statements/SKILL.md) | Prepare local XLS/XLSX monthly statements, submit approved metrics by store UUID and verify persisted data. Requires compatible core, service and financial grants. |
| [smedc-restaurant-pos-cleaning](skills/smedc-restaurant-pos-cleaning/SKILL.md) | Prepare one store’s menu facts from selected POS files or authorized SMEDC downloads. Export Excel for standalone data preparation. |
| [smedc-menu-profit-diagnosis-sop](skills/smedc-menu-profit-diagnosis-sop/SKILL.md) | Diagnose revenue, gross profit, ordering patterns and price bands by product and section. |
| [smedc-yishuai-jiujiang-design](skills/smedc-yishuai-jiujiang-design/SKILL.md) | Compare lead dishes and supporting lineups, order overlap, party sizes and daily volume targets. |
| [smedc-menu-sku-slimming](skills/smedc-menu-sku-slimming/SKILL.md) | Review menu size, slow sellers, protected items, substitutes and a static removal scenario. |
| [smedc-menu-quarterly-refresh](skills/smedc-menu-quarterly-refresh/SKILL.md) | Plan a quarterly menu refresh with replacement slots, tasting, pricing, sourcing, capacity and sign-off checks. |
| [smedc-download-lecai-attendance](skills/smedc-download-lecai-attendance/SKILL.md) | Download and verify Lecai attendance, hourly loans and department reports locally. Optional in daily ingestion. |
| [smedc-download-meituan-business-data](skills/smedc-download-meituan-business-data/SKILL.md) | Export original business XLSX files. |
| [smedc-download-meituan-dish-sales](skills/smedc-download-meituan-dish-sales/SKILL.md) | Export original dish-sales XLSX files. |
| [smedc-download-meituan-combo-sales](skills/smedc-download-meituan-combo-sales/SKILL.md) | Export and verify original single-day combo item sales XLSX files. |
| [smedc-download-meituan-item-sales](skills/smedc-download-meituan-item-sales/SKILL.md) | Export all item sales and returns per store and business day. |
| [smedc-download-meituan-coupon-redemptions](skills/smedc-download-meituan-coupon-redemptions/SKILL.md) | Export redemptions and reversals by cashier store and event time. |
| [smedc-download-meituan-store-dish-catalog](skills/smedc-download-meituan-store-dish-catalog/SKILL.md) | Export each store’s complete dish and combo sheets. |
| [smedc-download-meituan-dish-catalog](skills/smedc-download-meituan-dish-catalog/SKILL.md) | Export the headquarters dish and combo workbook. |
| [smedc-download-meituan-cost-cards](skills/smedc-download-meituan-cost-cards/SKILL.md) | Export group cost cards or separately selected store cost cards. Verify the store filename and SKU count. |
| [smedc-download-meituan-delivery-ledger](skills/smedc-download-meituan-delivery-ledger/SKILL.md) | Export receipt ZIP batches and validate one original XLSX per receipt. |
| [smedc-meituan-order-details-download](skills/smedc-meituan-order-details-download/SKILL.md) | Export original in-store order XLSX files by date basis, store and order status; supports asynchronous downloads and time-range splitting. |
| [smedc-meituan-takeout-order-details-download](skills/smedc-meituan-takeout-order-details-download/SKILL.md) | Export original platform takeout order XLSX files by date basis, store and order filters; supports direct and asynchronous downloads. |
| [smedc-reply-meituan-reviews](skills/smedc-reply-meituan-reviews/SKILL.md) | Collect reviews into a nine-column workbook, preserve existing replies, draft unanswered written reviews and publish only explicitly approved drafts. Requires this repository's customized reply writer. |
| [smedc-review-responder](skills/smedc-review-responder/SKILL.md) | Customized Chinese restaurant-owner reply writing; original attribution is retained in the Skill. |

Meituan-only workflows require browser capabilities and a user-completed Meituan login, not an
SMEDC account. SMEDC structured-data uploads additionally require an explicit upload request, the
core Skill and an authenticated admin. Inspection photo uploads require current store fill
permission. Browser selection, export handling and reply approval rules live in the linked Skills,
not in a second copy here.

Ask your agent to “Upgrade SMEDC” to refresh all official companion Skills already installed on this computer.

## Local menu analysis

Install `smedc-restaurant-pos-cleaning` for data preparation. For one report add just the corresponding report skill from the table. Use complete subtrees from one revision, including local assets. Verify the effective discovery path and provenance before updating a same-named installation. Preserve any local customization. [WorkBuddy menu installation](workbuddy/INSTALL.md#本地菜单分析) uses the same five IDs.

Check Python 3.11+ and [the spreadsheet prerequisites](skills/smedc-restaurant-pos-cleaning/requirements.txt). Use the local Excel or CSV files the user specifies. Reading SMEDC data requires the official core skill, a released launcher supporting menu evidence and current store and category permissions. Recheck permissions, scope and versions before reusing this session’s facts across reports. Missing costs and unanswered business questions limit the conclusions.

Run each public command from its own skill directory. Substitute absolute paths in a private workspace. Add `--excel` to the first command for standalone Excel delivery and optionally pass `--answers ANSWERS.json` to the selected report.

```sh
python3 scripts/prepare.py --config CONFIG.json --output NEW_DIR
python3 scripts/build_report.py --facts NEW_DIR/facts.json --output REPORT.html
```

Each report produces one offline HTML file. Deliver only the requested output locally. Goals, protected items and cost simulation choices apply to this analysis only.

## Shared workflows and enterprise settings

Distributed skills carry no tenant names, store rosters, source accounts, recipient addresses,
publication whitelists or tenant schedules. Standalone skills use the current request and observed
source scope; `smedc-workflows` supplies confirmed enterprise settings to the selected skills.
Fresh schedules require user confirmation; migration preserves actual host readback without a
package-wide default. macOS Codex, WeCom, Asia/Shanghai and Meituan report formats are supported
product capabilities. The Chinese restaurant voice is a reusable default; brand facts, tone and
publication authorization come from the caller. Synthetic identities and historical schedules in
tests are regression fixtures, never installation inputs.

## Version Ownership

The [official core Skill](https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/SKILL.md)
owns the approved exact launcher installation pin and update/login procedure. Companions use that
pin with MCP entry `smedc`; they do not select npm `latest`, override it from service metadata, or
maintain independent installation versions. Package publication, service rollout and tenant
configuration are separate checks.

Skill revisions are identified by the source Git commit and subtree, not the launcher version.
Updating this repository does not update the core Skill, launcher or installed local copies.
Missing prerequisites stop data access; install or upgrade only within the user's authorized scope.

## Installation And Updates

Use `~/.agents/skills` (Windows: `%USERPROFILE%\.agents\skills`). The following are **first-install
examples only**; run only the commands for requested skills. All target skill directories must be
absent. Use fresh checkout paths if the temporary directories already exist.

For SMEDC access, install only the core subtree:

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/YinXiaoyu-1998/smedc-mcp-skill.git /tmp/smedc-mcp-skill
cp -R /tmp/smedc-mcp-skill/skills/smedc-mcp ~/.agents/skills/smedc-mcp
```

Clone the companion repository once, then copy only requested subtrees:

```bash
git clone https://github.com/YinXiaoyu-1998/smedc-companion-skills.git /tmp/smedc-companion-skills
cp -R /tmp/smedc-companion-skills/skills/smedc-workflows ~/.agents/skills/smedc-workflows
cp -R /tmp/smedc-companion-skills/skills/smedc-business-analysis ~/.agents/skills/smedc-business-analysis
cp -R /tmp/smedc-companion-skills/skills/smedc-delivery-ledger ~/.agents/skills/smedc-delivery-ledger
cp -R /tmp/smedc-companion-skills/skills/smedc-inspection ~/.agents/skills/smedc-inspection
cp -R /tmp/smedc-companion-skills/skills/smedc-profit-statements ~/.agents/skills/smedc-profit-statements
cp -R /tmp/smedc-companion-skills/skills/smedc-restaurant-pos-cleaning ~/.agents/skills/smedc-restaurant-pos-cleaning
cp -R /tmp/smedc-companion-skills/skills/smedc-menu-profit-diagnosis-sop ~/.agents/skills/smedc-menu-profit-diagnosis-sop
cp -R /tmp/smedc-companion-skills/skills/smedc-yishuai-jiujiang-design ~/.agents/skills/smedc-yishuai-jiujiang-design
cp -R /tmp/smedc-companion-skills/skills/smedc-menu-sku-slimming ~/.agents/skills/smedc-menu-sku-slimming
cp -R /tmp/smedc-companion-skills/skills/smedc-menu-quarterly-refresh ~/.agents/skills/smedc-menu-quarterly-refresh
cp -R /tmp/smedc-companion-skills/skills/smedc-download-lecai-attendance ~/.agents/skills/smedc-download-lecai-attendance
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-business-data ~/.agents/skills/smedc-download-meituan-business-data
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-dish-sales ~/.agents/skills/smedc-download-meituan-dish-sales
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-combo-sales ~/.agents/skills/smedc-download-meituan-combo-sales
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-item-sales ~/.agents/skills/smedc-download-meituan-item-sales
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-coupon-redemptions ~/.agents/skills/smedc-download-meituan-coupon-redemptions
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-store-dish-catalog ~/.agents/skills/smedc-download-meituan-store-dish-catalog
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-dish-catalog ~/.agents/skills/smedc-download-meituan-dish-catalog
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-cost-cards ~/.agents/skills/smedc-download-meituan-cost-cards
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-delivery-ledger ~/.agents/skills/smedc-download-meituan-delivery-ledger
cp -R /tmp/smedc-companion-skills/skills/smedc-meituan-order-details-download ~/.agents/skills/smedc-meituan-order-details-download
cp -R /tmp/smedc-companion-skills/skills/smedc-meituan-takeout-order-details-download ~/.agents/skills/smedc-meituan-takeout-order-details-download
cp -R /tmp/smedc-companion-skills/skills/smedc-review-responder ~/.agents/skills/smedc-review-responder
cp -R /tmp/smedc-companion-skills/skills/smedc-reply-meituan-reviews ~/.agents/skills/smedc-reply-meituan-reviews
```

For an existing installation, fetch the default branch and record its commit; compare the complete
requested subtree with the installed copy and preserve local customizations. Stage and validate the
replacement, keep recovery copies outside all Skill discovery roots, then replace the complete
subtree. Do not overlay it, leave obsolete files, or create backup Skills inside the discovery root.
Verify file contents and the host's loaded copy before removing recovery copies and reporting
success. Report pending host reloads. Install no unrequested companions or dependencies silently.
The core Skill has its own [replacement procedure](https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/references/update-skill.md).

### Refresh installed companions during a general upgrade

1. Fetch the default branch of [the official companion repository](https://github.com/YinXiaoyu-1998/smedc-companion-skills) into a temporary checkout and record its exact commit. Use this revision for all companion copies and any existing scheduled workflows in the same upgrade.
2. Inventory the current user's effective companion copies in the hosts' actual discovery roots. Match each installed Skill ID and complete subtree to the official checkout and verify its provenance using its installed source record or a known official revision. Exclude source checkouts, backups, uninstalled Skills and unrelated Skills. Report ambiguous origins or conflicting local changes and continue with the verified copies. Refresh host-managed copies through their supported update mechanism. Resolve path aliases to avoid updating a physical directory twice.
   For verified pre-rename companions without a `smedc-` prefix, prepend it to the old ID to find the new source subtree. If both names exist, reconcile them before making changes. After active work finishes, back up the old directory outside discovery and install the complete new subtree under its new ID. Verify host loading and update references. Keep scheduled task identities and follow the task upgrade procedure below for their dependencies. Use `refresh-installed` only for IDs already present under their current names.
3. Finish or reconcile any active work that needs the old files. Update verified scheduled tasks and their selected dependencies through the [task upgrade procedure](skills/smedc-workflows/references/installation.md#升级本机定时任务). Refresh the remaining installed companions per target discovery root with the official checkout's `python3 skills/smedc-workflows/scripts/workflow.py refresh-installed --input <request.json>`. Use the platform's equivalent Python 3.11+ invocation if needed. If Python is unavailable, apply the same verified whole-directory replacement and readback through the host's supported Skill update mechanism.
4. Supply `sourceRevision` (the recorded Git SHA), `sourceSkillsRoot` (the checkout's absolute `skills/` directory), `destinationRoot` (the absolute physical discovery root), `installedSkillIds` (the verified names already present there) and a private absolute `recoveryRoot` outside all discovery roots. For WorkBuddy, run the [WorkBuddy installer and verifier](workbuddy/INSTALL.md) from that revision with `--root` pointing to an empty private staging directory outside discovery. Use the default profile for browser workflows and `--menu <id>` for each selected menu entry. The menu profile stages complete source directories directly. The browser profile also includes host overlays, adapter scripts and manifests. For each installed source-only dependency, stage its complete `skills/<id>/` subtree from the same checkout alongside them. Use the staged directory as `sourceSkillsRoot` and continue running the refresh helper from the official checkout.
5. Run with `planOnly: true` to obtain `toReplace` and `currentSkillHashes`. Compare each changed installed tree with its known official source to preserve local customizations. For verified copies covered by the upgrade request, supply their observed hashes in `expectedInstalledHashes` and run without `planOnly`. The command rejects missing targets and verifies complete replacements. It does not write task installation locks. If a multi-Skill refresh stops partway, rerun the preview to reconcile the actual installed trees and retained recovery copies before retrying.
6. Verify the installed bytes and loaded path for each updated or already-current copy in its host. Record revision, loaded paths, and any blocked or pending reload. Keep recovery copies outside discovery until reload succeeds.

## Menu ingestion

Workflow 1.5.0 supports standalone Goals and current-chat execution, including Persistent mode. With service capability 1.4.0 or later, the Codex [daily task](skills/smedc-workflows/references/invocation.md#每日定时逐轮追赶) resumes unfinished work and follows the central plan for yesterday and missing days. If recovery repeatedly stalls, it retains the evidence and gaps and prioritizes yesterday. Update the existing task prompt and installation lock on the assigned computer.

The workflow uses LeCai service capability 1.3.2 or later and the approved launcher (0.40.0 or newer) against the manifest.
Enable new datasets explicitly in the [existing daily workflow](skills/smedc-workflows/references/execution.md).
Standalone exports only download and verify files. Run `python3 tests/menu_fixture.py OUTPUT_DIR`
in a fresh temporary directory to build the S0 originals and checksum manifest, then run
`python3 -m unittest discover -s tests -p test_menu_exports.py -v` to replay synthetic exports
in isolated installations. Keep the five standalone copies of scripts/workbook.py identical.

For independent batch checks of item sales, coupon events and store menus, set top-level
`menuSourceVersion: 2` and use `startDate`/`endDate` instead of `date`, for up to 31 consecutive
complete days, 10,000 store-days and 1–1000 unique stores. `store_dish_catalog` is limited to its
observation day. V1 scheduled workflows and single-store single-day evidence are unchanged. V2
excludes cost cards, partial redemption windows and workflow bindings. A successful summary's
`menuSource` is upload-ready and needs launcher 0.33.0 or newer with a compatible server. See the bulk
section in each Skill.

## Development

```bash
python3 -m pip install -r skills/smedc-business-analysis/requirements-dev.txt -r skills/smedc-reply-meituan-reviews/requirements-dev.txt -r skills/smedc-workflows/requirements-dev.txt
python3 -m pip install -r skills/smedc-profit-statements/requirements.txt
python3 scripts/validate_all_skills.py
```

Focused checks:

```bash
python3 -m unittest discover -s skills/smedc-business-analysis/tests -v
python3 -m unittest discover -s skills/smedc-delivery-ledger/tests -v
python3 -m unittest discover -s tests -p test_menu_installation.py -v
```

Delivery-ledger tests use the Python standard library; business-analysis metadata tests also use
PyYAML. Runtime instructions and data-cleanup requirements belong to each Skill. Keep temporary
reports, downloaded data and execution transcripts outside this repository.

## WorkBuddy host support

For menu analysis on existing attachments, follow the [local menu instructions](workbuddy/INSTALL.md#本地菜单分析). Browser setup below applies to web collection.

WorkBuddy uses BrowserSkill (`bsk` and the Chrome extension) for browser
collection. The companion skills are generated from the same `skills/` sources
and installed into the WorkBuddy discovery directory.

Follow the [getting-started guide](workbuddy/GETTING_STARTED.md) to configure the
official SMEDC launcher and connect BrowserSkill. Run
`python3 workbuddy/scripts/preflight.py` to check local prerequisites and the
installed files. The [browser guide](workbuddy/references/browser-skill.md)
covers the Meituan report iframe export and local download verification.

The official core Skill owns the dedicated SMEDC Node runtime, approved launcher
configuration and login flow, so WorkBuddy base access does not require a system
Node.js or npm. Workbooks and documents in selected workflows still use the
host-provided Node.js and libraries; never substitute the SMEDC dedicated Node or
add it to PATH. The companion preflight is read-only and local: it verifies the
user-level installed core Skill source before running that Skill's local
`preflight` and `config` bootstrap operations, never installs, uses the network
or reads credentials, and reports that core verification is required otherwise.
It does not copy launcher versions or manage the OS keychain. WorkBuddy
user-level vs project-level effective configuration, the host's first-use trust
prompt, macOS keychain authorization and actual `mcp__smedc__*` tool calls are
separate checks.

WorkBuddy uses native MCP calls for central workflow operations and a local
state file for continuation. Workflow email is disabled. Keep the local artifacts and follow the saved WeCom settings.
Schedule specifications are generated as PAUSED for employee confirmation.
A manual business-report download has been verified. Scheduled triggering
still needs acceptance testing. See the [capability map](workbuddy/HOST_MAP.md).
