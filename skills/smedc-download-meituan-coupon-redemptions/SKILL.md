---
name: smedc-download-meituan-coupon-redemptions
description: 企业智脑（SMEDC）美团团购核销明细下载。按收银门店和核销时间导出全平台消费与撤销，区分完整自然日和当日跨夜尾段，支持一次导出多店原件、独立手动批量补采或每日入库的 coupon_redemptions 采集步骤。
---

# 美团团购核销明细下载

## 确定本次范围

从用户请求或冻结任务确认账号、企业、集团／品牌、门店全名、核销自然日。按北京时间解析相对日期，续跑保留原范围。先核对已给条件和页面身份。手动任务只问仍有歧义的范围，自动任务有冲突时保留该来源待核实。只读下载，不隐含上传或授权变更。优先用指定目录，默认存到 Downloads 的独立目录，任务用本轮 temporary。不要覆盖同名文件或改写原件。

用户明确要求手动补采多店或历史区间时，先读[批量补采](#独立手动批量补采)，按下文 v2 选择范围。定时任务和原单店单日流程继续用 v1，保持原安装、计划和动作绑定。

## 浏览器选择

优先用 Codex 内置浏览器打开 [美团管家](https://pos.meituan.com/web/operation/main#/)。用户指定本机浏览器或内置浏览器缺少必需能力时，先说明原因再用具备该能力的本机浏览器。登录与验证码由用户在页面完成，不读取 Cookie。自动运行未登录时只暂停此来源并报告。

## 查询条件

进入报表中心 → 收款报表 → 团购核销明细（新），也可打开[核销明细](https://pos.meituan.com/web/report/dpaas-report-groupVerify#/rms-report/dpaas-report-groupVerify/test.hexiaominxi.hexiaominxi_pc)。核对收银门店全名，平台展示名不能替代。平台、券类型、项目选全部，操作包含消费和撤销。取核销／撤销时间，不切到营业日期。

按上海时间处理自然日范围。完整日从零点到次日零点前，页面闭区间设 00:00:00 至 23:59:59。当天部分窗口从零点到本次冻结的 observedAt 前一秒（如 06:00:00 截止则选 05:59:59），按秒回读；零点或精度不支持时保留待查。旧任务重用原截止时刻。核对 28 列，保留多券、多次撤销和未归属事件。券码、操作人及明细均不输出。

核对原件条件行。未知字段、重复选择、范围收窄或条件与页面不一致时停止该份，不改写原件。

## 导出并恢复

1. 查询前和刷新后分别读回账号、集团、门店及全部筛选，核对全量行数，勿取当前页或修改常用方案。超限时先缩短日期范围，再按门店分批，核对交界和并集。最小范围仍超限则保留缺口，禁止拼接改写。
2. 核对全量结果后只触发一次。直接下载与下载清单同时出现时仅采用本次同一导出。异步按报表、任务 ID、申请时间、范围和完成状态定位。每次短等后复查，三次仍未完成则记录任务待续。恢复先查原任务及下载，结果未知不得重发，不能按同名或最新文件猜测。
3. v1 单店单日确认零条时保留真实筛选和零条证据，填 `emptyResult:true` 与 `rowCount:0`，省略 export 和文件参数，仅返回 observed_zero。缺店、超时、权限不足不能记零。

## 下载捕获与保存

按使用中浏览器的工具说明在点击前注册捕获。若转入下载清单，在点击已完成行的下载按钮前再次注册捕获。核对实际下载条目和落地路径，原生保存对话框仅在发起下载的浏览器内处理。

## 本地校验

用 Python 3.11+ 和本目录 requirements.txt。由代理把实际读回写到私有 evidence.json，勿把整页、凭据或明细写进摘要。

- 以下按 v1 填写，批量范围的差异见后文。`expected` 为冻结范围对象，包含 `dataset` 值 `coupon_redemptions`、`filters` 值 `all_coupon_events`、`accountRef`、`group`、`storeNames`（单个选中门店全名组成的数组）和 `date`（YYYY-MM-DD，核销自然日）。另加布尔字段 `partial`，仅当天尾段为 true。仅在上述全部筛选逐项相符时使用该 filters 值。另存筛选读回依据。
- `before` 和 `after` 按同一字段记录查询前后实际范围。另填 `rowCount` 和 `observedAt`，时刻统一 YYYY-MM-DDTHH:mm:ss+08:00。
- `export` 含 `scope`（实际导出范围，同 expected 的结构）、`status`（完成为 complete）、`mode`（direct 或 async）、`requestedAt`、`downloadedAt`。异步另填申请返回的 `taskId`、清单行的 `downloadTaskId` 和 `taskRequestedAt`。时间或身份无法核对时停止。

运行 `python3 scripts/verify.py --evidence evidence.json FILE.xlsx`。退出 0 后将 JSON 和 SHA-256 留作本地核验，交付文件入口、范围和行数。分开写已核验完整日和当天实际截止时刻，消费与撤销均计入记录数。校验失败保留原件，说明不符的条件和需重查的范围。正式入库时由已授权任务按逐文件最终回执核对后清理。

## 独立手动批量补采

按核销或撤销自然日，每月一次勾选该批全部门店。逐一核实正式店名，不用集团“全部”代替指定名单。每份选择连续 1–31 个完整日，含首尾，末日早于上海观测日。店数乘天数不超过 10,000。首日 00:00:00 至末日 23:59:59，保留 `partial: false`。当天临时段只走 v1。

证据文件顶层写 `menuSourceVersion: 2`。在 `expected`、`before`、`after`、`export.scope` 中用 `startDate` 和 `endDate`（YYYY-MM-DD）代替 `date`，`storeNames` 为 1–1,000 个不重复的门店全名。其余采集证据和校验命令同上。每份记录页面全量 `rowCount`，不填 `emptyResult`。原件条件行的“已选N个”或全名列表须匹配。每个声明门店至少有一条明细，重复行保留，合计行除外。保存 `storeDayRows` 与 `missingStoreDays` 逐店日核对。缺失组合须复查，不能推断零条。整店无明细时单独核实该店，再从平台重新导出有数据门店的原件。

批量上传要求正式批准的 launcher 0.33.0 或更新兼容版本，且目标数据集的 `menuSourceVersions` 包含 2。获准入库后，由 `smedc-mcp` 使用 `upload_structured_dataset`，传入成功摘要的 `menuSource` 和外层 YYYYMMDD 起止日期。保留原件与幂等键，不带 `workflowAction`，遇到冲突先核对原分区。按核心技能凭各份 `jobRef` 追踪入库，仅 `published` 计入成功。保留待处理回执，分开说明已下载和已入库范围。
