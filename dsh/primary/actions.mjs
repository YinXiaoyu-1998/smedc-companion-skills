// Business-specific page actions for the six primary sources, on top of the
// shared dsh/page/dsh_page.mjs adapter.  This file does NOT navigate by
// setting a URL, does NOT use app keyboard, and does NOT pick "the first"
// window.  A caller supplies an explicit windowId; every input re-reads the
// current window list and a fresh accessibility tree, and calls a caller's
// one-shot permit function synchronously inside DshPage.
//
// Use inside cua_run_code (after integration provides dsh/page/dsh_page.mjs):
//   const a = await import('/ABS/REPO/dsh/primary/actions.mjs');
//   const s = await a.createSourceSession({cua, appId: 'com.google.Chrome',
//         windowId: '<id from app.getWindows() chosen by the caller>',
//         deadline: Date.now() + 10 * 60 * 1000, permit: () => budget.ok()});
//   await a.enterSource(s, 'business');        // read-only or one menu click
//   const nodes = await s.observe();           // window is re-checked first
//   inspect(a.filterReadback(nodes, 'business'));
//
// The macOS public CUA API has no active/frontmost-window flag.  A session
// therefore proves "this window" with its exact windowId and bounds and its
// current isOnScreen/onCurrentSpace state, and proves a control with a fresh
// tree node.  For text input it also requires node.focused === true; text is
// written only through valueWritable fields.  There is no keyboard fallback.

import {
  DshPage, PageError, findNodes, findUnique, checkCapabilities,
} from "../page/dsh_page.mjs";

export { PageError };

export const SOURCE_STEPS = {
  business: {
    menu: ["报表中心", "自助营业取数"], marker: "自助营业取数",
    scheme: "全量数据",
    filters: { 退单状态: "全部", 订单分类: "全部", 订单来源: "全部" },
    url: "https://pos.meituan.com/web/operation/main#/",
  },
  dishes: {
    menu: ["报表中心", "自助菜品取数", "菜品主题分析"], marker: "菜品主题分析",
    scheme: "全量菜品",
    filters: { 订单分类: "全部", 订单来源: "全部" },
    url: "https://pos.meituan.com/web/operation/main#/",
  },
  in_store_orders: {
    menu: ["报表中心", "营业报表", "店内订单明细"], marker: "店内订单明细",
    filters: { 日期口径: "营业日期", 订单状态: "已结账" },
    url: "https://pos.meituan.com/web/report/orderList#/rms-report/orderList",
  },
  takeaway_orders: {
    menu: ["报表中心", "平台外卖订单明细"], marker: "平台外卖订单明细",
    filters: { 日期口径: "营业日期", 订单集合: "有效订单", 订单状态: "全部", 订单来源: "全部", 订单形式: "全部", 退单标识: "全部", 只看含退款订单: "否" },
    url: "https://pos.meituan.com/web/report/orderListWM#/rms-report/orderListWM",
  },
  combo_sales: {
    menu: ["报表中心", "营业报表", "套餐销售统计"], marker: "套餐销售统计",
    filters: {
      统计方式: "套餐明细", 按门店统计: "是", 显示菜品规格: "是",
      同名菜品合并统计: "否", 菜品分类: "全部", 菜品名称: "全部",
      订单分类: "全部", 菜品下单来源: "全部",
    },
    url: "https://pos.meituan.com/web/report/pack-sale#/rms-report/pack-sale",
  },
  delivery_ledger: {
    menu: ["供应链", "门店收货单"], marker: "门店收货单",
    filters: { 日期口径: "收货日期", 单据状态: "已收货" },
    batchExport: "批量导出单据明细", clearSelection: "清空",
  },
};

export const MANIFEST_URL =
  "https://pos.meituan.com/web/fe.rms-portal/rms-report.html#/rms-report/promiseDownload";

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function requirePermit(permit) {
  if (typeof permit !== "function") throw new PageError("permit_function_required");
  return permit;
}

export function describeWindow(row) {
  const b = row?.bounds;
  return {
    windowId: row.windowId, appName: row.appName ?? null, title: row.title ?? "",
    bounds: b ? [b.x, b.y, b.width, b.height] : null,
  };
}

function sameBounds(actual, expected) {
  if (!expected) return true;
  if (!actual) return false;
  return Number(actual.x) === Number(expected[0]) && Number(actual.y) === Number(expected[1])
    && Number(actual.width) === Number(expected[2]) && Number(actual.height) === Number(expected[3]);
}

/**
 * Re-read the live window list immediately before an observation or input.
 * Exactly one row must still carry the chosen windowId, the same app and
 * bounds, and be on screen and on the current Space.  Never activates.
 */
export async function assertTargetWindow(app, target) {
  const windows = await app.getWindows();
  if (!Array.isArray(windows)) throw new PageError("windows_unavailable");
  const hits = windows.filter((row) => row.windowId === target.windowId);
  if (hits.length !== 1) {
    throw new PageError(hits.length ? "target_window_ambiguous" : "target_window_gone");
  }
  const row = hits[0];
  if (target.appName !== null && row.appName !== target.appName) {
    throw new PageError("target_app_changed");
  }
  if (row.isOnScreen !== true || row.onCurrentSpace === false) {
    throw new PageError("target_window_not_visible");
  }
  if (!sameBounds(row.bounds, target.bounds)) throw new PageError("target_window_changed");
  return row;
}

/**
 * Build one guarded session for an explicitly chosen window.  The caller
 * supplies deadline (epoch ms) and a permit FUNCTION that is consulted at the
 * instant of every input; booleans are rejected.  The initial choice is not
 * made here: pass a windowId the caller has inspected.
 */
export async function createSourceSession({
  cua, appId, windowId, deadline, permit, now = () => Date.now(),
}) {
  if (!Number.isFinite(deadline) || deadline <= now()) {
    throw new PageError("deadline_required");
  }
  requirePermit(permit);
  const checked = checkCapabilities(await cua.getCapabilities());
  if (!checked.ok) throw new PageError("capabilities_not_ok", checked.problems.join(","));
  const app = await cua.getApp(appId);
  const windows = await app.getWindows();
  const hits = windows.filter((row) => row.windowId === windowId);
  if (hits.length !== 1) {
    throw new PageError(hits.length ? "target_window_ambiguous" : "target_window_gone");
  }
  const row = hits[0];
  if (row.isOnScreen !== true || row.onCurrentSpace === false) {
    throw new PageError("target_window_not_visible");
  }
  const win = await app.getWindow(windowId);
  const page = new DshPage({ win, app, now });
  const target = describeWindow(row);
  const gate = (node) => now() < deadline && permit(node) === true;

  function permitFor(override) {
    if (override === undefined) return gate;
    requirePermit(override);
    return (node) => gate(node) && override(node) === true;
  }

  function spec(name, options) {
    if (/^(确认)?(收货|撤销收货|返货|批量收货)$/.test(name))
      throw new PageError("write_forbidden");
    const out = { name };
    if (options.role) out.role = options.role;
    return out;
  }

  async function observe(options = {}) {
    await assertTargetWindow(app, target);
    return page.observe(options);
  }

  async function invoke(name, options = {}) {
    const pp = permitFor(options.permit);
    await assertTargetWindow(app, target);
    const nodes = await page.observe(options.observe ?? {});
    const node = findUnique(nodes, spec(name, options));
    return page.invoke(node, { permit: pp });
  }

  async function click(name, options = {}) {
    const pp = permitFor(options.permit);
    await assertTargetWindow(app, target);
    const nodes = await page.observe(options.observe ?? {});
    const node = findUnique(nodes, spec(name, options));
    return page.click(node, { permit: pp });
  }

  async function setFocusedValue(name, value, options = {}) {
    const pp = permitFor(options.permit);
    await assertTargetWindow(app, target);
    const nodes = await page.observe(options.observe ?? {});
    const node = findUnique(nodes, spec(name, options));
    if (node.focused !== true) throw new PageError("control_not_focused");
    if (node.valueWritable !== true) throw new PageError("control_not_value_writable");
    return page.setValue(node, value, { permit: pp });
  }

  async function waitForText(text, options = {}) {
    const timeoutMs = options.timeoutMs ?? 15000;
    const intervalMs = options.intervalMs ?? 1000;
    const until = Math.min(deadline, now() + timeoutMs);
    for (;;) {
      const nodes = await observe(options.observe);
      if (findNodes(nodes, { name: text }).length) return nodes;
      if (now() >= until) throw new PageError("text_not_visible: " + text);
      await sleep(Math.min(intervalMs, Math.max(0, until - now())));
    }
  }

  return {
    app, win, descriptor: target, page, deadline, now, gate, observe, invoke, click,
    setFocusedValue, waitForText,
  };
}

export function nodeText(node) {
  const value = node.value === null || node.value === undefined ? "" : String(node.value);
  const extra = [node.attrs?.help, node.attrs?.description, node.attrs?.placeholder]
    .filter((item) => typeof item === "string").join(" ");
  return [node.name ?? "", value, extra].join(" ").trim();
}

/** Read-only hint; the actual observation.query.filters still needs transcription. */
export function filterReadback(nodes, dataset) {
  const step = SOURCE_STEPS[dataset];
  if (!step) throw new PageError("unknown_source");
  const hay = nodes.map(nodeText).join("\n");
  const missingKeys = [], missingValues = [];
  for (const [key, value] of Object.entries(step.filters)) {
    if (!hay.includes(key)) missingKeys.push(key);
    if (!hay.includes(value)) missingValues.push(value);
  }
  const lines = nodes.map(nodeText).filter((text) => text
    && Object.keys(step.filters).some((key) => text.includes(key)));
  return { complete: missingKeys.length === 0 && missingValues.length === 0,
    missingKeys, missingValues, lines: lines.slice(0, 80) };
}

/**
 * If a selected query is complete, the page exposes its own total (or an
 * explicit 暂无数据).  Loading text always wins; never turn it into zero.
 */
export function queryReadback(nodes) {
  const hay = nodes.map(nodeText).join("\n");
  const loading = /加载中|查询中|正在加载|正在查询/.test(hay);
  let totalRows = null;
  const total = /(?:共|合计|总计|查询结果)\s*[：:（(]?\s*([0-9][0-9,]*)\s*(?:条|笔|单|行)?/.exec(hay)
    ?? /([0-9][0-9,]*)\s*(?:条|笔)\s*(?:记录|数据)?/.exec(hay);
  if (total) totalRows = Number(total[1].replaceAll(",", ""));
  if (totalRows === null && /暂无数据|暂无记录|无数据|没有找到/.test(hay)) totalRows = 0;
  return { loading, totalRows, completed: !loading && totalRows !== null };
}

/** Two consecutive readbacks, at least intervalMs apart, must agree. */
export async function stableQueryReadback(session, { intervalMs = 800 } = {}) {
  const first = await session.observe();
  const one = queryReadback(first);
  if (one.loading || !one.completed) throw new PageError("query_not_ready");
  await sleep(intervalMs);
  const second = await session.observe();
  const two = queryReadback(second);
  if (two.loading || !two.completed) throw new PageError("query_not_ready");
  if (one.totalRows !== two.totalRows) throw new PageError("query_not_stable");
  const reads = [
    { loading: false, completed: true, totalRows: one.totalRows },
    { loading: false, completed: true, totalRows: two.totalRows },
  ];
  return { stable: true, totalRows: one.totalRows, reads,
    query: { loading: false, completed: true, totalRows: one.totalRows } };
}

/**
 * One menu navigation step.  If the source marker is already visible this is
 * a read-only "already".  Otherwise exactly one visible menu control is
 * invoked (fresh tree + window guard + one-shot permit).  Only when no menu
 * label exists may the caller's own navigate callback (receives no
 * credential) be used; this module never sets a URL and never presses keys.
 */
export async function enterSource(session, dataset, { navigate = null } = {}) {
  const step = SOURCE_STEPS[dataset];
  if (!step) throw new PageError("unknown_source");
  const nodes = await session.observe();
  if (findNodes(nodes, { name: step.marker, actionable: false }).length) {
    return { status: "already" };
  }
  for (const label of [...step.menu].reverse()) {
    const hits = findNodes(nodes, { name: label });
    if (hits.length > 1) throw new PageError("menu_ambiguous: " + label);
    if (hits.length === 1) {
      await session.invoke(label);
      return { status: "dispatched", label };
    }
  }
  if (typeof navigate === "function" && step.url) {
    await assertTargetWindow(session.app, session.descriptor);
    if (session.page.uncertain) throw new PageError("reconcile_required");
    session.page.assertPermit(session.gate);
    session.page.invalidate();
    await navigate(step.url);
    return { status: "navigated", via: "caller" };
  }
  throw new PageError("source_entry_not_found: " + dataset);
}

/** Choose the named saved-query scheme only when it is the current control. */
export async function chooseScheme(session, dataset) {
  const step = SOURCE_STEPS[dataset];
  if (!step?.scheme) throw new PageError("no_scheme_step");
  return session.invoke(step.scheme);
}

/** Delivery ledger: parse the current "已选 N" readback. */
export function ledgerSelection(nodes) {
  const hay = nodes.map(nodeText).join("\n");
  const match = /已选\s*[：:]?\s*([0-9][0-9,]*)/.exec(hay);
  return { selected: match ? Number(match[1].replaceAll(",", "")) : null,
    selectedText: match ? match[0] : null };
}

export async function readLedgerSelection(session) {
  return ledgerSelection(await session.observe());
}

/** Require the selected count to equal the current page count (no silent gap). */
export async function assertLedgerSelection(session, expected) {
  if (typeOf(expected) !== "number") throw new PageError("expected_count_required");
  const selection = await readLedgerSelection(session);
  if (selection.selected !== expected) throw new PageError("ledger_selected_mismatch");
  return selection;
}

export async function clearLedgerSelection(session) {
  const step = SOURCE_STEPS.delivery_ledger;
  return session.invoke(step.clearSelection);
}

function typeOf(value) {
  return typeof value;
}
