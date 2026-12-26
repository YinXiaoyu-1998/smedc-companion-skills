import test from "node:test";
import assert from "node:assert/strict";

import {
  DshPage, PageError, parseAccessibilityTree, findNodes, findUnique,
  checkCapabilities, collectCapabilities, browserWindowCandidates,
} from "../dsh_page.mjs";
import {
  choosePlan, businessDownloadRows, uniqueNewDownloadRow, assertSavePanel,
} from "../business_actions.mjs";
import "./business-actions.test.mjs";

const TREE = [
  '- AXWindow "美团管家"',
  '  - [1] AXButton "报表中心" actions=["Press"]',
  '  - [2] AXButton "自助营业取数" actions=["Press"]',
  '  - [3] AXButton "全量数据" actions=["Press"]',
  '  - [4] AXTextField "营业日期" value="2026-12-27" valueWritable=true',
  '  - [5] AXButton "查询" actions=["Press"]',
  '  - [6] AXButton "导出" actions=["Press"]',
  '  - [7] AXButton "下载清单记录" actions=["Press"]',
  '  - [8] AXStaticText "营业分组表(营业日期【2026-12-27-2026-12-27】)"',
  '  - [9] AXStaticText "导出完成"',
  '  - [10] AXButton disabled "导出"',
].join("\n");

class FakeWin {
  constructor(tree = TREE) { this.windowId = "fake-window"; this.tree = tree; this.calls = []; this.outcome = { dispatched: true }; }
  async getAccessibilityTree() { this.calls.push(["observe"]); return this.tree; }
  async invoke(id) { this.calls.push(["invoke", id]); if (this.outcome instanceof Error) throw this.outcome; return this.outcome; }
  async click(id, options) { this.calls.push(["click", id, options]); return this.outcome; }
  async setValue(id, value) { this.calls.push(["setValue", id, value]); return this.outcome; }
}

test("parses DSH AX text with ids, nested lines, quoted values and escaped content", () => {
  const text = [
    '  - [7] AXButton "Mode" help="Choose \\"calculator\\" mode" actions=["Press"]',
    '    - [8] AXTextField "Name" value="" placeholder="Name your project" valueWritable=true focused',
    '  - AXGroup "group" bounds=[10.0,20.0,30.0,40.0]',
    '  - [10] AXButton disabled "Gone"',
  ].join("\n");
  const nodes = parseAccessibilityTree(text);
  assert.equal(nodes.length, 4);
  assert.equal(nodes[0].id, "7");
  assert.equal(nodes[0].depth, 1);
  assert.equal(nodes[0].role, "AXButton");
  assert.equal(nodes[0].name, "Mode");
  assert.deepEqual(nodes[0].actions, ["Press"]);
  assert.equal(nodes[0].attrs.help, 'Choose "calculator" mode');
  assert.equal(nodes[1].value, "");
  assert.equal(nodes[1].focused, true);
  assert.equal(nodes[1].attrs.placeholder, "Name your project");
  assert.equal(nodes[2].id, null);
  assert.deepEqual(nodes[2].attrs.bounds, [10, 20, 30, 40]);
  assert.equal(nodes[3].enabled, false);
  assert.equal(findNodes(nodes, { name: "Gone", actionable: false }).length, 1);
});

test("duplicate accessible names are ambiguous; disabled nodes are not actionable", () => {
  const nodes = parseAccessibilityTree(TREE);
  assert.equal(findNodes(nodes, { name: "导出" }).length, 1); // disabled duplicate is not actionable
  assert.equal(findNodes(nodes, { name: "导出", actionable: false }).length, 2);
  const query = findNodes(nodes, { name: "查询" })[0];
  assert.throws(() => findUnique([...nodes, { ...query }], { name: "查询" }),
    (e) => e.code === "control_ambiguous");
  assert.throws(() => findUnique(nodes, { name: "不存在" }), (e) => e.code === "control_missing");
});

test("capability gate rejects locked desktop and missing accessibility", async () => {
  const caps = {
    platform: "macos", sessionLocked: false, systemInput: true, browser: false,
    permissions: { accessibility: true, screenRecording: true },
  };
  assert.equal(checkCapabilities(caps).ok, true);
  assert.equal(checkCapabilities({ ...caps, sessionLocked: true }).ok, false);
  assert.equal(checkCapabilities({ ...caps, permissions: { accessibility: false, screenRecording: true } }).ok, false);
  let called = 0;
  const cua = { async getCapabilities() { called += 1; return caps; }, async listApps() { return [{ id: "com.google.Chrome", displayName: "Google Chrome", isRunning: true }]; } };
  const collected = await collectCapabilities(cua);
  assert.equal(called, 1);
  assert.equal(collected.apps[0].id, "com.google.Chrome");
  assert.equal(collected.capabilities.permissions.accessibility, true);
});

test("browser window candidates need a visible title match, never activates", () => {
  const windows = [
    { windowId: "w1", title: "美团管家 - Google Chrome", isOnScreen: true, onCurrentSpace: true },
    { windowId: "w2", title: "美团管家", isOnScreen: false, onCurrentSpace: true },
    { windowId: "w3", title: "Other", isOnScreen: true, onCurrentSpace: true },
  ];
  assert.deepEqual(browserWindowCandidates(windows).map((w) => w.windowId), ["w1"]);
});

test("one observation epoch: allowed action, mandatory re-observe, stale id rejected", async () => {
  const win = new FakeWin();
  const page = new DshPage({ win });
  await page.observe();
  const query = findUnique(page.nodes, { name: "查询" });
  await page.invoke(query, { permit: () => true });
  assert.deepEqual(win.calls.at(-1), ["invoke", "5"]);
  await assert.rejects(() => page.invoke(query, { permit: () => true }),
    (e) => e.code === "stale_observation");
  await page.observe();
  const fresh = findUnique(page.nodes, { name: "查询" });
  await page.invoke(fresh, { permit: () => true });
  await assert.rejects(() => page.invoke(query, { permit: () => true }),
    (e) => e.code === "stale_observation");
});

test("permit is checked in the same call; denial issues no input", async () => {
  const win = new FakeWin();
  const page = new DshPage({ win });
  await page.observe();
  const node = findUnique(page.nodes, { name: "查询" });
  await assert.rejects(() => page.invoke(node, { permit: () => false }),
    (e) => e.code === "input_permit_denied");
  assert.deepEqual(win.calls, [["observe"]]);
  // A denied permission did not consume the observation.
  await page.invoke(node, { permit: () => true });
  assert.equal(win.calls.filter((c) => c[0] === "invoke").length, 1);
});

test("unknown outcome blocks all later input until explicit reconciliation", async () => {
  const win = new FakeWin();
  win.outcome = new Error("connection lost");
  const page = new DshPage({ win });
  await page.observe();
  await assert.rejects(() => page.invoke(findUnique(page.nodes, { name: "查询" }), { permit: () => true }),
    (e) => e.code === "input_result_unknown");
  await page.observe();
  await assert.rejects(() => page.invoke(findUnique(page.nodes, { name: "查询" }), { permit: () => true }),
    (e) => e.code === "reconcile_required");
  assert.throws(() => page.reconcile(false), (e) => e.code === "reconciliation_not_known");
  page.reconcile(true);
  await assert.rejects(() => page.invoke(findUnique(page.nodes, { name: "查询" }), { permit: () => true }),
    (e) => e.code === "stale_observation");
  await page.observe();
  win.outcome = { dispatched: true };
  await page.invoke(findUnique(page.nodes, { name: "查询" }), { permit: () => true });
});

test("proven non-dispatch permits a fresh observation and an explicit alternative", async () => {
  const win = new FakeWin();
  win.outcome = { dispatched: false };
  const page = new DshPage({ win });
  await page.observe();
  await assert.rejects(() => page.invoke(findUnique(page.nodes, { name: "查询" }), { permit: () => true }),
    (e) => e.code === "not_dispatched");
  assert.equal(page.uncertain, null);
  await page.observe();
  win.outcome = { dispatched: true };
  await page.click(findUnique(page.nodes, { name: "查询" }), { permit: () => true });
  assert.equal(win.calls.filter((c) => c[0] === "click").length, 1);
});

test("business actions use only observed names, full inventories and owned save panel", async () => {
  const win = new FakeWin();
  const page = new DshPage({ win });
  await page.observe();
  await choosePlan(page, { permit: () => true });
  assert.deepEqual(win.calls.at(-1), ["invoke", "3"]);
  await page.observe();
  assert.equal(businessDownloadRows(page, "2026-12-27").length, 1);
  assert.throws(() => uniqueNewDownloadRow({ rows: [{ taskId: "a", label: "营业分组表", status: "导出完成" }],
    label: "营业分组表", taskIds: ["a", "b"], priorTaskIds: [] }),
    (e) => e.code === "download_new_item_ambiguous");
  const chosen = uniqueNewDownloadRow({ rows: [
    { taskId: "new", label: "营业分组表", status: "导出完成", dateRange: "2026-12-27" }],
    label: "营业分组表", dateRange: "2026-12-27", taskIds: ["old", "new"], priorTaskIds: ["old"] });
  assert.equal(chosen.taskId, "new");
  const parent = { windowId: "parent", appName: "Google Chrome", bounds: [0, 0, 1000, 800] };
  const panel = { windowId: "s1", appName: "Google Chrome", bounds: [100, 100, 400, 300] };
  assert.deepEqual(assertSavePanel(panel, parent, "Google Chrome"), { windowId: "s1", title: "" });
  assert.throws(() => assertSavePanel(panel, { ...parent, appName: "Finder" }, "Google Chrome"),
    (e) => e.code === "save_panel_wrong_app");
});

test("app-scope keyboard uses the app object because macOS capabilities say keyboard:[app]", async () => {
  const win = new FakeWin();
  const keys = [];
  const app = { async pressKey(key, modifiers) { keys.push([key, modifiers]); return { dispatched: true }; } };
  const page = new DshPage({ win, app, assertFocus: () => true });
  await page.observe();
  await page.pressKey("l", ["command"], { permit: () => true });
  assert.deepEqual(keys, [["l", ["command"]]]);
  await assert.rejects(() => page.pressKey("l", ["command"], { permit: () => true }),
    (e) => e.code === "stale_observation");
});

test("a missing dispatch result cannot authorize another click", async () => {
  const win = new FakeWin();
  const page = new DshPage({win});
  win.outcome = undefined;
  await page.observe();
  await assert.rejects(page.invoke({name:"查询"}, {permit:()=>true}), /input_result_unknown/);
  await page.observe();
  await assert.rejects(page.invoke({name:"查询"}, {permit:()=>true}), /reconcile_required/);
});

test("a stop file cancels an already-issued local permit", async (t) => {
  const { runPermit } = await import("../permit.mjs");
  const { mkdtempSync, rmSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const dir = mkdtempSync(join(tmpdir(), "permit-"));
  t.after(() => rmSync(dir, {recursive:true}));
  writeFileSync(join(dir, "run.json"), JSON.stringify({runId:"run", bindingDigest:"abc",
    revision:"abc", deadlineEpoch:Date.now()/1000+120, state:"open", localOnly:true,
    uploaded:false, mode:"readonly_local_drill"}));
  const permit = runPermit(dir, "run", Date.now()+10000);
  assert.equal(permit(), true);
  assert.equal(runPermit(dir, "other", Date.now()+10000)(), false);
  assert.equal(runPermit(dir, "run", Date.now()-1000)(), false);
  writeFileSync(join(dir, "CANCEL"), "");
  assert.equal(permit(), false);
});
