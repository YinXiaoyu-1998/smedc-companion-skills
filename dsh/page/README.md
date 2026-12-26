# DSH 营业表页面动作（dsh/page）

此处涵盖通用控件与营业表（自助营业取数）。所有测试全合成，**没有在真实
美团页面或真实桌面上运行**。入口是 `dsh_page.mjs`；营业表语义 helper 在
`business_actions.mjs`。调用发生在 DSH `cua_run_code` 中，只使用公开的
`cua` API：`cua.getCapabilities()`、`cua.listApps()`、`cua.getApp()`、
`app.getWindows()`、`app.getWindow(windowId)`、`window.getAccessibilityTree()`、
`window.invoke()`、`window.click()`、`window.setValue()`、
`window.performAction(elementId, action)`、`window.scroll()`；macOS 的键盘
只在 `cua.getCapabilities().keyboard` 含 `app` 时由 app 对象提供
`app.pressKey` / `app.typeText`。不调用不存在的 DOM/Playwright 接口。

## 最小调用

```js
const { DshPage, findUnique, browserWindowCandidates, checkCapabilities } =
  await import("file:///ABS/PATH/dsh/page/dsh_page.mjs");
const caps = await cua.getCapabilities();
if (!checkCapabilities(caps).ok) throw new Error("host capability gate");
const app = await cua.getApp("com.google.Chrome");
const rows = browserWindowCandidates(await app.getWindows());  // 可见且 title 含「美团管家」
if (rows.length !== 1) throw new Error("美团管家窗口不唯一/不可见");
const page = new DshPage({ win: app.getWindow(rows[0].windowId), app });
await page.observe();
const { runPermit } = await import("file:///ABS/PATH/dsh/page/permit.mjs");
const { clickQuery } = await import("file:///ABS/PATH/dsh/page/business_actions.mjs");
const permit = runPermit(RUN, runJson.runId, stopAtMs, scopeId);
await clickQuery(page, { permit });
await page.observe();                     // 每次输入后必须重新读取
```

## 输入安全

仅限隔离回放。输入前必须核实当前范围已开始。用 clickQuery 识别唯一可用的 AXButton，完整名称只接受「查询」和「search 查询」。动作层拒绝更新或保存方案、收货、未列入允许范围的按钮，禁止直接调用宿主绕过。

- `permit` **必须是回调**，在真正调用窗口方法之前的同一调用内执行，返回值
  必须严格 `=== true`。常量 `true`、`Promise<false>`、异步函数、`1`/`"true"`
  全部拒绝（`permit_callback_required` / `permit_async_not_allowed` /
  `input_permit_denied`），拒绝时不会调用窗口方法。
- 元素 id 只绑定**最近一次 `observe()` 的 node 对象**。复制一个
  `{...node, observation: page.epoch}` 的伪造对象会被 `invalid_node_reference`
  拒绝；上一轮 observation 的 node 在重新 `observe()` 之后再用来
  `stale_observation`。不保存 id 到跨会话文件。
- `performAction(node, action)` 只允许执行该 node 的 `actions` 中当次
  observation 实际列出的动作（`Press` 或 `AXPress`）；不在列表一律
  `action_not_advertised`。
- **应用级全局键盘/文本输入默认不可用**：`cua.getState()` 实测只返回
  `{apps,browsers}`（没有焦点字段），`CuaWindowInfo` 也只有 windowId/appName/
  title/bounds/isOnScreen/onCurrentSpace。因此 `DshPage` 只在构造时传入
  `assertFocus` 回调、并且该回调在同一调用返回 `true` 时，才放行 app 级
  `pressKey`/`typeText`；否则抛 `global_input_focus_unproven` 或
  `global_input_focus_denied`。同时还要求 `observe()` 时记录的
  `win.windowId` 没有变化。**不能证明焦点时请使用窗口定向的 `invoke` /
  `performAction` / `setValue`，不要用 app 级键盘。** 真实会话默认没有传入
  `assertFocus`（公开 API 无可靠焦点读回）。
- 输入抛异常或结果不明 → `page.uncertain` → 以后所有输入都
  `reconcile_required`；`observe()` 允许读，`page.reconcile(true)` 只在外部已经
  核对原结果后才可调用。只有 `{dispatched:false}` 或 `not_dispatched` 可证明
  没派发，才允许重新观察后换方法；不做自动重试。
- `enterBusinessReport(page, {permit, navigate})` 的导航回调也必须先由
  `page.assertPermit(permit)` 当场通过，且只接受
  `https://pos.meituan.com/...`；调用前 `page.invalidate()`，导航后必须
  `observe()`。回调抛错也会进入 uncertain。

## 营业表 helper（均在 `business_actions.mjs`）

| 动作 | 入口 | 说明 |
| --- | --- | --- |
| 日期范围 | `setBusinessDateRange(page,{start,end,permit})` | 要求 `YYYY-MM-DD` 且 start≤end；只操作命名为 开始日期/结束日期 的可写字段（或唯一 营业日期 字段）。每次 `setValue` 后重新观察并读回；**start / end 两边分别核对**。同一控件两次仍无变化即 `date_set_no_progress`。 |
| 读日期 | `readBusinessDates(page)` | 从最新观察读取起止日期；读不到 `date_value_unreadable`。 |
| 指标 | `ensureMetrics(page,{fields,permit})` | 用最新 AXCheckBox/AXRadioButton/AXMenuItem，优先 `performAction("Press")`，否则 `invoke`；缺字段 `metric_field_missing`，两次仍未被选中 `metric_selection_no_progress`，最终选中集合不符 `metric_selection_mismatch`。 |
| 滚动选店 | `selectStoresByScrolling(page,{expected,permit,maxScrolls,scrollPoint?,lines?})` | 先「清空」→ 选当前可见的期望店 → `page.scroll`（`AXScrollArea` bounds 中心或调用者给的 `scrollPoint`，`deltaLinesY=-N`，-10..10）→ 重新 observe。两次滚动同一快照即 `store_list_no_progress`；选完核对无多余选中、`已选N个`（若页面给）与确认按钮「确定」。 |
| 刷新读回 | `refreshBusinessReadback(page,{permit,readState,sleep?,waitMs?,maxReads?})` | 点一次「查询」→ 反复只读 observe，直到 `readState(nodes,page).settled===true`。连续两次状态完全相同立即 `readback_no_progress`，绝不无限等。 |
| 下载清单 | `uniqueNewDownloadRow({rows,taskIds,priorTaskIds,label,dateRange?})` | `rows` 必须为宿主给的结构化行 `{taskId,label,dateRange,status}`。`taskIds` 当前全集 − `priorTaskIds` 恰好 1 个新 ID；必须有且只有一行 `taskId` 等于该新 ID 且 `status==="导出完成"`。别的行写着导出完成不算；行缺 taskId `download_row_task_unbound`；多个新 ID `download_new_item_ambiguous`。 |
| 保存面板 | `assertSavePanel(panel,parent,expectedAppName?)` | 拒绝只给 panel：必须同时有 parent。核对 appName 相同、非同一窗口；若 panel 带 `parentWindowId` 必须等于 parent.windowId；否则要求 panel bounds 在 parent bounds 内，否则 `save_panel_parent_unproven`。 |
| 保存面板写文件名 | `saveWithNativePanel(panelPage,{filename,permit,panel,parent})` | 要求系统明确提供父窗口 ID，只有几何位置不允许保存。定位最新观察的唯一可写名称字段，setValue 后重新观察核对；发现 `替换/覆盖/已存在/replace` 立即 `save_panel_overwrite_prompt`（不自动覆盖）；点击唯一「存储/保存/Save」。不改目录、不点覆盖。 |

注意：`AX` details 的 bounds 是宿主给出的原生坐标；若与 DSH `window.scroll`
要求的截图局部坐标有偏差，请通过 `scrollPoint` 传入刚刚截图后确认的窗口内
坐标。没有真实页面验证前不要假设它直接可用。

## 测试

```sh
node --test dsh/page/tests/page.test.mjs
node --test dsh/page/tests/business-actions.test.mjs   # page.test.mjs 也 import 它
```

`page.test.mjs` 覆盖 AX 文本解析、歧义、观察 epoch、严格 permit、伪造 node、
unknown/reconcile、not_dispatched、导航许可、键盘焦点门；
`business-actions.test.mjs` 覆盖日期两边/无进展、指标、滚动选店/无进展、
刷新读回无进展、按 task ID 绑定下载行、保存面板父子证明。

## 未验限制

- 没有真实美团页面、真实 Chrome 窗口、真实桌面或 MCP 操作。标签（开始日期、
  结束日期、清空、确定、查询、导出等）来自官方营业下载技能的页面用语；
  `AXScrollArea` 中心滚动点、日期控件是否接受 `setValue`、指标复选框的
  实际 role 需要在干净会话只读演练中核对。
- 单字段「营业日期」范围输入只尝试 `start 至 end` 文本并立即读回，若页面
  格式不同会报 `date_readback_mismatch`/`date_value_unreadable`，不猜格式。
- 公开 cua 没有焦点读回，所以 app 级键盘默认被拒；这是有意的安全默认值。
- 07/08 的其他来源页面动作不在本目录。
