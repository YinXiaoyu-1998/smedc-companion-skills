# 07 · 六类基础来源本地适配

范围：`business`、`dishes`、`in_store_orders`、`takeaway_orders`、
`combo_sales`、`delivery_ledger`。本目录只做本地原件校验；没有网络、上传、
调度、浏览器或生产写入。营业表调用原有 `dsh.daily.validate.verify_business`，
套餐表调用现有 `skills/smedc-download-meituan-combo-sales/scripts/verify_combo_sales.py`。
其余四类用本目录的只读工作簿校验。

## 入口

```python
from dsh.daily.primary import verify

result = verify(frozen, item, file_path, observation)
```

`frozen`、`item` 就是 `dsh/daily/inputs.py`、`plan.py` 的当前结构。`item`
必须是 `planState == "ready"` 且带 `adapterScope` 的条目。返回至少：

```json
{"ok": true, "status": "verified", "sha256": "…", "rowCount": 64,
 "columnCount": 152, "storeCount": 3, "codes": [], "warnings": [],
 "scopeHash": "…", "dataset": "business", "mode": "local_readonly_drill",
 "uploaded": false}
```

`status` 只有 `verified`、`rejected`、`incomplete` 三值。`combo_sales` 缺明细店时
`incomplete`，并带 `missingStores`（不把缺店写成零销量）。`codes` 是稳定英文码。
`sha256` 是原件哈希；`delivery_ledger` 目录模式的 `sha256` 是多份 ZIP 的摘要，
逐份哈希在 `files` 里。

## observation（页面查询证据）

不能从待验工作簿反推 `observation`。它是在**查询完成、文件保存之后**从页面控件
和下载清单读回、写到私有证据文件的 JSON。共同结构：

```json
{
  "schemaVersion": 1,
  "dataset": "business",
  "scopeHash": "<item.scopeHash>",
  "observedAt": "2026-12-28T00:20:00+08:00",
  "route": "报表中心 > 自助营业取数",
  "account": {"accountRef": "erp", "group": "合成企业"},
  "query": {
    "dateField": "营业日期", "date": "2026-12-27",
    "stores": ["<adapterScope.sourceStoreNames 中的全部门店>"],
    "filters": {"退单状态": "全部", "订单分类": "全部", "订单来源": "全部"},
    "loading": false, "completed": true,
    "totalRows": 64
  },
  "export": {"mode": "manifest", "status": "导出完成",
             "taskName": "营业分组表(营业日期【2026-12-27-2026-12-27】)",
             "newItems": 1},
  "file": {"name": "meituan_business_20261227.xlsx",
           "sha256": "<原件哈希>", "bytes": 12345}
}
```

规则：

- `scopeHash` 必须等于 `item["scopeHash"]`；`dataset`、`route` 必须一致。
- `query.date` 等于冻结窗口的 `startDate == endDate`（日任务单日）；
  `dateField` 按来源：六类中只有 `delivery_ledger` 是 `收货日期`，其余是
  `营业日期`。店内订单/外卖的日期口径必须在 `filters` 里体现。
- `query.stores` 必须等于 `item.adapterScope.sourceStoreNames` 的集合；
  `account.accountRef`、`group` 与 `adapterScope` 相同（该值为 `null` 时不比）。
- `filters` 必须包含该来源的防缩范围读回（见 `spec.FILTER_READBACK`）：
  - `business`: 退单状态/订单分类/订单来源 = 全部
  - `dishes`: 订单分类/订单来源 = 全部
  - `in_store_orders`: 日期口径=营业日期, 订单状态=已结账
  - `takeaway_orders`: 日期口径=营业日期, 订单集合=有效订单, 订单状态/订单来源/订单形式/退单标识=全部, 只看含退款订单=否
  - `combo_sales`: 统计方式=套餐明细、按门店统计=是、显示菜品规格=是、
    同名菜品合并统计=否，以及菜品分类/菜品名称/订单分类/菜品下单来源=全部
  - `delivery_ledger`: 日期口径=收货日期, 单据状态=已收货
- `observedAt` 必须是带时区时间，且按 Asia/Shanghai 的日期等于
  `frozen.executionDate`。
- `query.loading` 必须严格为 `false`，`query.completed` 必须严格为 `true`；加载中、
  查询中或未查询完成（缺失这两个布尔值也算）返回 `OBSERVATION_QUERY_LOADING` /
  `OBSERVATION_QUERY_NOT_COMPLETED`。
- `totalRows` 是查询结果总数（不是当前页行数）。普通校验要求 `totalRows > 0`；
  `totalRows == 0` 走下一节专用函数。
- `export.mode` 为 `direct`（直接保存）或 `manifest`（下载清单）。`manifest`
  必须给出任务名、`status == "导出完成"` 且 `newItems == 1`（同一幂等动作只新增
  一行）。`direct` 至少要有非空 `status`。异步清单“导出中”不能进入校验。
- `file.name/sha256/bytes` 与磁盘实际原件比对；营业表还必须有独立预检的
  `baseline`（就是 `dsh.business.verify` 的预期：`date/stores/headers/rows/
  storeCounts/scope`），不能从原件抄列。
- 额外字段会被忽略；关键词名缺失或不一致返回 `OBSERVATION_*` / `*_MISMATCH`
  等代码，不会抛异常。

### 零条：专用 `check(..., zero=True)`

零条走每日 CLI 的 `verify --observation`，省略 --file。无需调用原件验证器，也不存在 `file`/`export`。调用
`dsh.primary.observation.check(frozen, item, observation, zero=True)`，它仍返回
`(codes, context)`；codes 为空才算证明。要求：

- 公共绑定同前，并且 `query.loading is False`、`query.completed is True`、
  `query.totalRows == 0`（`ZERO_ROW_COUNT`）。
- `export`、`file`、`files` 必须不存在或为空对象（`ZERO_EXPORT_PRESENT` /
  `ZERO_FILE_PRESENT`）。
- `observation["zero"]["reads"]` 必须恰好是两次读回，每次为
  `{"loading": false, "completed": true, "totalRows": 0}` 且两次相同；缺两次
  返回 `ZERO_READBACK_MISSING`，不一致返回 `ZERO_READBACK_UNSTABLE`。

```json
{"...": "同上 query/account/observedAt ...",
 "query": {"dateField": "营业日期", "date": "2026-12-27",
           "stores": ["<sourceStoreNames>"],
           "filters": {"退单状态": "全部", "订单分类": "全部", "订单来源": "全部"},
           "loading": false, "completed": true, "totalRows": 0},
 "zero": {"reads": [
   {"loading": false, "completed": true, "totalRows": 0},
   {"loading": false, "completed": true, "totalRows": 0}]}}
```

### 各来源特有的 observation

- `business`: 加 `"baseline": {...}`。`validate.check_baseline` 先拒绝错日期、
  错门店，再交原 `verify_business`；缺店返回 `STORE_SET_MISMATCH`，缺列
  `MISSING_COLUMN`。
- `dishes`/`in_store_orders`/`takeaway_orders`/`combo_sales`: 无额外键。校验会
  读工作簿标题/筛选摘要/表头/实际明细。字段固定为：菜品 51 列、店内订单 30
  列（`结账方式JSON` 可有可无）、外卖 33 列；店内订单要求所有明细
  `订单状态 == 已结账`，空 `结账时间` 只记 `warnings`。
- `delivery_ledger`: `file_path` 可以是单个 ZIP，也可以是装本日 ZIP 的目录。
  必须加：

```json
{
  "pages": [
    {"page": 1, "selected": 2, "receiptIds": ["SH0001", "SH0002"]},
    {"page": 2, "selected": 1, "receiptIds": ["SH0003"]}
  ],
  "files": [{"name": "part01.zip", "sha256": "…", "bytes": 1234},
            {"name": "part02.zip", "sha256": "…", "bytes": 1234}]
}
```

  每页 `selected` 必须等于 `receiptIds.length`；页码从 1 连续；各页单号并集
  等于 ZIP 中解析出的单号并集；每个 ZIP 的收货单集合必须恰好等于某一页；
  否则 `RECEIPT_SET_MISMATCH` / `BATCH_PAGE_MISMATCH` / `BATCH_COUNT_MISMATCH`。
  同单号同内容只计一次，同单号异内容 `RECEIPT_CONFLICT`。
  `export.mode` 填 `direct` 即可（例如 `status: "已分页下载完成"`）。

## 校验器覆盖

- `business`: `dsh.business.verify`（原实现，152 列不在这里硬编码）。
- `dishes`: 标题「菜品主题数据」、筛选摘要日期与订单分类/订单来源、51 列表头、
  每行营业日、门店集合、行数、金额/数量可解析。
- `in_store_orders`: 30 列必需字段、每行营业日、已结账状态、结账时间列存在、
  门店集合、行数。空结账时间只 warnings。
- `takeaway_orders`: 33 列必需字段、每行营业日、门店集合、行数。
- `combo_sales`: 现有 `verify_combo_sales.verify`；缺明细店进 `missingStores`。
- `delivery_ledger`: ZIP/XLSX 容器（复用 `dsh.download.inspect_archive`）、每单
  单据号/订货机构/收货日期/单据状态、明细行、逐页单号对账、文件哈希。
- 正式字段表在 `spec.py`；`dsh/tests/test_primary_verify.py` 有每类正例和
  拒绝用例（错日期、缺店、缺列、错状态、缺明细、缺单号、冲突、哈希不符等）。

## 页面动作（cua_run_code）

**统一复用** `dsh/page/dsh_page.mjs`（`DshPage`），本目录不复制该模块。
`actions.mjs` 只通过 `../page/dsh_page.mjs` 使用其 `DshPage`、`findNodes`、
`findUnique`、`checkCapabilities`。本机没有浏览器 tab/DOM/下载事件；也**不再**
提供 URL `setValue`、`pressKey`、`app.activate` 或“取第一个美团窗口”的危险路径。

```js
const a = await import('/ABS/REPO/dsh/primary/actions.mjs');
const windows = await (await cua.getApp('com.google.Chrome')).getWindows();
// 验收会话自己核对标题/窗口后，明确选定 windowId；不由模块挑第一个。
const s = await a.createSourceSession({
  cua, appId: 'com.google.Chrome', windowId: '<chosen>',
  deadline: Date.now() + 600000, permit: () => budget.ok(),   // 必须是函数
});
await a.enterSource(s, 'business');       // 已在该来源=只读 no-op；否则一次菜单点击
const nodes = await s.observe();         // 先重查窗口，再重读最新树
inspect(a.filterReadback(nodes, 'business'));
```

安全边界：

- `createSourceSession` 必须显式 `windowId`、未来 `deadline`（epoch ms）和
  **permit 函数**（布尔值被拒）。`assertTargetWindow` 每次观察/输入前重新跑
  `app.getWindows()`：同一 `windowId` 只能一行，`appName` 不变、bounds 不变、
  `isOnScreen === true` 且 `onCurrentSpace !== false`。调用 `activate` 会改焦点，
  不由本模块做。**公开 cua 没有前台/焦点标志**，所以不宣称能验证系统焦点；要
  输入时要求最新树里的目标控件 `focused === true`。
- `session.invoke/click/setFocusedValue` 都是：重查窗口 → `page.observe()`
  重新读树 → `findUnique` 按名称/角色取唯一最新节点 → 在调用当下把 permit
  交给 `DshPage`（`input_permit_denied` 时未派发输入）。旧元素 id 不复用。
  文本只写 `valueWritable === true` 且 `focused === true` 的字段；不提供应用
  键盘回退，字段不聚焦/不可写就失败并等验收会话先点焦点再重试（重试是新的
  观察与新的 permit，不是同一 action 的自动重放）。
- 一旦 `DshPage` 报 `input_result_unknown`（派发结果不明），它进入
  `reconcile_required`；必须先外部查证，再显式 `page.reconcile(true)`。本模块
  不提供自动重试/盲目再点。任何超时只能先查页面清单与目录。
- 来源专用动作：`enterSource(session, dataset, {navigate?})`（可见 marker 则
  already，否则只点击名称唯一的菜单项；无菜单项时才允许调用**调用方**给的
  `navigate(url)` 回调；模块从不写 URL）；`chooseScheme`（全量数据/全量菜品）；
  `filterReadback`（只读文本提示，实际 observation.query.filters 仍需手填）；
  `queryReadback`（识别加载中/无数据/总数）；`stableQueryReadback`（间隔后
  两次读回 totalRows 一致，供零条 `zero.reads`）。
- `delivery_ledger` 专用：`ledgerSelection(nodes)` / `readLedgerSelection(session)`
  / `assertLedgerSelection(session, expected)` 读取“已选 N”并与当前页数量严格
  相等；`clearLedgerSelection(session)` 只点“清空”。**绝不点收货、撤销收货、
  返货**；不提供这类动作。逐页先清空→选当前页→核对“已选 N”→批量导出单据明细。
- 菜单/筛选字段常量在 `SOURCE_STEPS`，来源为现有技能和仓内承诺字段；菜品 51 列
  对 `skills/smedc-business-analysis/tests/fixtures/registry_response.json`，
  店内订单 30 列（含结账时间；`结账方式JSON` 为可选派生列）与外卖 33 列对当前
  SMEDC 的 `in-store-orders.md` / `takeaway-orders.md` 参考口径，套餐 13 列对
  现有 `verify_combo_sales.py`。上述字段表另有合成表头测试。
- 没有下载事件 API：点击前记录目录状态，点击后读页面清单/目录文件并做原件校验；
  不得因事件“完成”或超时就重放。动作**未在真实美团页面执行**；合成测试验证了
  窗口消失/变化、permit 拒绝或过期、焦点不足、结果不明不重试、菜单歧义等。

## 测试

```sh
PY=python3  # 用宿主发现的 Python 3.11+
"$PY" -m unittest dsh.tests.test_primary_verify dsh.tests.test_primary_actions -v
"$PY" -m unittest discover -s dsh/tests -v
```

合成原件全部写在临时目录，不提交。仓库只保留代码、常量与合成测试。
