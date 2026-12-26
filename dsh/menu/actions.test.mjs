// Node-only simulations for the public-API menu actions.  No browser, desktop,
// network, credential or real business data is involved.
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  createSession, parseNodes, treeWindow,
  diffReadback, nextScopeReadback, selectSingleStore, setWindowReadback,
  inventory, newFiles, waitForNewFile, sameFileState,
} from "./actions.mjs";

const WINDOW = { windowId: "w1", appName: "Google Chrome", title: "合成报表",
  bounds: { x: 0, y: 30, width: 1000, height: 700 }, isOnScreen: true, onCurrentSpace: true };

const windowLine = '- [0] AXWindow subrole=AXStandardWindow "合成报表" actions=["AXRaise"] bounds=[0.0,30.0,1000.0,700.0]';
const button = (id, name) => `  - [${id}] AXButton selected=false "${name}" actions=["AXPress"] bounds=[1.0,1.0,10.0,10.0]`;
const menuItem = (id, name) => `    - [${id}] AXMenuItem selected=false "${name}" actions=["AXPress"] bounds=[1.0,1.0,10.0,10.0]`;
const field = (id, name, value) => `  - [${id}] AXTextField selected=false valueWritable=true "${name}" = "${value}" placeholder="" actions=["AXPress"] bounds=[1.0,1.0,10.0,10.0]`;
const tree = (body) => `AX scope=application offsets=UTF-16 bounds=global-points\n${windowLine}\n${body}`;

function fakeApp(initialTree, { hits = { dispatched: true } } = {}) {
  const state = { tree: initialTree, windows: [{ ...WINDOW }], calls: [], onInvoke: null,
    onSet: null, result: hits, permitCalls: [] };
  state.app = {
    async getAccessibilityTree() { return state.tree; },
    async getWindows() { return state.windows.map((w) => ({ ...w, bounds: { ...w.bounds } })); },
    async invoke(id) {
      state.calls.push(["invoke", id]);
      if (state.onInvoke) state.tree = state.onInvoke(id, state.tree) ?? state.tree;
      if (state.throwInvoke) throw new Error("simulated transport error");
      return state.result;
    },
    async setValue(id, value) {
      state.calls.push(["setValue", id, value]);
      if (state.onSet) state.tree = state.onSet(id, value, state.tree) ?? state.tree;
      return state.result;
    },
    async performAction(id, action) {
      state.calls.push(["performAction", id, action]);
      return state.result;
    },
  };
  return state;
}

function session(state, options = {}) {
  return createSession({ app: state.app, window: WINDOW, deadline: 10_000,
    permit: async (ctx) => { state.permitCalls.push(ctx); return options.allowed ?? true; },
    now: options.now ?? (() => 1_000) });
}

test("parseNodes reads exact ids, role, name and field value; window is matched by name and bounds", () => {
  const t = tree(button(1, "查询") + "\n" + field(2, "营业日期", "2026-12-27"));
  const nodes = parseNodes(t);
  assert.deepEqual(nodes.map((n) => [n.id, n.role, n.name, n.value]),
    [["0", "AXWindow", "合成报表", null], ["1", "AXButton", "查询", null],
     ["2", "AXTextField", "营业日期", "2026-12-27"]]);
  assert.equal(treeWindow(t).name, "合成报表");
  assert.equal(treeWindow(t).bounds[0], 0);
  assert.ok(nodes[1].actions.includes("AXPress"));
});

test("input requires a fresh observation, exact unique name, permit, window and dispatch", async () => {
  const state = fakeApp(tree(button(1, "查询") + "\n" + field(2, "营业日期", "2026-12-27")));
  const s = session(state);
  const snap = await s.observe();
  const node = s.find(snap, { name: "查询", role: "AXButton" });
  assert.equal(node.id, "1");
  await s.invoke(snap, node);
  assert.deepEqual(state.calls, [["invoke", "1"]]);
  assert.equal(state.permitCalls.length, 1);
  assert.equal(state.permitCalls[0].windowId, "w1");
  assert.throws(() => s.assertSnapshot(snap), /STALE_SNAPSHOT/);
  await assert.rejects(() => s.invoke(snap, node), /STALE_SNAPSHOT/);
});

test("a bare substring or duplicated name is never a unique control", async () => {
  const state = fakeApp(tree(button(1, "查询") + "\n" + button(2, "查询")));
  const s = session(state);
  const snap = await s.observe();
  assert.throws(() => s.find(snap, { name: "查询", role: "AXButton" }), /CONTROL_NOT_UNIQUE/);
  const one = fakeApp(tree('  - [2] AXStaticText "查询 1"'));
  const s2 = session(one); const snap2 = await s2.observe();
  await assert.rejects(() => s2.invoke(snap2, { id: "1", role: "AXButton", name: "查询" }),
    /TARGET_NOT_IN_OBSERVATION/);
  assert.equal(one.calls.length, 0);
  const snap3 = await s2.observe();
  await assert.rejects(() => s2.invoke(snap3, { id: "2", role: "AXButton", name: "查询" }),
    /TARGET_CHANGED/);
});

test("denied permit, expired deadline and vanishing window fail closed and consume the snapshot", async () => {
  const base = () => fakeApp(tree(button(1, "查询")));
  let st = base(); let s = session(st, { allowed: false });
  let snap = await s.observe(); let n = s.find(snap, { name: "查询", role: "AXButton" });
  await assert.rejects(() => s.invoke(snap, n), /PERMIT_DENIED/);
  assert.equal(st.calls.length, 0);
  await assert.rejects(() => s.invoke(snap, n), /STALE_SNAPSHOT/);

  st = base(); s = session(st, { now: () => 20_000 });
  snap = await s.observe(); n = s.find(snap, { name: "查询", role: "AXButton" });
  await assert.rejects(() => s.invoke(snap, n), /SESSION_EXPIRED/);
  assert.equal(st.calls.length, 0);

  st = base(); s = session(st);
  snap = await s.observe(); n = s.find(snap, { name: "查询", role: "AXButton" });
  st.windows[0].isOnScreen = false;
  await assert.rejects(() => s.invoke(snap, n), /TARGET_WINDOW_NOT_VISIBLE/);
  assert.equal(st.calls.length, 0);
  await assert.rejects(() => s.invoke(snap, n), /STALE_SNAPSHOT/);
});

test("an exception or dispatched=false consumes the snapshot before the next call", async () => {
  let st = fakeApp(tree(button(1, "查询")));
  let s = session(st); let snap = await s.observe(); let n = s.find(snap, { name: "查询", role: "AXButton" });
  st.throwInvoke = true;
  await assert.rejects(() => s.invoke(snap, n), /simulated transport/);
  await assert.rejects(() => s.invoke(snap, n), /STALE_SNAPSHOT/);

  st = fakeApp(tree(button(1, "查询")), { hits: { dispatched: false } });
  s = session(st); snap = await s.observe(); n = s.find(snap, { name: "查询", role: "AXButton" });
  await assert.rejects(() => s.invoke(snap, n), /ACTION_NOT_DISPATCHED/);
  await assert.rejects(() => s.invoke(snap, n), /STALE_SNAPSHOT/);
});

test("set + re-observe proves exact field values; a changed value rejects readback", async () => {
  const initial = tree(field(2, "营业日期", "2026-12-26"));
  const st = fakeApp(initial);
  st.onSet = (id, value, t) => t.replace('"营业日期" = "2026-12-26"', `"营业日期" = "${value}"`);
  const s = session(st); let snap = await s.observe();
  snap = await setWindowReadback(s, { snapshot: snap,
    fields: [{ name: "营业日期", role: "AXTextField", value: "2026-12-27" }] });
  assert.equal(parseNodes(snap.tree).find((n) => n.name === "营业日期").value, "2026-12-27");
  assert.deepEqual(st.calls, [["setValue", "2", "2026-12-27"]]);
  // An API returning a different value fails verification after the set.
  const st2 = fakeApp(initial); st2.onSet = () => initial;
  const s2 = session(st2); const snap2 = await s2.observe();
  await assert.rejects(() => setWindowReadback(s2, { snapshot: snap2,
    fields: [{ name: "营业日期", role: "AXTextField", value: "2026-12-27" }] }),
  /WINDOW_READBACK_MISMATCH/);
});

test("same-source next scope only allows whitelisted readback differences", () => {
  const a = { dataset: "item_sales", storeNames: ["甲店"], filters: "all", date: "2026-12-27" };
  const b = { ...a, date: "2026-12-26" };
  assert.deepEqual(diffReadback(a, b), [{ path: "date", expected: "2026-12-27", actual: "2026-12-26" }]);
  assert.deepEqual(nextScopeReadback(a, b), ["date"]);
  assert.throws(() => nextScopeReadback(a, a), /NEXT_SCOPE_NOT_CHANGED/);
  assert.throws(() => nextScopeReadback(a, { ...a, storeNames: ["乙店"] }), /NEXT_SCOPE_UNEXPECTED_DIFFERENCE/);
  assert.throws(() => nextScopeReadback(a, { ...b, dataset: "coupon_redemptions" }),
    /NEXT_SCOPE_DIFFERENT_SOURCE/);
});

test("selectSingleStore acts only on exact fresh nodes and fails closed without an option", async () => {
  const name = "合成餐厅（演示01店）";
  const openTree = tree(button(1, "门店选择"));
  const optionTree = tree(menuItem(2, name) + "\n" + menuItem(3, "另一家合成店"));
  const confirmTree = tree(button(4, "确定") + "\n" + menuItem(2, name));
  const doneTree = tree(button(1, "门店选择") + '\n  - [9] AXStaticText "' + name + '" selected=true');
  const st = fakeApp(openTree);
  st.onInvoke = (id) => id === "1" ? optionTree : id === "2" ? confirmTree : id === "4" ? doneTree : null;
  const s = session(st); const snap = await s.observe();
  const out = await selectSingleStore(s, { snapshot: snap, storeName: name,
    open: { name: "门店选择", role: "AXButton" }, option: { role: "AXMenuItem" },
    confirm: { name: "确定", role: "AXButton" } });
  assert.equal(out.id, 4);
  assert.deepEqual(st.calls.map((c) => c[1]), ["1", "2", "4"]);
  assert.equal(st.permitCalls.length, 3);
  const noOption = fakeApp(openTree);
  noOption.onInvoke = () => tree(button(1, "门店选择"));
  const s2 = session(noOption); const snap2 = await s2.observe();
  await assert.rejects(() => selectSingleStore(s2, { snapshot: snap2, storeName: name,
    open: { name: "门店选择", role: "AXButton" }, option: { role: "AXMenuItem" } }),
  /CONTROL_NOT_FOUND/);
});

test("download waiting ignores temp names and requires inode, mtime and size stability", async () => {
  const before = [{ name: "old.xlsx", size: 1, mtimeMs: 1, ino: 1 }];
  const file = { name: "report.xlsx", size: 10, mtimeMs: 100, ino: 5 };
  assert.deepEqual(newFiles(before, [...before, file, { ...file, name: "x.crdownload" }]), [file]);
  assert.deepEqual(newFiles(before, [...before, { ...file, name: ".com.google.Chrome.a" }]), []);
  let i = 0;
  const seq = [[...before, { ...file, name: "x.crdownload" }], [...before, file],
    [...before, { ...file, mtimeMs: 101 }], [...before, file], [...before, file]];
  const out = await waitForNewFile("/not-used", before, { attempts: 5, intervalMs: 0,
    sleepFn: async () => {}, listFn: async () => seq[Math.min(i++, seq.length - 1)] });
  assert.equal(out.status, "new_file");
  assert.equal(out.attempts, 5); // first stable pair only after the mtime change
  assert.ok(sameFileState(file, file));
  assert.ok(!sameFileState(file, { ...file, ino: 6 }));
  let j = 0;
  const amb = await waitForNewFile("/not-used", before, { attempts: 2, intervalMs: 0,
    sleepFn: async () => {}, listFn: async () => [...before, file, { ...file, name: "two.xlsx" }] });
  assert.equal(amb.status, "ambiguous");
  const pending = await waitForNewFile("/not-used", before, { attempts: 1, intervalMs: 0,
    sleepFn: async () => {}, listFn: async () => [...before, file] });
  assert.equal(pending.status, "pending");
});

test("real directory inventory does not follow or delete files and reports exact metadata", async () => {
  const dir = await mkdtemp(join(tmpdir(), "dsh-menu-action-"));
  try {
    await writeFile(join(dir, "old.xlsx"), "x");
    const inv = await inventory(dir);
    assert.equal(inv.length, 1);
    assert.ok(inv[0].ino > 0 && inv[0].mtimeMs > 0 && inv[0].size === 1);
  } finally { await rm(dir, { recursive: true, force: true }); }
});

test("app-level AX refuses scheme mutations even when the caller supplies a matching id", async () => {
  const state = fakeApp(tree(button(1, "更新当前查询方案") + "\n" + button(2, "search 查询")));
  const s = session(state);
  const snap = await s.observe();
  const node = s.find(snap, {name:"更新当前查询方案",role:"AXButton"});
  await assert.rejects(s.invoke(snap, node), /UNSAFE_CONTROL/);
  assert.deepEqual(state.calls, []);
});
