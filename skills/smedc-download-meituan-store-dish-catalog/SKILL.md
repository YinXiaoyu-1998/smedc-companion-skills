---
name: smedc-download-meituan-store-dish-catalog
description: 企业智脑（SMEDC）美团门店菜单下载。从门店数据导出获取含售卖状态、预估成本和套餐组成的门店双表，用于单次获取原始 XLSX 或每日入库的 store_dish_catalog 采集步骤。
---

# 美团门店菜单下载

## 确定本次范围

从用户请求或冻结任务确认账号、企业、集团／品牌、门店全名、实际观测日及保存目录，缺少范围时先确认。按北京时间处理。只读下载，不隐含上传或授权变更。默认存到 Downloads 的独立目录，任务用本轮 temporary。不要覆盖同名文件或改写原件。

## 浏览器选择

优先用 Codex 内置浏览器打开 [美团管家](https://pos.meituan.com/web/operation/main#/)。用户指定本机浏览器或内置浏览器缺少必需能力时，先说明原因再用具备该能力的本机浏览器。登录与验证码由用户在页面完成，不读取 Cookie。自动运行未登录时只暂停此来源并报告。

## 查询条件

进入运营中心 → 门店数据导出，也可打开[门店数据导出](https://pos.meituan.com/web/operation/goods/multi-poi-goods-export#/rms-goods/goods/management/multi-poi-goods-export)。逐个选择已确认门店、全部售卖状态、全部类型。核对 20 项字段，保留默认 6 项，另选预估成本、制作时间、售卖状态、仅套餐售卖、单点不售、菜品辣度、描述标签、点餐标签、统计标签、创建时间、修改时间、定时启售时间、定时停售时间和菜品单位。逐店核对结果清单、文件和店名。

一份原件必须包含「菜品」23 列和「套餐」14 列，分别核对两表明细数，合计作为本份原件的行数。套餐确为零时仍要有表头。重复 SKU 或缺表停止该店。观测日期取本次实际日期，保留单点限制、套餐分组与加价，创建时间不能证明上市时间。

## 导出并恢复

1. 导出前后分别读回账号、集团、门店及全部筛选。页面显示全量明细数时核对，不用当前页数或门店数代替。范围过大先按日、店拆分，逐段核对并集与交界。单店单日或总部完整原件仍超限则保留缺口，禁止拼接改写。
2. 核对全量结果后只触发一次。直接下载与下载清单同时出现时仅采用本次同一导出。异步按报表、任务 ID、申请时间、范围和完成状态定位。每次短等后复查，三次仍未完成则记录任务待续。恢复先查原任务及下载，结果未知不得重发，不能按同名或最新文件猜测。
3. 资料缺失或空表不报周检成功，保留上一版。

## 下载捕获与保存

按使用中浏览器的工具说明在点击前注册捕获。若转入下载清单，在点击已完成行的下载按钮前再次注册捕获。核对实际下载条目和落地路径，原生保存对话框仅在发起下载的浏览器内处理。

## 本地校验

用 Python 3.11+ 和本目录 requirements.txt。由代理把实际读回写到私有 evidence.json，勿把整页、凭据或明细写进摘要。

- `expected` 为冻结范围对象，包含 `dataset` 值 `store_dish_catalog`、`filters` 值 `all_store_dishes_and_combos`、`accountRef`、`group`、`storeNames`（单个选中门店全名组成的数组）和 `date`（YYYY-MM-DD，实际观测日）。仅在上述全部筛选逐项相符时使用该 filters 值。另存筛选读回依据。
- `before` 和 `after` 按同一字段记录导出前后实际范围。另填 `observedAt`，时刻统一 YYYY-MM-DDTHH:mm:ss+08:00。
- 有全量明细数时填 `rowCount`。仅提供导出、无查询总数时省略此字段，按本次结果清单在 `export.listedStores` 记录当前文件对应的单个门店全名数组，逐份核对清单与任务范围。校验器逐表核对店名、表头和行数，返回 `sheetRows`、`rowCount` 和 `rowCountSource: workbook`。不要伪造查询总数或填零。
- `export` 含 `scope`（实际导出范围，同 expected 的结构）、`status`（完成为 complete）、`mode`（direct 或 async）、`requestedAt`、`downloadedAt`。异步另填申请返回的 `taskId`、清单行的 `downloadTaskId` 和 `taskRequestedAt`。时间或身份无法核对时停止。

运行 `python3 scripts/verify.py --evidence evidence.json FILE.xlsx`。退出 0 后保留 JSON，报告路径、范围、行数和 SHA-256；错误时保留原件和核查原因。正式入库时由已授权任务按逐文件最终回执核对后清理。

## 独立手动批量补采（仅手动，menuSource v2）

只有用户明确要求单独手动批量补采时（可一次声明 1–1000 家门店）才用 v2；当前定时任务和 workflow 绑定不变，继续用不带 `menuSourceVersion` 的 v1 单店单日证据。v2 只接受 `store_dish_catalog` 的观测日：`expected`／`before`／`after`／`export.scope` 用 `startDate`、`endDate` 代替 `date`（两者均等于 `observedAt` 的上海日期，仅一天），evidence 顶层写 `menuSourceVersion: 2`。`storeNames` 为 1–1000 个唯一全名。

- 原件仍须「菜品」23 列和「套餐」14 列双表。每店至少有一行「菜品」；套餐行不能出现声明店集之外的店。SKU 只在同一门店内去重，跨店同 SKU 允许。
- `sheetRows` 分别给出双表总行数，`storeRows` 给出逐店两表行数；`rowCount` 为两表合计。未提供查询总数时沿用 v1：省略 `rowCount`，在 `export.listedStores` 写声明的全部店名，返回 `rowCountSource: workbook`。原件只读不改写，兼容工作表尺寸被声明为 A1，重复行保留，末尾合计行不计入。
- 成功时摘要中的 `menuSource` 只含 `version:2`、`storeNames`、`rowCount`、`observedAt`、`filters`，可直接用于 `upload_structured_dataset`；上传参数 `startDate`／`endDate` 用 YYYYMMDD。v2 需 launcher 0.33.0 及以上，该版本尚未发行：发行并经核心 Skill 确认兼容前不要上传。v2 不支持成本卡、核销临时段和自动任务绑定。
