---
name: smedc-download-meituan-coupon-redemptions
description: 企业智脑（SMEDC）美团团购核销明细下载。按收银门店和核销时间导出全平台消费与撤销，区分完整自然日和当日跨夜尾段，用于单次获取原始 XLSX 或每日入库的 coupon_redemptions 采集步骤。
---

# 美团团购核销明细下载

## 确定本次范围

从用户请求或冻结任务确认账号、企业、集团／品牌、门店全名、核销自然日及保存目录，缺少范围时先确认。按北京时间处理。只读下载，不隐含上传或授权变更。默认存到 Downloads 的独立目录，任务用本轮 temporary。不要覆盖同名文件或改写原件。

## 浏览器选择

优先用 Codex 内置浏览器打开 [美团管家](https://pos.meituan.com/web/operation/main#/)。用户指定本机浏览器或内置浏览器缺少必需能力时，先说明原因再用具备该能力的本机浏览器。登录与验证码由用户在页面完成，不读取 Cookie。自动运行未登录时只暂停此来源并报告。

## 查询条件

进入报表中心 → 收款报表 → 团购核销明细（新），也可打开[核销明细](https://pos.meituan.com/web/report/dpaas-report-groupVerify#/rms-report/dpaas-report-groupVerify/test.hexiaominxi.hexiaominxi_pc)。核对收银门店全名，平台展示名不能替代。平台、券类型、项目选全部，操作包含消费和撤销。取核销／撤销时间，不切到营业日期。

按上海时间逐自然日处理半开区间。完整日从零点到次日零点前，页面闭区间设 00:00:00 至 23:59:59。当天部分窗口从零点到本次冻结的 observedAt 前一秒（如 06:00:00 截止则选 05:59:59），按秒回读；零点或精度不支持时保留待查。旧任务重用原截止时刻。核对 28 列，保留多券、多次撤销和未归属事件。券码、操作人及明细均不输出。

核对原件条件行。未知字段、重复选择、范围收窄或条件与页面不一致时停止该份，不改写原件。

## 导出并恢复

1. 查询前和刷新后分别读回账号、集团、门店及全部筛选，核对全量行数，勿取当前页或修改常用方案。范围过大先按日、店拆分，逐段核对并集与交界。单店单日或总部完整原件仍超限则保留缺口，禁止拼接改写。
2. 核对全量结果后只触发一次。直接下载与下载清单同时出现时仅采用本次同一导出。异步按报表、任务 ID、申请时间、范围和完成状态定位。每次短等后复查，三次仍未完成则记录任务待续。恢复先查原任务及下载，结果未知不得重发，不能按同名或最新文件猜测。
3. 确认该门店当日确为零条时保留真实筛选和零条证据，填 `emptyResult:true` 与 `rowCount:0`，省略 export 和文件参数，仅返回 observed_zero。缺店、超时、权限不足不能记零。

## 下载捕获与保存

按使用中浏览器的工具说明在点击前注册捕获。若转入下载清单，在点击已完成行的下载按钮前再次注册捕获。核对实际下载条目和落地路径，原生保存对话框仅在发起下载的浏览器内处理。

## 本地校验

用 Python 3.11+ 和本目录 requirements.txt。由代理把实际读回写到私有 evidence.json，勿把整页、凭据或明细写进摘要。

- `expected` 为冻结范围对象，包含 `dataset` 值 `coupon_redemptions`、`filters` 值 `all_coupon_events`、`accountRef`、`group`、`storeNames`（单个选中门店全名组成的数组）和 `date`（YYYY-MM-DD，核销自然日）。另加布尔字段 `partial`，仅当天尾段为 true。仅在上述全部筛选逐项相符时使用该 filters 值。另存筛选读回依据。
- `before` 和 `after` 按同一字段记录查询前后实际范围。另填 `rowCount` 和 `observedAt`，时刻统一 YYYY-MM-DDTHH:mm:ss+08:00。
- `export` 含 `scope`（实际导出范围，同 expected 的结构）、`status`（完成为 complete）、`mode`（direct 或 async）、`requestedAt`、`downloadedAt`。异步另填申请返回的 `taskId`、清单行的 `downloadTaskId` 和 `taskRequestedAt`。时间或身份无法核对时停止。

运行 `python3 scripts/verify.py --evidence evidence.json FILE.xlsx`。退出 0 后保留 JSON，报告路径、范围、行数和 SHA-256；错误时保留原件和核查原因。正式入库时由已授权任务按逐文件最终回执核对后清理。

## 独立手动批量补采（仅手动，menuSource v2）

只有用户明确要求补齐一段历史时才用 v2；当前定时任务和 workflow 绑定不变，继续用不带 `menuSourceVersion` 的 v1 单店单日证据。v2 只接受 `coupon_redemptions` 的完整核销自然日：`expected`／`before`／`after`／`export.scope` 用 `startDate`、`endDate`（YYYY-MM-DD，含首尾）代替 `date`，并保留 `partial:false`；evidence 顶层写 `menuSourceVersion: 2`。`storeNames` 为 1–1000 个唯一全名；区间最多连续 31 天，`storeNames × 天数` 不超过 10000 门店日，且 `endDate` 必须早于上海实际观测日（`observedAt` 的日期）。其余证据字段同 v1，不设 `emptyResult`，不支持 `partial:true` 的当天临时段。

- 报表头门店可为 `已选N个` 或明确店名列表；须与声明的店集一致，核销时间范围须等于 `startDate`–`endDate`。明细只能包含声明收银门店，每个声明店至少有一行；`storeDayRows` 返回有明细的逐店日行数，`missingStoreDays` 单列声明范围内无明细的店日。缺失店日不能推断为零，不能当作 `observed_zero`，应按需补采。
- 原件只读不改写，兼容工作表尺寸被声明为 A1；所有重复明细行均保留并计数，仅末尾合计行不计入。
- 成功时摘要中的 `menuSource` 只含 `version:2`、`storeNames`、`rowCount`、`observedAt`、`filters`，可直接用于 `upload_structured_dataset`；上传参数 `startDate`／`endDate` 用 YYYYMMDD。v2 需 launcher 0.33.0 及以上，该版本尚未发行：发行并经核心 Skill 确认兼容前不要上传。v2 不支持成本卡、核销临时段和自动任务绑定。
