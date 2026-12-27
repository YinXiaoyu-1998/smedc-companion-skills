---
name: smedc-download-meituan-store-dish-catalog
description: 企业智脑（SMEDC）美团门店菜单下载。从门店数据导出获取含售卖状态、预估成本和套餐组成的门店双表，支持一次导出多店原件、独立手动批量补采或每日入库的 store_dish_catalog 采集步骤。
---

# 美团门店菜单下载

## 确定本次范围

从用户请求或冻结任务确认账号、企业、集团／品牌、门店全名、实际观测日。用本次实际导出时的北京时间记录观测日。当前快照不能补成过去的版本。先核对已给条件和页面身份。手动任务只问仍有歧义的范围，自动任务有冲突时保留该来源待核实。只读下载，不隐含上传或授权变更。优先用指定目录，默认存到 Downloads 的独立目录，任务用本轮 temporary。不要覆盖同名文件或改写原件。

用户明确要求手动批量采集多店菜单时，先读[批量补采](#独立手动批量补采)，按下文 v2 选择范围。定时任务和原单店单日流程继续用 v1，保持原安装、计划和动作绑定。

## 浏览器选择

优先用 Codex 内置浏览器打开 [美团管家](https://pos.meituan.com/web/operation/main#/)。用户指定本机浏览器或内置浏览器缺少必需能力时，先说明原因再用具备该能力的本机浏览器。登录与验证码由用户在页面完成，不读取 Cookie。自动运行未登录时只暂停此来源并报告。

## 查询条件

进入运营中心 → 门店数据导出，也可打开[门店数据导出](https://pos.meituan.com/web/operation/goods/multi-poi-goods-export#/rms-goods/goods/management/multi-poi-goods-export)。选择已确认门店、全部售卖状态、全部类型。核对 20 项字段，保留默认 6 项，另选预估成本、制作时间、售卖状态、仅套餐售卖、单点不售、菜品辣度、描述标签、点餐标签、统计标签、创建时间、修改时间、定时启售时间、定时停售时间和菜品单位。逐店核对结果清单、文件和店名。

一份原件必须包含「菜品」23 列和「套餐」14 列，分别核对两表明细数，合计作为本份原件的行数。套餐确为零时仍要有表头。同店重复 SKU 或缺表时停止提交该份原件。观测日期取本次实际日期，保留单点限制、套餐分组与加价，创建时间不能证明上市时间。

## 导出并恢复

1. 导出前后分别读回账号、集团、门店及全部筛选。页面显示全量明细数时核对，不用当前页数或门店数代替。超限时按门店分批，逐批核对实际观测日和所选门店的并集。最小范围仍超限则保留缺口，禁止拼接改写。
2. 核对全量结果后只触发一次。直接下载与下载清单同时出现时仅采用本次同一导出。异步按报表、任务 ID、申请时间、范围和完成状态定位。每次短等后复查，三次仍未完成则记录任务待续。恢复先查原任务及下载，结果未知不得重发，不能按同名或最新文件猜测。
3. 资料缺失或空表不报周检成功，保留上一版。

## 下载捕获与保存

按使用中浏览器的工具说明在点击前注册捕获。若转入下载清单，在点击已完成行的下载按钮前再次注册捕获。核对实际下载条目和落地路径，原生保存对话框仅在发起下载的浏览器内处理。

## 本地校验

用 Python 3.11+ 和本目录 requirements.txt。由代理把实际读回写到私有 evidence.json，勿把整页、凭据或明细写进摘要。

- 以下按 v1 填写，批量范围的差异见后文。`expected` 为冻结范围对象，包含 `dataset` 值 `store_dish_catalog`、`filters` 值 `all_store_dishes_and_combos`、`accountRef`、`group`、`storeNames`（单个选中门店全名组成的数组）和 `date`（YYYY-MM-DD，实际观测日）。仅在上述全部筛选逐项相符时使用该 filters 值。另存筛选读回依据。
- `before` 和 `after` 按同一字段记录导出前后实际范围。另填 `observedAt`，时刻统一 YYYY-MM-DDTHH:mm:ss+08:00。
- 有全量明细数时填 `rowCount`。仅提供导出、无查询总数时省略此字段，按本次结果清单在 `export.listedStores` 记录当前文件对应的单个门店全名数组，逐份核对清单与任务范围。校验器逐表核对店名、表头和行数，返回 `sheetRows`、`rowCount` 和 `rowCountSource: workbook`。不要伪造查询总数或填零。
- `export` 含 `scope`（实际导出范围，同 expected 的结构）、`status`（完成为 complete）、`mode`（direct 或 async）、`requestedAt`、`downloadedAt`。异步另填申请返回的 `taskId`、清单行的 `downloadTaskId` 和 `taskRequestedAt`。时间或身份无法核对时停止。

运行 `python3 scripts/verify.py --evidence evidence.json FILE.xlsx`。退出 0 后将 JSON 和 SHA-256 留作本地核验，交付文件入口、范围和行数。逐店汇总菜品和套餐行数，区分套餐确为空与整张表缺失。校验失败保留原件，说明不符的条件和需重查的范围。正式入库时由已授权任务按逐文件最终回执核对后清理。

## 独立手动批量补采

在高级筛选中一次勾选目标门店，逐一核实全名。保留全部售卖状态、全部类型，使用上文相同的 20 项字段。每份工作簿只对应一个真实观测日，不把当前菜单回填到过去。

证据文件顶层写 `menuSourceVersion: 2`。在 `expected`、`before`、`after`、`export.scope` 中用 `startDate` 和 `endDate`（YYYY-MM-DD）代替 `date`，`storeNames` 为 1–1,000 个不重复的门店全名。其余采集证据和校验命令同上。起止日期都等于 `observedAt` 的上海日期。无查询总行数时省略 `rowCount`，用 `export.listedStores` 记录完整店名列表。每店必须有菜品，套餐表允许仅有表头。同一 SKU 可出现在不同门店。用 `storeRows` 和 `sheetRows` 逐店、逐表核对明细数。

批量上传要求正式批准的 launcher 0.33.0 或更新兼容版本，且目标数据集的 `menuSourceVersions` 包含 2。获准入库后，由 `smedc-mcp` 使用 `upload_structured_dataset`，传入成功摘要的 `menuSource` 和外层 YYYYMMDD 起止日期。保留原件与幂等键，不带 `workflowAction`，遇到冲突先核对原分区。按核心技能凭各份 `jobRef` 追踪入库，仅 `published` 计入成功。保留待处理回执，分开说明已下载和已入库范围。
