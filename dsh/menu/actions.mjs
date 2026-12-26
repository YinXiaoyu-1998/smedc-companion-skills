import { allowedControl, queryButton } from "../page/controls.mjs";
// Reusable DSH page actions for the four menu sources (workstream 08).
//
// Public API only: cua.getCapabilities/listApps/getApp, app.getWindows, and
// app.getAccessibilityTree/invoke/setValue/performAction/listActions/listWindows.
// This module never sends input to another window, never sends system keyboard
// or mouse events, and never calls app.pressKey/typeText/activate.  The public
// macOS API exposes no focus flag; foreground keyboard navigation is therefore
// deliberately not implemented (fail closed).
//
// Use inside cua_run_code:
//   const m = await import("file:///ABS/PATH/dsh/menu/actions.mjs");
//   const { app, windows } = await m.chrome(cua);
//   const session = m.createSession({app, window: windows.find(...), deadline, permit});

import { readdir, lstat } from "node:fs/promises";
import { join } from "node:path";

export const SOURCES = {
  item_sales: {
    title: ["品项销售明细", "菜品销售明细"],
    url: "https://pos.meituan.com/web/report/dishSaleDetail#/rms-report/dishSaleDetail",
    scope: "one source store x one complete business day (v1)",
  },
  coupon_redemptions: {
    title: ["团购核销明细", "团购核销明细（新）", "团购核销明细(新)"],
    url: "https://pos.meituan.com/web/report/dpaas-report-groupVerify#/rms-report/dpaas-report-groupVerify/test.hexiaominxi.hexiaominxi_pc",
    scope: "one 收银门店 x one complete natural day (partial=false)",
  },
  coupon_redemptions_partial: {
    title: ["团购核销明细", "团购核销明细（新）", "团购核销明细(新)"],
    url: "https://pos.meituan.com/web/report/dpaas-report-groupVerify#/rms-report/dpaas-report-groupVerify/test.hexiaominxi.hexiaominxi_pc",
    scope: "one 收银门店 x execution day 00:00:00..observedAt-1s (partial=true)",
  },
  store_dish_catalog: {
    title: ["门店数据导出"],
    url: "https://pos.meituan.com/web/operation/goods/multi-poi-goods-export#/rms-goods/goods/management/multi-poi-goods-export",
    scope: "weekly due/failed only; one store, actual observation day",
  },
  store_cost_cards: {
    title: ["门店成本卡设置", "门店成本卡"],
    url: null,  // SKILL gives no verified URL; enter through 供应链 → 门店成本卡设置.
    scope: "weekly due/failed only; one institution x actual observation day",
  },
};

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export function require(condition, code) {
  if (!condition) throw new Error(code);
}

export async function capabilities(cua) {
  const caps = await cua.getCapabilities();
  require(caps && caps.platform === "macos", "UNSUPPORTED_PLATFORM");
  require(caps.sessionLocked === false, "SESSION_LOCKED_OR_UNKNOWN");
  require(caps.permissions && caps.permissions.accessibility && caps.permissions.screenRecording,
    "CUA_PERMISSION_MISSING");
  return caps;
}

// Find a running Chrome instance without launching or foregrounding anything.
export async function chrome(cua) {
  const apps = await cua.listApps();
  const found = apps.filter((a) => /google chrome/i.test(a.displayName || ""));
  require(found.length === 1, found.length ? "CHROME_AMBIGUOUS" : "CHROME_NOT_RUNNING");
  const app = await cua.getApp(found[0].id);
  const windows = await app.getWindows();
  return { app, windows, appInfo: found[0], caps: await capabilities(cua) };
}

export function pickWindow(windows, titleIncludes) {
  const hits = windows.filter((w) => w.isOnScreen !== false
    && String(w.title || "").includes(titleIncludes));
  require(hits.length === 1, hits.length ? "WINDOW_AMBIGUOUS" : "WINDOW_NOT_FOUND");
  return hits[0];
}

// ---- accessibility observation -------------------------------------------

export function parseNodes(tree) {
  const nodes = [];
  if (typeof tree !== "string") return nodes;
  for (const [index, line] of tree.split("\n").entries()) {
    const m = line.match(/^\s*-\s*\[(\d+)\]\s+(\S+)\s*(.*)$/);
    if (!m) continue;
    const rest = m[3];
    const q = rest.match(/("(?:[^"\\]|\\.)*")/);
    let name = null;
    if (q) { try { name = JSON.parse(q[1]); } catch { name = null; } }
    const vm = rest.match(/ = ("(?:[^"\\]|\\.)*")/);
    let value = null;
    if (vm) { try { value = JSON.parse(vm[1]); } catch { value = null; } }
    const bm = rest.match(/bounds=\[([^\]]+)\]/);
    let actions = [];
    const am = rest.match(/actions=(\[[^\]]*\])/);
    if (am) { try { actions = JSON.parse(am[1]); } catch { actions = []; } }
    nodes.push({ id: m[1], role: m[2], name, value, actions,
      bounds: bm ? bm[1].split(",").map(Number) : null, line, index });
  }
  return nodes;
}

export function treeWindow(tree) {
  const node = parseNodes(tree).find((n) => n.role === "AXWindow");
  if (!node) return null;
  return { id: node.id, name: node.name, bounds: node.bounds, line: node.line };
}

function sameWindow(descriptor, treeWin) {
  if (!descriptor || !treeWin) return false;
  if (descriptor.title !== treeWin.name) return false;
  const b = descriptor.bounds;
  if (!b || !treeWin.bounds || treeWin.bounds.length !== 4) return false;
  return [b.x, b.y, b.width, b.height].every((v, i) => Number(v) === Number(treeWin.bounds[i]));
}

// Create one bounded round. `permit` is called immediately before every input;
// `deadline` is an epoch-ms absolute deadline. `now` is injectable for tests.
export function createSession({ app, window: descriptor, deadline, permit, now = () => Date.now() }) {
  require(app && typeof app.getAccessibilityTree === "function", "APP_REQUIRED");
  require(descriptor && typeof descriptor.windowId === "string" && descriptor.windowId,
    "TARGET_WINDOW_DESCRIPTOR_REQUIRED");
  require(Number.isFinite(deadline) && deadline > 0, "DEADLINE_REQUIRED");
  require(typeof permit === "function", "PERMIT_FUNCTION_REQUIRED");
  let current = null;
  let seq = 0;
  let closed = false;

  function assertOpen() { require(!closed, "SESSION_CLOSED"); }

  async function readWindows() {
    const wins = await app.getWindows();
    require(Array.isArray(wins), "WINDOWS_UNAVAILABLE");
    const hits = wins.filter((w) => w.windowId === descriptor.windowId);
    require(hits.length === 1, hits.length ? "TARGET_WINDOW_DUPLICATE" : "TARGET_WINDOW_GONE");
    const w = hits[0];
    require(w.appName === descriptor.appName, "TARGET_APP_CHANGED");
    require(w.isOnScreen === true && w.onCurrentSpace === true, "TARGET_WINDOW_NOT_VISIBLE");
    return { wins, win: w };
  }

  async function observe({ maxElements = 6000 } = {}) {
    assertOpen();
    const { wins, win } = await readWindows();
    const tree = await app.getAccessibilityTree({ details: true, maxElements });
    require(typeof tree === "string" && tree.trim(), "EMPTY_ACCESSIBILITY_TREE");
    const tw = treeWindow(tree);
    require(tw, "AX_WINDOW_MISSING");
    require(sameWindow(win, tw), "AX_WINDOW_MISMATCH");
    // The app-level tree names one actual AXWindow.  It must correspond to
    // exactly one current window, or the target is not unambiguous.
    require(wins.filter((w) => sameWindow(w, tw)).length === 1, "AX_WINDOW_AMBIGUOUS");
    current = Object.freeze({ id: ++seq, tree, windowId: win.windowId, window: win });
    return current;
  }

  function assertSnapshot(snapshot) {
    require(snapshot && snapshot === current, "STALE_SNAPSHOT");
    return snapshot;
  }

  function nodes(snapshot) {
    assertSnapshot(snapshot);
    return parseNodes(snapshot.tree);
  }

  // Exact role+name search in the sole fresh observation.  Never accepts a
  // bare substring (an id such as "1" also appears in bounds and counters).
  function find(snapshot, { name, role, roles }) {
    assertSnapshot(snapshot);
    const wanted = roles || (role ? [role] : null);
    require(typeof name === "string" && name.length > 0, "CONTROL_NAME_REQUIRED");
    require(wanted && wanted.length, "CONTROL_ROLE_REQUIRED");
    const all = parseNodes(snapshot.tree);
    const hits = all.filter((n) => wanted.includes(n.role) && n.name === name);
    require(hits.length === 1, hits.length ? "CONTROL_NOT_UNIQUE" : "CONTROL_NOT_FOUND");
    const hit = hits[0];
    require(all.filter((n) => n.id === hit.id).length === 1, "CONTROL_ID_NOT_UNIQUE");
    return hit;
  }

  function assertTarget(snapshot, target) {
    assertSnapshot(snapshot);
    require(target && typeof target.id === "string", "TARGET_REQUIRED");
    const hits = parseNodes(snapshot.tree).filter((n) => n.id === target.id);
    require(hits.length === 1, "CONTROL_ID_NOT_UNIQUE");
    require(hits[0].role === target.role && hits[0].name === target.name,
      "TARGET_CHANGED_SINCE_OBSERVATION");
    return hits[0];
  }

  // Consume the snapshot BEFORE any await: a denied permit, a window change,
  // an API exception or a dispatched=false result all leave it unusable.
  async function enterInput(snapshot, target) {
    assertSnapshot(snapshot);
    current = null;
    const hit = (() => { const all = parseNodes(snapshot.tree)
      .filter((n) => n.id === target.id);
      require(all.length > 0, "TARGET_NOT_IN_OBSERVATION");
      require(all.length === 1, "CONTROL_ID_NOT_UNIQUE");
      require(all[0].role === target.role && all[0].name === target.name,
        "TARGET_CHANGED_SINCE_OBSERVATION");
      return all[0]; })();
    assertOpen();
    require(now() < deadline, "SESSION_EXPIRED");
    require(allowedControl(hit), "UNSAFE_CONTROL");
    if (queryButton(hit)) require(parseNodes(snapshot.tree).filter(queryButton).length === 1,
      "QUERY_AMBIGUOUS");
    const allowed = await permit({ windowId: snapshot.windowId, deadline, at: now(),
      role: hit.role, name: hit.name });
    require(allowed === true, "PERMIT_DENIED");
    const { win } = await readWindows();
    require(win.windowId === snapshot.windowId, "TARGET_WINDOW_CHANGED");
    require(win.isOnScreen === true && win.onCurrentSpace === true,
      "TARGET_WINDOW_NOT_VISIBLE");
    assertOpen();
    require(now() < deadline, "SESSION_EXPIRED");
    require(sameWindow(win, treeWindow(snapshot.tree)), "AX_WINDOW_MISMATCH");
    return hit;
  }

  function dispatched(result) {
    require(result && result.dispatched === true, "ACTION_NOT_DISPATCHED");
    return result;
  }

  async function invoke(snapshot, target) {
    const hit = await enterInput(snapshot, target);
    dispatched(await app.invoke(hit.id));
    return true;
  }

  async function set(snapshot, target, value) {
    require(typeof value === "string", "SET_VALUE_STRING_REQUIRED");
    const hit = await enterInput(snapshot, target);
    dispatched(await app.setValue(hit.id, value));
    return true;
  }

  async function perform(snapshot, target, action) {
    require(/^(AX)?(Press|ScrollToVisible|ShowMenu)$/.test(action), "ACTION_NAME_REQUIRED");
    const hit = await enterInput(snapshot, target);
    require(Array.isArray(hit.actions) && hit.actions.includes(action), "ACTION_NOT_OBSERVED");
    dispatched(await app.performAction(hit.id, action));
    return true;
  }

  function close() { closed = true; current = null; }
  return { observe, find, nodes, assertSnapshot, assertTarget, invoke, set, perform, close,
           windowId: descriptor.windowId, deadline };
}

// ---- menu-page readback helpers ------------------------------------------

export function diffReadback(expected, actual, path = "") {
  const out = [];
  if (expected === actual) return out;
  const a = expected && typeof expected === "object" ? expected : null;
  const b = actual && typeof actual === "object" ? actual : null;
  if (!a || !b) return [{ path, expected, actual }];
  for (const key of [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()) {
    out.push(...diffReadback(a[key], b[key], path ? `${path}.${key}` : key));
  }
  return out;
}

export function requireReadback(expected, actual, label = "READBACK") {
  const diff = diffReadback(expected, actual);
  require(diff.length === 0, label + "_DIFFERENT");
  return true;
}

// After finishing one scope, the next scope of the same source may change only
// the whitelisted keys (normally date/window); every other readback field must
// be identical.  At least one allowed key has to differ, so a stale readback
// can never be reused as the next scope.
export function nextScopeReadback(previous, current, allowed = ["date", "window", "partial"]) {
  require(previous && current && previous.dataset === current.dataset,
    "NEXT_SCOPE_DIFFERENT_SOURCE");
  const changed = diffReadback(previous, current).map((d) => d.path.split(".")[0]);
  require(changed.length > 0, "NEXT_SCOPE_NOT_CHANGED");
  require(changed.every((key) => allowed.includes(key)), "NEXT_SCOPE_UNEXPECTED_DIFFERENCE");
  return changed;
}

// A unique observed option is chosen from the opened fresh snapshot; the
// caller supplies the labels it actually read, never a cached id.  Re-observe
// happens after every input.  Pass clear/confirm only when that page has them.
export async function selectSingleStore(session, { snapshot, storeName, open, clear, option,
  confirm, verify }) {
  require(typeof storeName === "string" && storeName.trim() === storeName && storeName,
    "SINGLE_STORE_NAME_REQUIRED");
  let snap = snapshot || await session.observe();
  async function hit(desc, what) {
    require(desc && desc.name, "STORE_STEP_REQUIRED");
    const node = session.find(snap, desc);
    if (desc.action) await session.perform(snap, node, desc.action);
    else await session.invoke(snap, node);
    snap = await session.observe();
    return what;
  }
  await hit(open, "open");
  if (clear) await hit(clear, "clear");
  await hit({ ...option, name: option.name || storeName }, "option");
  if (confirm) await hit(confirm, "confirm");
  if (typeof verify === "function") require(await verify(snap.tree, snap), "STORE_READBACK_FAILED");
  else require(typeof snap.tree === "string" && snap.tree.includes(storeName),
    "STORE_READBACK_FAILED");
  return snap;
}

// Set the page's fields and prove the readback equals the intended window.
// `fields` is an array of {name, role, value}; the fresh observed node name is
// the control label, and the resulting node value must be exactly `value`.
export async function setWindowReadback(session, { snapshot, fields }) {
  require(Array.isArray(fields) && fields.length, "WINDOW_FIELDS_REQUIRED");
  let snap = snapshot || await session.observe();
  for (const field of fields) {
    require(typeof field.value === "string" && field.value, "WINDOW_VALUE_REQUIRED");
    const node = session.find(snap, { name: field.name, role: field.role });
    await session.set(snap, node, field.value);
    snap = await session.observe();
  }
  for (const field of fields) {
    const matches = session.nodes(snap).filter((n) => n.role === field.role
      && n.name === field.name && n.value === field.value);
    require(matches.length === 1, "WINDOW_READBACK_MISMATCH");
  }
  return snap;
}

// ---- download directory observation --------------------------------------

const TEMP_FILE = /^\.|\.(crdownload|download|part|partial|tmp|temp|filepart)$/i;

export async function inventory(dir) {
  const rows = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const info = await lstat(join(dir, entry.name));
    rows.push({ name: entry.name, size: info.size, mtimeMs: info.mtimeMs, ino: info.ino });
  }
  rows.sort((a, b) => a.name.localeCompare(b.name));
  return rows;
}

export function newFiles(before, after) {
  const known = new Set(before.map((x) => x.name));
  return after.filter((x) => !known.has(x.name) && !TEMP_FILE.test(x.name));
}

export function sameFileState(a, b) {
  return !!a && !!b && a.name === b.name && a.ino === b.ino
    && a.mtimeMs === b.mtimeMs && a.size === b.size;
}

// Register `before = await inventory(dir)` BEFORE the single export click.
// Two consecutive identical inventory reads (name+inode+mtime+size) and a
// rejected temporary name are both required.  Never deletes or renames a file.
export async function waitForNewFile(dir, before, { attempts = 30, intervalMs = 2000,
  sleepFn = sleep, listFn = inventory } = {}) {
  const known = new Set(before.map((x) => x.name));
  let previous = null;
  for (let i = 1; i <= attempts; i += 1) {
    const now = await listFn(dir);
    const fresh = now.filter((x) => !known.has(x.name) && !TEMP_FILE.test(x.name));
    if (fresh.length > 1) return { status: "ambiguous", attempts: i, files: fresh };
    if (fresh.length === 1) {
      if (sameFileState(previous, fresh[0]) && fresh[0].size > 0) {
        return { status: "new_file", attempts: i, file: fresh[0] };
      }
      previous = fresh[0];
    } else {
      previous = null;
    }
    if (i < attempts) await sleepFn(intervalMs);
  }
  return { status: "pending", attempts, note: "check the download list/task before any retry" };
}
