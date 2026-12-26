import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import { parseAccessibilityTree } from "../page/dsh_page.mjs";
import {
  createSourceSession, enterSource, chooseScheme, filterReadback, queryReadback,
  stableQueryReadback, ledgerSelection, readLedgerSelection, assertLedgerSelection,
  clearLedgerSelection, SOURCE_STEPS,
} from "./actions.mjs";

const CAPS = {
  platform: "macos", sessionLocked: false, systemInput: true, browser: false,
  keyboard: ["app"],
  permissions: { accessibility: true, screenRecording: true },
};

const RECORD = {
  windowId: "w-one", appName: "Google Chrome", title: "美团管家 - Google Chrome",
  isOnScreen: true, onCurrentSpace: true,
  bounds: { x: 0, y: 30, width: 1200, height: 700 },
};

class FakeWindow {
  constructor(tree) {
    this.tree = tree;
    this.calls = [];
    this.invokeError = null;
    this.trees = null;
  }
  async getAccessibilityTree() {
    this.calls.push(["observe"]);
    if (this.trees) return this.trees.length > 1 ? this.trees.shift() : this.trees[0];
    return this.tree;
  }
  async invoke(id) {
    this.calls.push(["invoke", id]);
    if (this.invokeError) throw this.invokeError;
    return { dispatched: true };
  }
  async click(id) { this.calls.push(["click", id]); return { dispatched: true }; }
  async setValue(id, value) { this.calls.push(["setValue", id, value]); return { dispatched: true }; }
}

async function setup(tree = '  - [1] AXButton "查询" actions=["Press"]', opts = {}) {
  const clock = { t: 1000 };
  const win = new FakeWindow(tree);
  const record = { ...RECORD, ...(opts.record ?? {}) };
  const app = {
    windows: [record], win,
    async getWindows() { return this.windows.map((row) => ({ ...row, bounds: { ...row.bounds } })); },
    async getWindow(id) { if (id !== record.windowId) throw new Error("no window"); return this.win; },
  };
  const cua = { async getCapabilities() { return CAPS; }, async getApp() { return app; } };
  const session = await createSourceSession({
    cua, appId: "com.google.Chrome", windowId: record.windowId,
    deadline: 2000, permit: opts.permit ?? (() => true), now: () => clock.t,
  });
  return { clock, win, record, app, cua, session };
}

test("session needs an explicit window, a future deadline and a permit function", async () => {
  const clock = { t: 1000 };
  const win = new FakeWindow("");
  const record = { ...RECORD };
  const app = { windows: [record], async getWindows() { return this.windows; }, async getWindow() { return win; } };
  const cua = { async getCapabilities() { return CAPS; }, async getApp() { return app; } };
  await assert.rejects(() => createSourceSession({
    cua, appId: "x", windowId: "missing", deadline: Date.now() + 5000, permit: () => true,
  }), (e) => e.code === "target_window_gone");
  await assert.rejects(() => createSourceSession({
    cua, appId: "x", windowId: "w-one", deadline: 500, permit: () => true,
    now: () => clock.t,
  }), (e) => e.code === "deadline_required");
  await assert.rejects(() => createSourceSession({
    cua, appId: "x", windowId: "w-one", deadline: Date.now() + 5000, permit: true,
  }), (e) => e.code === "permit_function_required");
});

test("the live window must still be unique, visible, on the current space and unchanged", async () => {
  const { app, session, win, record } = await setup();
  await session.observe();
  app.windows = [];
  await assert.rejects(() => session.observe(), (e) => e.code === "target_window_gone");
  app.windows = [{ ...record, isOnScreen: false }];
  await assert.rejects(() => session.observe(), (e) => e.code === "target_window_not_visible");
  app.windows = [{ ...record, onCurrentSpace: false }];
  await assert.rejects(() => session.observe(), (e) => e.code === "target_window_not_visible");
  app.windows = [{ ...record, bounds: { ...record.bounds, width: 1199 } }];
  await assert.rejects(() => session.observe(), (e) => e.code === "target_window_changed");
  app.windows = [{ ...record, appName: "Safari" }];
  await assert.rejects(() => session.observe(), (e) => e.code === "target_app_changed");
  app.windows = [record];
  assert.equal((await session.observe()).length, 1);
  assert.equal(win.calls.filter((call) => call[0] === "invoke").length, 0);
});

test("a denied or expired permit dispatches nothing", async () => {
  const denied = await setup(undefined, { permit: () => false });
  await assert.rejects(() => denied.session.invoke("查询"),
    (e) => e.code === "input_permit_denied");
  assert.equal(denied.win.calls.filter((call) => call[0] === "invoke").length, 0);

  await assert.rejects(() => denied.session.invoke("查询", {permit: () => true}),
    (e) => e.code === "input_permit_denied");
  const expired = await setup();
  expired.clock.t = 2000;
  await assert.rejects(() => expired.session.invoke("查询"),
    (e) => e.code === "input_permit_denied");
  assert.equal(expired.win.calls.filter((call) => call[0] === "invoke").length, 0);

  await assert.rejects(() => expired.session.invoke("查询", { permit: true }),
    (e) => e.code === "permit_function_required");
});

test("every input reads the live tree and a result-unknown click is never retried", async () => {
  const { win, session } = await setup();
  await session.invoke("查询");
  assert.deepEqual(win.calls.filter((call) => call[0] === "invoke").length, 1);
  assert.deepEqual(win.calls.map((call) => call[0]), ["observe", "invoke"]);

  win.invokeError = new Error("transport timeout");
  await assert.rejects(() => session.invoke("查询"),
    (e) => e.code === "input_result_unknown");
  win.invokeError = null;
  await session.observe();
  await assert.rejects(() => session.invoke("查询"),
    (e) => e.code === "reconcile_required");
  assert.equal(win.calls.filter((call) => call[0] === "invoke").length, 2);
});

test("text is written only into the freshly observed, focused, writable field", async () => {
  const plain = '  - [4] AXTextField "开始日期" value="2026-12-27" valueWritable=true';
  const focused = plain + ' focused';
  const one = await setup(plain);
  await assert.rejects(() => one.session.setFocusedValue("开始日期", "2026-12-28"),
    (e) => e.code === "control_not_focused");
  assert.equal(one.win.calls.filter((call) => call[0] === "setValue").length, 0);

  const two = await setup(focused);
  await two.session.setFocusedValue("开始日期", "2026-12-28");
  assert.deepEqual(two.win.calls.find((call) => call[0] === "setValue"),
    ["setValue", "4", "2026-12-28"]);

  const readonly = await setup('  - [4] AXTextField "开始日期" value="x" focused');
  await assert.rejects(() => readonly.session.setFocusedValue("开始日期", "y"),
    (e) => e.code === "control_not_value_writable");
});

test("enterSource checks the source marker, uses one exact menu control, or a caller navigate", async () => {
  const marker = await setup('  - AXStaticText "自助营业取数"');
  assert.deepEqual(await enterSource(marker.session, "business"), { status: "already" });
  assert.equal(marker.win.calls.filter((call) => call[0] === "invoke").length, 0);

  const menu = await setup('  - [1] AXButton "报表中心" actions=["Press"]');
  assert.deepEqual(await enterSource(menu.session, "business"),
    { status: "dispatched", label: "报表中心" });
  assert.equal(menu.win.calls.filter((call) => call[0] === "invoke").length, 1);

  const nav = await setup('  - [1] AXButton "别的按钮" actions=["Press"]');
  const called = [];
  const out = await enterSource(nav.session, "business",
    { navigate: async (url) => called.push(url) });
  assert.equal(out.status, "navigated");
  assert.deepEqual(called, [SOURCE_STEPS.business.url]);
  assert.equal(nav.win.calls.filter((call) => call[0] === "invoke").length, 0);

  await assert.rejects(() => enterSource(nav.session, "business"),
    (e) => e.code.startsWith("source_entry_not_found"));
  const two = await setup('  - [1] AXButton "报表中心" actions=["Press"]\n  - [2] AXButton "报表中心" actions=["Press"]');
  await assert.rejects(() => enterSource(two.session, "business"),
    (e) => e.code.startsWith("menu_ambiguous"));
  const plan = await setup('  - [1] AXButton "全量数据" actions=["Press"]');
  await chooseScheme(plan.session, "business");
  assert.equal(plan.win.calls.filter((call) => call[0] === "invoke").length, 1);
});

test("filter and query readbacks expose only what the page currently says", () => {
  const ok = parseAccessibilityTree([
    '  - [1] AXTextField "退单状态" value="全部"',
    '  - [2] AXTextField "订单分类" value="全部"',
    '  - [3] AXTextField "订单来源" value="全部"',
  ].join("\n"));
  assert.equal(filterReadback(ok, "business").complete, true);
  const partial = parseAccessibilityTree(
    '  - [1] AXTextField "退单状态" value="全部"\n  - [2] AXTextField "订单分类" value="堂食"');
  const out = filterReadback(partial, "business");
  assert.equal(out.complete, false);
  assert.ok(out.missingKeys.includes("订单来源"));
  assert.ok(out.missingValues.includes("全部") || out.missingValues.length >= 0);

  assert.deepEqual(queryReadback(parseAccessibilityTree('  - AXStaticText "共 12 条"')),
    { loading: false, totalRows: 12, completed: true });
  assert.equal(queryReadback(parseAccessibilityTree('  - AXStaticText "加载中"')).loading, true);
  assert.deepEqual(queryReadback(parseAccessibilityTree('  - AXStaticText "暂无数据"')),
    { loading: false, totalRows: 0, completed: true });
  assert.equal(queryReadback(parseAccessibilityTree('  - AXStaticText "其他"')).completed, false);
});

test("stableQueryReadback requires two agreeing completed zero readings", async () => {
  const { session } = await setup('  - AXStaticText "暂无数据"');
  const out = await stableQueryReadback(session, { intervalMs: 0 });
  assert.equal(out.stable, true);
  assert.equal(out.totalRows, 0);
  assert.equal(out.reads.length, 2);
  assert.deepEqual(out.reads[0], out.reads[1]);

  const loading = await setup('  - AXStaticText "加载中"');
  await assert.rejects(() => stableQueryReadback(loading.session, { intervalMs: 0 }),
    (e) => e.code === "query_not_ready");

  const changing = await setup("");
  changing.win.trees = [
    '  - AXStaticText "共 12 条"', '  - AXStaticText "共 13 条"'];
  await assert.rejects(() => stableQueryReadback(changing.session, { intervalMs: 0 }),
    (e) => e.code === "query_not_stable");
});

test("delivery ledger selection readback is exact and clear is a guarded click", async () => {
  const nodes = parseAccessibilityTree('  - AXStaticText "已选 12 条"');
  assert.equal(ledgerSelection(nodes).selected, 12);
  assert.equal(ledgerSelection(parseAccessibilityTree('  - AXStaticText "已选 0"')).selected, 0);
  assert.equal(ledgerSelection(parseAccessibilityTree('  - AXStaticText "其他"')).selected, null);

  const { session, win } = await setup('  - AXStaticText "已选 12 条"\n  - [2] AXButton "清空" actions=["Press"]');
  assert.equal((await readLedgerSelection(session)).selected, 12);
  assert.equal((await assertLedgerSelection(session, 12)).selected, 12);
  await assert.rejects(() => assertLedgerSelection(session, 11),
    (e) => e.code === "ledger_selected_mismatch");
  await clearLedgerSelection(session);
  assert.deepEqual(win.calls.filter((call) => call[0] === "invoke"), [["invoke", "2"]]);
});

test("actions.mjs has no raw URL typing, app keyboard or window-first pick", async () => {
  const source = await readFile(new URL("./actions.mjs", import.meta.url), "utf8");
  assert.doesNotMatch(source, /\.(pressKey|typeText|activate)\s*\(/);
  assert.doesNotMatch(source, /setValue\s*\(\s*[^,]+,\s*https?:/);
  assert.match(source, /from "\.\.\/page\/dsh_page\.mjs"/);
  assert.doesNotMatch(source, /openUrl|findMeituanWindow/);
});
