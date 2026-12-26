import test from "node:test";
import assert from "node:assert/strict";

import { DshPage, findUnique, PageError, parseAccessibilityTree } from "../dsh_page.mjs";
import {
  enterBusinessReport, setBusinessDateRange, readBusinessDates, ensureMetrics,
  readMetricSelection, selectStoresByScrolling, refreshBusinessReadback,
  uniqueNewDownloadRow, assertSavePanel,
} from "../business_actions.mjs";

class SimpleWin {
  constructor(tree, { windowId = "win-1" } = {}) {
    this.windowId = windowId; this.tree = tree; this.calls = [];
  }
  async getAccessibilityTree() { this.calls.push("observe"); return this.tree; }
  async invoke(id) { this.calls.push(["invoke", id]); return { dispatched: true }; }
  async click(id) { this.calls.push(["click", id]); return { dispatched: true }; }
  async setValue(id, value) { this.calls.push(["setValue", id, value]); return { dispatched: true }; }
  async performAction(id, action) { this.calls.push(["action", id, action]); return { dispatched: true }; }
  async scroll(options) { this.calls.push(["scroll", options]); return { dispatched: true }; }
}

const BASE = ['- AXWindow "美团管家"', '  - [1] AXButton "查询" actions=["Press"]'].join("\n");

test("permit must be a callback returning strict true in the same call", async () => {
  const win = new SimpleWin(BASE);
  const page = new DshPage({ win });
  await page.observe();
  const node = findUnique(page.nodes, { name: "查询" });
  for (const bad of [true, { permit: true }, () => false, async () => false, () => 1, () => "true"]) {
    await assert.rejects(() => page.invoke(node, { permit: bad.constructor === Object ? bad : { permit: bad } }),
      (e) => ["permit_callback_required", "permit_async_not_allowed", "input_permit_denied"].includes(e.code));
  }
  assert.equal(win.calls.filter((c) => c !== "observe").length, 0);
  await page.invoke(node, { permit: () => true });
  assert.equal(win.calls.filter((c) => Array.isArray(c) && c[0] === "invoke").length, 1);
});

test("a forged node copy is rejected even with a valid id and epoch", async () => {
  const win = new SimpleWin(BASE);
  const page = new DshPage({ win });
  await page.observe();
  const real = findUnique(page.nodes, { name: "查询" });
  const forged = { ...real, observation: page.epoch };
  await assert.rejects(() => page.invoke(forged, { permit: () => true }),
    (e) => e.code === "invalid_node_reference");
  assert.equal(win.calls.filter((c) => Array.isArray(c)).length, 0);
  await page.invoke(real, { permit: () => true });
});

test("app-scope keyboard is refused until a same-call focus witness + permits pass", async () => {
  const win = new SimpleWin(BASE);
  const keys = [];
  const app = { async pressKey(k, m) { keys.push([k, m]); return { dispatched: true }; } };
  let focus = false;
  const page = new DshPage({ win, app, assertFocus: () => focus });
  await page.observe();
  await assert.rejects(() => page.pressKey("l", ["command"], { permit: () => true }),
    (e) => e.code === "global_input_focus_denied");
  assert.equal(keys.length, 0);
  const noWitness = new DshPage({ win, app });
  await noWitness.observe();
  await assert.rejects(() => noWitness.pressKey("l", ["command"], { permit: () => true }),
    (e) => e.code === "global_input_focus_unproven");
  focus = true;
  await page.pressKey("l", ["command"], { permit: () => true });
  assert.deepEqual(keys, [["l", ["command"]]]);
});

test("navigation callback cannot bypass a checking permit and invalidates the old tree", async () => {
  const win = new SimpleWin(BASE);
  const page = new DshPage({ win });
  await page.observe();
  let navigated = 0;
  const navigate = async () => { navigated += 1; return { dispatched: true }; };
  await assert.rejects(() => enterBusinessReport(page, { permit: true, navigate }),
    (e) => e.code === "permit_callback_required");
  await assert.rejects(() => enterBusinessReport(page, { permit: () => false, navigate }),
    (e) => e.code === "input_permit_denied");
  assert.equal(navigated, 0);
  await enterBusinessReport(page, { permit: () => true, navigate });
  assert.equal(navigated, 1);
  assert.equal(page.dirty, true);
  await assert.rejects(() => page.invoke(findUnique(page.nodes, { name: "查询" }), { permit: () => true }),
    (e) => e.code === "stale_observation");
  await page.observe();
  await assert.rejects(() => enterBusinessReport(page, { permit: () => true, navigate,
    url: "https://evil.example/" }), (e) => e.code === "navigation_host_not_allowed");
});

test("a completed row counts only when bound to the unique new task id", () => {
  const base = { label: "营业分组表", dateRange: "2026-12-27" };
  // An unrelated old completed row must not vouch for the new incomplete row.
  assert.throws(() => uniqueNewDownloadRow({
    rows: [{ ...base, taskId: "old", status: "导出完成" }, { ...base, taskId: "new", status: "生成中" }],
    taskIds: ["old", "new"], priorTaskIds: ["old"], label: "营业分组表", dateRange: "2026-12-27",
  }), (e) => e.code === "download_new_row_not_verified");
  // Rows without a task id are unusable even when they say 导出完成.
  assert.throws(() => uniqueNewDownloadRow({
    rows: [{ ...base, status: "导出完成" }], taskIds: ["new"], priorTaskIds: [], label: "营业分组表",
  }), (e) => e.code === "download_row_task_unbound");
  // Exactly one new id and its own completed row succeed.
  const ok = uniqueNewDownloadRow({
    rows: [{ ...base, taskId: "new", status: "导出完成" }],
    taskIds: ["old", "new"], priorTaskIds: ["old"], label: "营业分组表", dateRange: "2026-12-27",
  });
  assert.equal(ok.taskId, "new");
  assert.throws(() => uniqueNewDownloadRow({
    rows: [{ ...base, taskId: "new", status: "导出完成" }],
    taskIds: ["old", "new", "third"], priorTaskIds: ["old"], label: "营业分组表",
  }), (e) => e.code === "download_new_item_ambiguous");
});

test("native save panel requires the parent window link or containing geometry", () => {
  const parent = { windowId: "p", appName: "Google Chrome", bounds: [0, 0, 1000, 800] };
  const panel = { windowId: "s", appName: "Google Chrome", bounds: [100, 100, 400, 300] };
  assert.equal(assertSavePanel(panel, parent, "Google Chrome").windowId, "s");
  assert.throws(() => assertSavePanel(panel), (e) => e.code === "save_panel_parent_required");
  assert.throws(() => assertSavePanel(panel, { ...parent, appName: "Finder" }),
    (e) => e.code === "save_panel_wrong_app");
  assert.throws(() => assertSavePanel({ ...panel, parentWindowId: "x" }, parent),
    (e) => e.code === "save_panel_wrong_parent");
  assert.throws(() => assertSavePanel({ ...panel, bounds: [900, 900, 400, 300] }, parent),
    (e) => e.code === "save_panel_parent_unproven");
  assert.throws(() => assertSavePanel({ ...panel, windowId: "p" }, parent),
    (e) => e.code === "save_panel_is_parent");
});

class DateWin extends SimpleWin {
  constructor() { super(""); this.start = "2026-12-01"; this.end = "2026-12-01"; this.freeze = false; }
  async getAccessibilityTree() {
    this.tree = ['- AXWindow "美团管家"',
      `  - [21] AXTextField "开始日期" value="${this.start}" valueWritable=true`,
      `  - [22] AXTextField "结束日期" value="${this.end}" valueWritable=true`].join("\n");
    return this.tree;
  }
  async setValue(id, value) {
    this.calls.push(["setValue", id, value]);
    if (this.freeze) return { dispatched: true };
    if (id === "21") this.start = value; else this.end = value;
    return { dispatched: true };
  }
}

test("date range sets both ends, reads both, and stops after two attempts without progress", async () => {
  const win = new DateWin();
  const page = new DshPage({ win });
  await page.observe();
  assert.deepEqual(readBusinessDates(page), { start: "2026-12-01", end: "2026-12-01" });
  const result = await setBusinessDateRange(page, { start: "2026-12-27", end: "2026-12-27",
    permit: () => true });
  assert.deepEqual(result, { start: "2026-12-27", end: "2026-12-27" });
  assert.equal(win.calls.filter((c) => c[0] === "setValue").length, 2);

  const stuck = new DateWin(); stuck.freeze = true;
  const stuckPage = new DshPage({ win: stuck });
  await stuckPage.observe();
  await assert.rejects(() => setBusinessDateRange(stuckPage, { start: "2026-12-27",
    end: "2026-12-27", permit: () => true }), (e) => e.code === "date_set_no_progress");
  assert.equal(stuck.calls.filter((c) => c[0] === "setValue").length, 2);
  await assert.rejects(() => setBusinessDateRange(stuckPage, { start: "2027-01-02",
    end: "2027-01-01", permit: () => true }), (e) => e.code === "date_range_invalid");
});

class BoxWin extends SimpleWin {
  constructor(names) { super(""); this.names = names; this.selected = new Set(); }
  async getAccessibilityTree() {
    const lines = ['- AXWindow "美团管家"'];
    this.names.forEach((name, i) => lines.push(
      `  - [${30 + i}] AXCheckBox "${name}"${this.selected.has(name) ? " selected" : ""} actions=["Press"]`));
    this.tree = lines.join("\n");
    return this.tree;
  }
  async performAction(id) {
    this.calls.push(["action", id]);
    const name = this.names[Number(id) - 30];
    if (this.selected.has(name)) this.selected.delete(name); else this.selected.add(name);
    return { dispatched: true };
  }
  async invoke(id) { this.calls.push(["invoke", id]); return { dispatched: true }; }
}

test("metrics are selected from fresh observations and missing fields block", async () => {
  const win = new BoxWin(["营业日期", "门店名称", "扫码支付微信营业收入"]);
  const page = new DshPage({ win });
  await page.observe();
  const chosen = await ensureMetrics(page, { fields: ["营业日期", "门店名称", "扫码支付微信营业收入"],
    permit: () => true });
  assert.deepEqual(chosen.sort(), ["营业日期", "门店名称", "扫码支付微信营业收入"].sort());
  await assert.rejects(() => ensureMetrics(page, { fields: ["不存在的指标"], permit: () => true }),
    (e) => e.code === "metric_field_missing");
});

class StoreWin extends SimpleWin {
  constructor(names, { frozen = false } = {}) {
    super(""); this.names = names; this.offset = 0; this.selected = new Set();
    this.frozen = frozen; this.confirmed = false;
  }
  visible() { return this.names.slice(this.offset, this.offset + 2); }
  async getAccessibilityTree() {
    const lines = ['- AXWindow "美团管家"', '  - [1] AXButton "清空" actions=["Press"]',
      '  - [2] AXScrollArea bounds=[0,0,300,200]'];
    this.visible().forEach((name, i) => lines.push(
      `    - [${10 + i}] AXCheckBox "${name}"${this.selected.has(name) ? " selected" : ""} actions=["Press"]`));
    lines.push('  - [3] AXButton "确定" actions=["Press"]');
    this.tree = lines.join("\n");
    return this.tree;
  }
  async performAction(id, action) {
    this.calls.push(["action", id, action]);
    if (id === "1") { this.selected.clear(); return { dispatched: true }; }
    const name = this.visible()[Number(id) - 10];
    if (name) { if (this.selected.has(name)) this.selected.delete(name); else this.selected.add(name); }
    return { dispatched: true };
  }
  async invoke(id) { if (id === "3") this.confirmed = true; return { dispatched: true }; }
  async scroll(options) { this.calls.push(["scroll", options]); if (!this.frozen) this.offset = Math.min(this.offset + 2, this.names.length); return { dispatched: true }; }
}

test("store picker clears, scrolls, and selects exactly the expected stores", async () => {
  const win = new StoreWin(["店01", "店02", "店03", "店04"]);
  win.selected.add("残留店");
  const page = new DshPage({ win });
  await page.observe();
  const wanted = await selectStoresByScrolling(page, { expected: ["店01", "店02", "店03", "店04"],
    permit: () => true });
  assert.deepEqual(wanted, ["店01", "店02", "店03", "店04"]);
  assert.deepEqual([...win.selected].sort(), ["店01", "店02", "店03", "店04"]);
  assert.equal(win.confirmed, true);
  assert.ok(win.calls.some((c) => c[0] === "scroll"));
});

test("store scroll stops after two observations without progress", async () => {
  const win = new StoreWin(["店01", "店02", "店03", "店04"], { frozen: true });
  const page = new DshPage({ win });
  await page.observe();
  await assert.rejects(() => selectStoresByScrolling(page, { expected: ["店01", "店02", "店03", "店04"],
    permit: () => true }), (e) => e.code === "store_list_no_progress");
});

test("refresh readback stops on repeated identical loading states and settles once", async () => {
  const win = new SimpleWin(BASE);
  const page = new DshPage({ win });
  await page.observe();
  const states = [{ settled: false }, { settled: false }, { settled: false }];
  await assert.rejects(() => refreshBusinessReadback(page, { permit: () => true,
    readState: () => states.shift(), sleep: async () => {} }),
  (e) => e.code === "readback_no_progress");

  const win2 = new SimpleWin(BASE);
  const page2 = new DshPage({ win: win2 });
  await page2.observe();
  const states2 = [{ settled: false }, { settled: true, resultCount: 4 }];
  const result = await refreshBusinessReadback(page2, { permit: () => true,
    readState: () => states2.shift(), sleep: async () => {} });
  assert.equal(result.resultCount, 4);
});
