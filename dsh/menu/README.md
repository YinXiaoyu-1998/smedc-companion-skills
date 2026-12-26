# 08 · 四类菜单来源（DSH）

本目录只负责 `item_sales`、`coupon_redemptions` / `coupon_redemptions_partial`、
`store_dish_catalog`、`store_cost_cards`。只做本地只读采集与核验；不登记、不领租约、
不上传、不发布、不发通知，也不改已安装技能或宿主设置。页面动作只调用 cua_run_code
的公开 `cua` API，不借用 WorkBuddy/Codex 运行库。

## 入口与接线

```python
from dsh.daily import inputs, plan, menu_sources
frozen = inputs.validate(draft)             # 已冻结的 one-day 输入
plan_doc = plan.build(frozen)
item = next(i for i in plan_doc["items"] if i["dataset"] == "item_sales")
result = menu_sources.verify(frozen, item, "/private/run/incoming/file.xlsx", observation)
```

`verify(frozen, item, file_path, observation)` 返回至少
`{ok, status, sha256, rowCount, codes, scopeHash}`；`status` 是
`verified` / `observed_zero` / `rejected`。拒绝不抛异常，原件不动，调用方按 codes 记阻塞。

- `item` 必须来自当前 `plan.build/frozen`：`planState == "ready"`、`local is True`；
  `verify` 会重算 `menu.daily_scopes(frozen["snapshot"])` 并核对 `scopeHash`。
- 周检已 `confirmed` 的 item 是 `skipped_weekly_confirmed`，没有 `ready`，不能用
  `verify`，也不能重新导出。`weeklyUpdate.status` 必须是 `due` 或 `failed`。
- 周检 `store_cost_cards` 文件必须是
  `来源门店全名MMDD-成本卡导出.xlsx`（MMDD 是上海实测月日），工作表名取该文件名
  stem 前 31 字；不得改名通过。`store_dish_catalog` 需「菜品」23 列 +「套餐」14 列；
  单店也逐店一份文件，不能拼补原件。
- `expected_scope(frozen, item)` 可读回同一 expected 用于填写 before/after（仍须页面逐字读回）；周检门禁来自 `frozen.status.weeklyUpdates` 的共享 `weekly_state`（准确唯一 due/failed），不接受替换 item 的 weeklyUpdate 解锁 confirmed；`verification_evidence(result)` 只保留可入日志的字段，不含路径和明细行。

## observation（页面查询证据）

`observation` 是调用方从真实页面读回的证据，不是从待验 XLSX 反推的期望。`verify`
把它和冻结 scope 一起交给现有业务校验 CLI（四个 `skills/.../scripts/verify.py`）；
EXCEL 的列、行数、日期、店名、合计、筛选条件行等仍由原校验器独立检查。这里额外
要求页面证据：

```json
{
  "menuSourceVersion": 1,
  "observedAt": "2026-12-28T01:00:00+08:00",
  "before": {
    "dataset": "item_sales", "filters": "all_items_sales_and_returns_unsplit",
    "accountRef": "erp", "group": "合成企业",
    "storeNames": ["合成餐厅（演示01店）"], "date": "2026-12-27"
  },
  "after": { "…与 before 完全相同…": "" },
  "rowCount": 5,
  "page": {
    "title": "品项销售明细",
    "ready": true, "loading": false, "queryCompleted": true,
    "accountRef": "erp", "group": "合成企业",
    "stores": ["合成餐厅（演示01店）"],
    "window": {"start": "2026-12-27 00:00:00", "end": "2026-12-27 23:59:59"},
    "filters": {
      "菜品类型": "单品,套餐明细", "销售方式": "销售,退菜",
      "品项类型": "菜品(含菜品绑定的做法加料及餐盒)",
      "菜品分类": "全部", "订单分类": "全部", "订单来源": "全部",
      "订单子来源": "全部", "菜品名称": "全部", "出品部门": "全部"
    },
    "rowCount": 5
  },
  "export": {
    "scope": { "…同 before…": "" }, "status": "complete", "mode": "direct",
    "requestedAt": "2026-12-28T01:01:00+08:00",
    "downloadedAt": "2026-12-28T01:02:00+08:00"
  }
}
```

要点（代码在 `dsh/daily/menu_sources.py` 检查）：

- `observedAt` 严格 `YYYY-MM-DDTHH:MM:SS+08:00`，其上海日期等于 `frozen.executionDate`。
- `before == after == 冻结 expected`（结构同 `menu.intent`）。`expected` 由冻结 scope
  生成：`dataset`（coupon 尾段归一为 `coupon_redemptions`）、`date`、`filters`、
  `storeNames`（`sourceStoreNames` 来源全名，唯一）、`accountRef`、`group`；
  coupon 另加 `partial`（尾段 true）。
- `page` 必填：`title`、`ready=true`、`loading=false`、`queryCompleted=true`、
  `accountRef`、`group`、`stores`（逐字等于来源店数组）、`window`、`filters`。
  顶层给出 `rowCount` / `pageSkuCount` 时，`page` 必须读回**同名整数**且相等；缺页面计数即 `PAGE_COUNT_INVALID`（零条同样要求 `page.rowCount=0`）。
- item_sales `window` 是同一营业日；store_dish_catalog / store_cost_cards 是观测日
  （`executionDate`）。coupon 完整日 `00:00:00 → 23:59:59`；尾段为
  `executionDate 00:00:00 → observedAt-1s`（例：`observedAt=01:00:00` 时结束
  `00:59:59`）。日期可只写 `YYYY-MM-DD`，时间必须带秒。
- `filters` 用导出条件行的规范键，读回页面控件值后按此记录：
  - item_sales：必需 菜品类型(单品+套餐明细)、销售方式(销售+退菜)、品项类型
    （SKILL 的“菜品含关联做法、加料、餐盒”完整值）、菜品分类/订单分类/订单来源/
    订单子来源/菜品名称/出品部门=全部；加料与餐盒拆分必须为否/未选中；出现未知键即拒。
  - coupon：团购平台、券类型、操作类型(消费+撤销)、至少一个 项目名称/收银项目名称；
    其余 `团购平台/平台/项目/券类型/操作人/券码/订单编号/订单来源` 必须全部。
  - store_dish_catalog：售卖状态、类型=全部。store_cost_cards：菜品=堂食菜品、
    是否配置成本卡=全部、是否删除=否、展示临时菜=是。
- `rowCount`：item_sales / coupon 必填；store_dish_catalog 可省略，此时 `export.listedStores`
  必须等于来源店数组；store_cost_cards 必须有 `pageSkuCount`（页面独立读回的全量 SKU 数），
  可与 `rowCount` 同时给。数量核对由原 CLI 做。
- 非零必须有 `export`（`scope` 与 expected 相同且 `status=complete`、`mode=direct|async`、
  `requestedAt<=downloadedAt` 且不早于 `observedAt`；async 要有相同的
  `taskId/downloadTaskId/taskRequestedAt`）。
- `emptyResult=true` + `rowCount=0` + `file_path=None` 只允许 item_sales 和 coupon；
  周检不能以零条记成功。`menuSourceVersion` 只能是 1（v2 是手动批量补采，不属日任务）；
  `workflowAction` 出现即拒（日演练禁止上传绑定）。

## cua_run_code 可执行动作

实测当前 `cua` 只暴露 `getCapabilities/listApps/findApps/getState/getApp`；窗口描述取自
`app.getWindows()`（含 windowId/title/bounds/isOnScreen/onCurrentSpace，但**没有焦点字段**），
AX 读取和元素动作在 app 上：`app.getAccessibilityTree({details:true}) / invoke / setValue /
performAction / listActions`。`app.getWindow()` 返回的对象没有 `getAccessibilityTree`；
故旧说明里的 window-level 调用不可用。公开 API 无法核实前台焦点，因此本模块**完全不使用
系统键鼠**，也不提供地址栏导航动作（不调用 app.pressKey/typeText/activate）。
导航只能由操作者在已确认的 Chrome 窗口手工完成；SOURCES 里仅保留 SKILL 的 URL 供人工使用
（`store_cost_cards` 的 URL 为空，不猜，走「供应链 → 门店成本卡设置」）。

```js
const m = await import("file:///ABS/PATH/dsh/menu/actions.mjs");
await m.capabilities(cua);                       // sessionLocked 必须为 false
const { app, windows } = await m.chrome(cua);     // 仅找已运行的 Chrome，不启动
const w = m.pickWindow(windows, "美团");          // 必须唯一（isOnScreen 且标题含字串）
const session = m.createSession({ app, window: w, deadline, permit });
// deadline 是绝对毫秒时间戳；permit 是本轮即时许可回调，必须返回 true。
let snap = await session.observe();               // 新 AX 树；绑定窗口并与 getWindows 核对
const btn = session.find(snap, {role: "AXButton", name: "查询"}); // role+name 精确且唯一
await session.invoke(snap, btn);                  // 输入即消耗快照，随后必须重新 observe
snap = await session.observe();
```

- `observe` 每次都重新 `getWindows`：目标 windowId 唯一存在、appName 不变、
  `isOnScreen===true` 且 `onCurrentSpace===true`；fresh app-level tree 中唯一 AXWindow 的
  标题+边界须与目标 descriptor 吻合，且没有别的窗口也吻合。否则失败关闭。
- `find(snapshot,{role|roles,name})` 只在当前快照解析带 `[id]` 的节点；要求 role+name
  命中**恰好一个**，且该 id 在树中只出现一次。不是 `tree.includes(id)` 子串判断。
- `invoke / set / perform` 的入口在**第一次 await 前**把旧快照作废（即使 permit 拒绝、
  过期、窗口变化或 API 抛错也不能再用）。每次输入前都检查：快照同一性 → 本轮
  `permit(...)` 必须当场返回 true（回调收到 windowId/deadline/role/name）→ `now()<deadline`
  → 重新 `getWindows` 的窗口/可见性 → 该精确控件的 id 唯一且 role/name 未变
  → 调 `app.invoke/setValue/performAction` 并检查返回 `dispatched===true`。非 true 即拒绝。
  `perform` 还要求 `action` 在观测到的 `actions` 数组里。失败后必须重新 observe。
- 不再导出 `openDocumentedUrl`、`observe(win)`、`clickObserved` 等旧接口；没有前台
  导航能力时宁可不做，不连续发按键。
  若同一个 `cua_run_code` 进程此前已导入旧版，请用 cache-bust 查询串
  `await import("file:///.../actions.mjs?fresh=" + Date.now())` 再取新导出。
- 页面复用：`selectSingleStore(session,{snapshot,storeName,open,clear,option,confirm,verify})`
  在每次动作后自己重新 observe，按上面精确唯一规则依次开控件、清残留、选唯一选项、确认；
  最后要求页面读回含该店（可传 `verify(tree,snapshot)`）。找不到唯一选项就失败关闭。
  `setWindowReadback(session,{snapshot,fields:[{name,role,value}]})` 逐个 set 并重新观察，
  最后要求每个 `AXTextField` 的 `= "value"` 读回都精确等于目标（日期/秒级时间/筛选值）。
  `diffReadback(expected, actual)` 返回差异路径；`nextScopeReadback(previous, current,
  allowed=["date","window","partial"])` 只允许白名单字段变化且必须确有变化（同一来源
  dataset 不变），其它店铺/账号/筛选差异即拒——用于“同一来源下一范围”。
- 下载目录：`inventory(dir)` 只读目录元数据；`newFiles` 排除 `.` 开头及
  `.crdownload/.download/.part/.partial/.tmp/.temp/.filepart` 传输中临时文件；
  `waitForNewFile` 要求**连续两次**观察的 name+inode+mtimeMs+size 完全相同且 size>0
  才返回 new_file（多文件与超时分别 ambiguous/pending）。绝不删/改名/猜最新文件。
  点击前必须先 `inventory(dir)` 记基线；等不到时先查下载清单原任务，不能重点击。

逐来源步骤（详见各 `skills/smedc-download-meituan-*/SKILL.md`）：

1. 从 `plan.build` 取 ready item，确认冻结日期、来源店、账号/集团与**冻结**
   `weeklyUpdates`（不要只信 item.weeklyUpdate，重复或 confirmed 的 frozen 行必拒）。
2. 操作者手工打开来源页，`session.observe()` 后确认标题是本来源标题之一。
3. 读回 账号/集团/门店全名/日期与完整筛选，写 observation（筛选未知或收窄→阻塞）。
4. 读全量条数并回写 observation 的 `rowCount` 与 `page.rowCount`（仅写顶层不够）；
   `loading=true`/查询未完成/只读当前页/当前页条数 → 不能当全量。零条必须有同一完成页面
   的 `page.rowCount=0`、`emptyResult=true`、`rowCount=0`，且只能 item/coupon。
5. 点击前 `inventory(dir)` 记基线；在同一快照里 `session.find` 精确唯一控件，只触发一次
   导出；`waitForNewFile(dir, before)` 等唯一稳定新文件（外等待至少 60 秒）。
   转下载清单时先定位**本次**任务 ID/范围/时间，完成后再点该行下载；任务未完成或点击
   结果不明只记录待续并先查原任务与下载，**不得重点击**。
6. 落盘用新的私有目录与原件名；`verify(..., observation)`，保留 `codes` 和
   `verification_evidence`。拒绝就保留原件并报告，不编辑/改名/拼表。

测试：`node --test dsh/menu/actions.test.mjs`（10 项 Node 模拟，无真实桌面）；
`python -m unittest discover -s dsh/tests` 还通过
`test_menu_sources_actions.py` 自动调用这组 Node 模拟。

## 逐来源验收卡

| 来源 | 页面/标题 | 日期与筛选读回 | 计数与原件 |
| --- | --- | --- | --- |
| item_sales | 菜品销售明细（品项销售明细）；`/report/dishSaleDetail` | 一个完整营业日；菜品类型=单品+套餐明细，销售方式=销售+退菜，品项类型=菜品(含关联做法、加料、餐盒)，其余所有 | 页面根行数 `rowCount`；一条订单可多行、同单加菜保留；零条只允许 `emptyResult+rowCount=0` |
| coupon_redemptions / _partial | 团购核销明细（新）；`/report/dpaas-report-groupVerify` | 用核销/撤销时间不是营业日；操作类型=消费+撤销；完整日 00:00:00–23:59:59；尾段结束=observedAt−1s | 页面根行数 `rowCount`；`partial` 与冻结一致；完整/尾段/零条分别取证 |
| store_dish_catalog | 门店数据导出；`/web/operation/goods/multi-poi-goods-export` | 周检 due/failed；实际观测日；全部售卖状态、全部类型、20 项字段 | 「菜品」23 列+「套餐」14 列；按店逐份，不拼；有查询总数填 `rowCount`，否则 `export.listedStores` |
| store_cost_cards | 供应链 → 门店成本卡设置；URL 未记录，不猜 | 周检 due/failed；机构只选此店；实际观测日；堂食菜品、配置状态全部、删除否、展示临时菜是 | `pageSkuCount` 必填；文件精确 `来源店名MMDD-成本卡导出.xlsx`、单表命 stem 前 31 字；33 列 |

## 本机能力与尚未实测（必须如实记录）

- `cua.getCapabilities()` 本轮实测：macOS，accessibility/screenRecording=true，
  sessionLocked=false，`systemInput=true`，`keyboard=['app']`，`browser=false`；
  cua 对象方法为 `getCapabilities/listApps/findApps/getState/getApp`。**没有**浏览器
  DOM/evaluate、下载事件 hook、浏览器自带 download 拦截或自动设保存目录的接口。
  公开 API 无焦点字段；本模块不使用 app 级键盘、不调用 activate，也不提供导航自动化。
  使用已核实的 Chrome 窗口和业务技能列出的入口。仅在当前宿主支持应用级 AX 且能绑定目标窗口时走这条路径。
- 因此下载只能由 `inventory`/`waitForNewFile` 观察目录，并配合页面下载清单的可见
  accessibility 文本；原生保存面板也是在目标窗口的 fresh app-level AX 树里用
  `session.find/set/invoke` 处理（set 后必须重新 observe 并读回值），确认目录与文件名
  属于本轮；本模块不自动确认覆盖。
  §5.3 的专用 run 目录、期望捕获与清理仍由 05a/06b 的工作区代码负责。
- 本目录动作代码**未在本轮接触任何真实美团页面**（不允许动真实桌面/业务）。标题、
  筛选、计数与 URL 来自现行配套 SKILL 及其导出条件行；真实页面的无障碍 label、iframe
  归属、保存面板与行列滚动尚未实测。若实测 label 不同，记录差异并阻塞该来源，不要
  猜控件；这不是“网页已通过”。来源字段与文件校验已用合成原件跑通（见测试）。
- `store_cost_cards` 的 URL 未在 SKILL 给出，`SOURCES.store_cost_cards.url = null`；
  需通过页面菜单进入。账号/集团/门店映射来自冻结 `frozen`，不读取 Cookie 或凭据。
- 本机 `python3` 是 3.9（无 `tomllib`）；用宿主发现的 Python 3.12 运行：
  `python3 -m unittest dsh.tests.test_menu_sources -v`。
  测试全为临时目录里的合成 XLSX，不出仓库、不调用网络和业务工具。
