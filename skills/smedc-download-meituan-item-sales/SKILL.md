---
name: smedc-download-meituan-item-sales
description: 企业智脑（SMEDC）美团品项销售明细下载。按完整营业日逐店核对单品与套餐明细、销售与退菜，保留同单加菜行，支持一次导出多店原件、独立手动批量补采或每日入库的 item_sales 采集步骤。
---

# 美团品项销售明细下载

## 确定本次范围

从用户请求或冻结任务确认账号、企业、集团／品牌、门店全名、营业日及保存目录，缺少范围时先确认。按北京时间处理。只读下载，不隐含上传或授权变更。默认存到 Downloads 的独立目录，任务用本轮 temporary。不要覆盖同名文件或改写原件。

用户明确要求手动补采多店或历史区间时，先读[批量补采](#独立手动批量补采)，按下文 v2 选择范围。定时任务和原单店单日流程继续用 v1，保持原安装、计划和动作绑定。

## 浏览器选择

优先用 Codex 内置浏览器打开 [美团管家](https://pos.meituan.com/web/operation/main#/)。用户指定本机浏览器或内置浏览器缺少必需能力时，先说明原因再用具备该能力的本机浏览器。登录与验证码由用户在页面完成，不读取 Cookie。自动运行未登录时只暂停此来源并报告。

## 查询条件

进入报表中心 → 菜品报表 → 菜品销售明细（新版品项销售明细），也可打开[报表页](https://pos.meituan.com/web/report/dishSaleDetail#/rms-report/dishSaleDetail)。确认标题、起止营业日期及全部所选门店全名。v1 同一天只选一家店。选择菜品（含关联做法、加料、餐盒），单品和套餐明细，销售和退菜。订单分类、来源、子来源、菜品分类、名称、出品部门均全部，加料和餐盒都不额外拆分，保留该选择的证据。导出所有渠道的全量结果，不限定堂食。

只选择已结束的完整营业日。核对 50 列，订单号、菜品编码按文本保留，销售数量与退菜数量、负数事件、赠送分开，金额单位元，时间到秒。不能按同秒、同一商品或同一单号消除重复行。

核对原件条件行。未知字段、重复选择、范围收窄或条件与页面不一致时停止该份，不改写原件。

## 导出并恢复

1. 查询前和刷新后分别读回账号、集团、门店及全部筛选，核对全量行数，勿取当前页或修改常用方案。超限时先缩短日期范围，再按门店分批，核对交界和并集。最小范围仍超限则保留缺口，禁止拼接改写。
2. 核对全量结果后只触发一次。直接下载与下载清单同时出现时仅采用本次同一导出。异步按报表、任务 ID、申请时间、范围和完成状态定位。每次短等后复查，三次仍未完成则记录任务待续。恢复先查原任务及下载，结果未知不得重发，不能按同名或最新文件猜测。
3. v1 单店单日确认零条时保留真实筛选和零条证据，填 `emptyResult:true` 与 `rowCount:0`，省略 export 和文件参数，仅返回 observed_zero。缺店、超时、权限不足不能记零。

## 下载捕获与保存

按使用中浏览器的工具说明在点击前注册捕获。若转入下载清单，在点击已完成行的下载按钮前再次注册捕获。核对实际下载条目和落地路径，原生保存对话框仅在发起下载的浏览器内处理。

## 本地校验

用 Python 3.11+ 和本目录 requirements.txt。由代理把实际读回写到私有 evidence.json，勿把整页、凭据或明细写进摘要。

- 以下按 v1 填写，批量范围的差异见后文。`expected` 为冻结范围对象，包含 `dataset` 值 `item_sales`、`filters` 值 `all_items_sales_and_returns_unsplit`、`accountRef`、`group`、`storeNames`（单个选中门店全名组成的数组）和 `date`（YYYY-MM-DD，营业日）。仅在上述全部筛选逐项相符时使用该 filters 值。另存筛选读回依据。
- `before` 和 `after` 按同一字段记录查询前后实际范围。另填 `rowCount` 和 `observedAt`，时刻统一 YYYY-MM-DDTHH:mm:ss+08:00。
- `export` 含 `scope`（实际导出范围，同 expected 的结构）、`status`（完成为 complete）、`mode`（direct 或 async）、`requestedAt`、`downloadedAt`。异步另填申请返回的 `taskId`、清单行的 `downloadTaskId` 和 `taskRequestedAt`。时间或身份无法核对时停止。

运行 `python3 scripts/verify.py --evidence evidence.json FILE.xlsx`。退出 0 后保留 JSON，报告路径、范围、行数和 SHA-256；错误时保留原件和核查原因。正式入库时由已授权任务按逐文件最终回执核对后清理。

## 独立手动批量补采

按营业日，每月一次勾选该批全部门店。逐一核实正式店名，不用集团“全部”代替指定名单。每份选择连续 1–31 个完整日，含首尾，末日早于上海观测日。店数乘天数不超过 10,000。

证据文件顶层写 `menuSourceVersion: 2`。在 `expected`、`before`、`after`、`export.scope` 中用 `startDate` 和 `endDate`（YYYY-MM-DD）代替 `date`，`storeNames` 为 1–1,000 个不重复的门店全名。其余采集证据和校验命令同上。每份记录页面全量 `rowCount`，不填 `emptyResult`。原件条件行的“已选N个”或全名列表须匹配。每个声明门店至少有一条明细，重复行保留，合计行除外。保存 `storeDayRows` 与 `missingStoreDays` 逐店日核对。缺失组合须复查，不能推断零条。整店无明细时单独核实该店，再从平台重新导出有数据门店的原件。

批量上传要求正式批准的 launcher 0.33.0 或更新兼容版本，且目标数据集的 `menuSourceVersions` 包含 2。当前 0.33.0 尚未发行，仅可本地校验。获准入库后，由 `smedc-mcp` 使用 `upload_structured_dataset`，传入成功摘要的 `menuSource` 和外层 YYYYMMDD 起止日期。保留原件与幂等键，不带 `workflowAction`，遇到冲突先核对原分区。
