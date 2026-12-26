import { queryButton } from "./controls.mjs";
// Business (自助营业取数) helper actions on top of DshPage.
// Labels come from the existing official business download skill; no screen
// coordinate, row number or element id is persisted.  Every click needs the
// caller's one-shot permit and the driver re-reads before the next input.

import { PageError, findNodes, findUnique } from "./dsh_page.mjs";

export const BUSINESS_LABELS = {
  reportCenter: "报表中心",
  selfService: "自助营业取数",
  plan: "全量数据",
  query: "查询",
  export: "导出",
  downloadList: "下载清单记录",
  download: "下载",
};

const CHECK_ROLES = new Set(["AXCheckBox", "AXRadioButton", "AXMenuItem"]);

function nodeByName(page, name, role = null) {
  return findUnique(page.nodes, role ? { name, role } : { name });
}

function textOf(node) {
  return `${node.name ?? ""} ${node.value ?? ""} ${node.attrs?.help ?? ""}`;
}

function nodeText(page) {
  return page.nodes.map((node) => `${node.name ?? ""} ${node.value ?? ""}`).join("\n");
}

export async function enterBusinessReport(page, { permit, navigate, url = "https://pos.meituan.com/web/operation/main#/" }) {
  if (!page.nodes) throw new PageError("observe_required");
  if (page.dirty) throw new PageError("stale_observation");
  // If already on the business report screen this is a read-only no-op.
  if (findNodes(page.nodes, { name: BUSINESS_LABELS.selfService, actionable: false }).length) return "already";
  if (typeof navigate === "function") {
    // A navigation callback is still input: it may not run without a fresh
    // callback permit.  Only the known Meituan host is accepted.
    let target;
    try { target = new URL(url); } catch { throw new PageError("navigation_url_invalid"); }
    if (target.protocol !== "https:" || target.hostname !== "pos.meituan.com")
      throw new PageError("navigation_host_not_allowed");
    page.assertPermit(permit);
    page.invalidate(); // the old tree is stale before navigation starts
    let result;
    try {
      result = await navigate(url);
    } catch {
      page.uncertain = { code: "navigation_result_unknown", at: page.now() };
      throw new PageError("navigation_result_unknown");
    }
    if (result && result.dispatched === false) throw new PageError("not_dispatched");
    return "navigated";
  }
  await page.invoke(nodeByName(page, BUSINESS_LABELS.reportCenter), { permit });
  return "dispatched";
}

export async function choosePlan(page, { permit, name = BUSINESS_LABELS.plan }) {
  await page.invoke(nodeByName(page, name), { permit });
}

export async function clickQuery(page, { permit }) {
  const hits = page.nodes.filter(queryButton);
  if (hits.length !== 1) throw new PageError("query_missing_or_ambiguous");
  await page.invoke(hits[0], { permit });
}

export async function clickExport(page, { permit }) {
  await page.invoke(nodeByName(page, BUSINESS_LABELS.export), { permit });
}

export async function openDownloadList(page, { permit }) {
  await page.invoke(nodeByName(page, BUSINESS_LABELS.downloadList), { permit });
}

// ---------------------------------------------------------------------------
// Date range
// ---------------------------------------------------------------------------

const DATE_VALUE = /(\d{4})[-/](\d{2})[-/](\d{2})/g;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function datesIn(text) {
  const found = [];
  for (const match of String(text ?? "").matchAll(DATE_VALUE)) {
    found.push(`${match[1]}-${match[2]}-${match[3]}`);
  }
  return found;
}

function isDateField(node) {
  if (!node || !(String(node.role).includes("TextField") || node.role === "AXComboBox")) return false;
  const label = `${node.name ?? ""} ${node.attrs?.placeholder ?? ""}`;
  return /营业日期|开始日期|结束日期/.test(label);
}

function dateNodes(page) {
  const fields = page.nodes.filter(isDateField);
  if (!fields.length) throw new PageError("date_field_not_found");
  let start = fields.filter((node) => /开始/.test(node.name ?? node.attrs?.placeholder ?? ""));
  let end = fields.filter((node) => /结束/.test(node.name ?? node.attrs?.placeholder ?? ""));
  if (start.length === 1 && end.length === 1 && start[0] !== end[0]) return { start: start[0], end: end[0] };
  // Only fall back to DOM order when the page gives a single unambiguous
  // 营业日期 range control with exactly two date values.
  if (fields.length === 1) return { single: fields[0] };
  if (fields.length === 2) return { start: fields[0], end: fields[1] };
  throw new PageError("date_field_ambiguous");
}

/** Read the visible range.  It is a check, not proof that a query was run. */
export function readBusinessDates(page) {
  if (!page.nodes) throw new PageError("observe_required");
  const fields = dateNodes(page);
  if (fields.single) {
    const dates = datesIn(`${fields.single.value ?? ""} ${fields.single.name ?? ""}`);
    if (!dates.length) throw new PageError("date_value_unreadable");
    return { start: dates[0], end: dates[dates.length - 1] };
  }
  const startDates = datesIn(`${fields.start.value ?? ""} ${fields.start.name ?? ""}`);
  const endDates = datesIn(`${fields.end.value ?? ""} ${fields.end.name ?? ""}`);
  if (!startDates.length || !endDates.length) throw new PageError("date_value_unreadable");
  return { start: startDates[0], end: endDates[endDates.length - 1] };
}

export async function setBusinessDateRange(page, { start, end, permit }) {
  if (!ISO_DATE.test(start || "") || !ISO_DATE.test(end || "") || start > end)
    throw new PageError("date_range_invalid");
  if (!page.nodes) throw new PageError("observe_required");

  async function apply(kind, value) {
    for (let attempt = 0; attempt < 2; attempt += 1) {
      const fields = dateNodes(page);
      const node = fields.single ?? fields[kind];
      if (!node) throw new PageError("date_field_missing");
      if (node.valueWritable !== true) throw new PageError("date_field_not_writable");
      await page.setValue(node, value, { permit });
      await page.observe(); // re-locate after every input; old ids are dead
      const current = readBusinessDates(page);
      // Check only the field just applied: the other end is set afterwards.
      if ((kind === "start" && current.start === value)
          || (kind === "end" && current.end === value)) return;
      // A re-rendered page may keep the old date.  One more fresh attempt is
      // allowed; after that this control is considered without progress.
    }
    throw new PageError("date_set_no_progress");
  }

  if (dateNodes(page).single) {
    // A single free-form range input is not in the observed label contract;
    // write the common "start 至 end" text and let the readback check decide.
    await page.setValue(dateNodes(page).single, `${start} 至 ${end}`, { permit });
    await page.observe();
    const current = readBusinessDates(page);
    if (current.start !== start || current.end !== end) throw new PageError("date_readback_mismatch");
    return current;
  }
  await apply("start", start);
  await apply("end", end);
  const current = readBusinessDates(page);
  if (current.start !== start || current.end !== end) throw new PageError("date_readback_mismatch");
  return current;
}

// ---------------------------------------------------------------------------
// Metrics / checked field selection
// ---------------------------------------------------------------------------

export function readMetricSelection(page) {
  const boxes = page.nodes.filter((node) => CHECK_ROLES.has(node.role));
  return {
    all: boxes.map((node) => node.name).filter(Boolean),
    selected: boxes.filter((node) => node.selected === true).map((node) => node.name).filter(Boolean),
  };
}

export async function ensureMetrics(page, { fields, permit }) {
  const wanted = [...new Set(fields || [])].filter(Boolean);
  if (!wanted.length) throw new PageError("metric_fields_required");
  for (const name of wanted) {
    let selected = false;
    for (let attempt = 0; attempt < 2 && !selected; attempt += 1) {
      const node = page.nodes.find((n) => CHECK_ROLES.has(n.role) && n.name === name && n.enabled);
      if (!node) throw new PageError("metric_field_missing", name);
      if (node.selected === true) { selected = true; break; }
      const press = node.actions.find((a) => a === "Press" || a === "AXPress");
      if (press) await page.performAction(node, press, { permit });
      else await page.invoke(node, { permit });
      await page.observe();
    }
    if (!selected) {
      const now = page.nodes.find((n) => CHECK_ROLES.has(n.role) && n.name === name);
      if (!now || now.selected !== true) throw new PageError("metric_selection_no_progress", name);
    }
  }
  const selected = readMetricSelection(page).selected;
  if (selected.length !== wanted.length || wanted.some((name) => !selected.includes(name)))
    throw new PageError("metric_selection_mismatch");
  return selected;
}

// ---------------------------------------------------------------------------
// Store picker: clear, scroll, select exactly the expected stores
// ---------------------------------------------------------------------------

export function readSelectedStoreNames(page) {
  return page.nodes.filter((node) => CHECK_ROLES.has(node.role) && node.selected === true)
    .map((node) => node.name).filter(Boolean);
}

export function readSelectedStoreCount(page) {
  const match = /已选\s*(\d+)\s*个/.exec(nodeText(page));
  return match ? Number(match[1]) : null;
}

function storeCheckbox(page, name) {
  const matches = page.nodes.filter((node) => CHECK_ROLES.has(node.role) && node.name === name && node.enabled);
  if (matches.length > 1) throw new PageError("store_ambiguous", name);
  return matches[0] ?? null;
}

function snapshotSignature(page) {
  return page.nodes.map((n) => `${n.role}:${n.name}:${n.selected ? 1 : 0}:${n.value ?? ""}`).join("|");
}

async function pressStore(page, node, permit) {
  const press = node.actions.find((a) => a === "Press" || a === "AXPress");
  if (press) await page.performAction(node, press, { permit });
  else await page.invoke(node, { permit });
  await page.observe();
}

/**
 * Scroll the store list one step.  `scrollPoint` may be supplied by the host
 * from a fresh screenshot; otherwise the centre of the single observed
 * AXScrollArea bounds is used.  DSH window.scroll accepts integers -10..10.
 */
export async function scrollStoreListOnce(page, { permit, scrollPoint = null, lines = 8 }) {
  let point = scrollPoint;
  if (!point) {
    const areas = page.nodes.filter((node) =>
      ["AXScrollArea", "AXList", "AXOutline", "AXTable"].includes(node.role)
      && Array.isArray(node.attrs?.bounds) && node.attrs.bounds.length === 4
      && node.attrs.bounds[2] > 0 && node.attrs.bounds[3] > 0);
    if (!areas.length) throw new PageError("scroll_area_not_found");
    const area = areas.sort((a, b) =>
      (b.attrs.bounds[2] * b.attrs.bounds[3]) - (a.attrs.bounds[2] * a.attrs.bounds[3]))[0];
    const [x, y, width, height] = area.attrs.bounds;
    point = { x: Math.round(x + width / 2), y: Math.round(y + height / 2) };
  }
  await page.scroll({ x: point.x, y: point.y, deltaLinesX: 0,
    deltaLinesY: -Math.min(10, Math.max(1, Math.abs(lines))) }, { permit });
  await page.observe();
}

/**
 * Select exactly `expected` stores after clearing existing choices.
 * The list is scanned in small chunks: select every visible expected store,
 * scroll one step, re-observe, repeat.  Two consecutive identical observations
 * after a scroll stop the loop (store_list_no_progress) instead of spinning.
 */
export async function selectStoresByScrolling(page, { expected, permit, maxScrolls = 24,
  scrollPoint = null, lines = 8 }) {
  const wanted = [...new Set(expected || [])];
  if (!wanted.length || wanted.length !== (expected || []).length)
    throw new PageError("expected_stores_invalid");
  if (!page.nodes) throw new PageError("observe_required");

  const clear = page.nodes.find((node) => node.name === "清空" && node.enabled);
  if (clear) {
    const press = clear.actions.find((a) => a === "Press" || a === "AXPress");
    if (press) await page.performAction(clear, press, { permit });
    else await page.invoke(clear, { permit });
    await page.observe();
  }

  const chosen = new Set(readSelectedStoreNames(page).filter((name) => wanted.includes(name)));
  let lastSignature = snapshotSignature(page);
  let stagnant = 0;

  for (let step = 0; step < maxScrolls && chosen.size < wanted.length; step += 1) {
    let progressed = false;
    for (const name of wanted) {
      if (chosen.has(name)) continue;
      const node = storeCheckbox(page, name);
      if (!node) continue;
      if (node.selected !== true) await pressStore(page, node, permit);
      const after = storeCheckbox(page, name);
      if (!after) throw new PageError("store_selection_no_progress", name);
      if (after.selected === true) { chosen.add(name); progressed = true; }
      else if (step === maxScrolls - 1) throw new PageError("store_selection_no_progress", name);
      if (progressed) break; // the tree changed: re-scan from a fresh snapshot
    }
    if (chosen.size === wanted.length) break;
    if (progressed) { stagnant = 0; lastSignature = snapshotSignature(page); continue; }
    await scrollStoreListOnce(page, { permit, scrollPoint, lines });
    const signature = snapshotSignature(page);
    if (signature === lastSignature) stagnant += 1; else { stagnant = 0; lastSignature = signature; }
    if (stagnant >= 2) throw new PageError("store_list_no_progress");
  }
  if (chosen.size !== wanted.length) throw new PageError("store_selection_incomplete");

  const extra = readSelectedStoreNames(page).filter((name) => !wanted.includes(name));
  if (extra.length) throw new PageError("unexpected_selected_store");
  const count = readSelectedStoreCount(page);
  if (count !== null && count !== wanted.length) throw new PageError("store_count_mismatch");

  const confirm = page.nodes.find((node) => node.name === "确定" && node.enabled);
  if (confirm) await page.invoke(confirm, { permit });
  return wanted;
}

// ---------------------------------------------------------------------------
// Query -> refresh -> stable readback
// ---------------------------------------------------------------------------

/**
 * Click 查询 once, then re-read until `readState` reports settled.  Two
 * consecutive identical readbacks with no progress stop the loop.
 * readState(nodes, page) must return e.g. {settled:true, resultCount:...}.
 */
export async function refreshBusinessReadback(page, { permit, readState, maxReads = 4,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)), waitMs = 0 }) {
  await clickQuery(page, { permit });
  let previous = null;
  let stagnant = 0;
  for (let attempt = 0; attempt < maxReads; attempt += 1) {
    await page.observe();
    const state = readState(page.nodes, page);
    if (state && state.settled === true) return state;
    const signature = JSON.stringify(state);
    if (signature === previous) stagnant += 1; else stagnant = 0;
    previous = signature;
    if (stagnant >= 2) throw new PageError("readback_no_progress");
    if (attempt + 1 < maxReads) await sleep(waitMs);
  }
  throw new PageError("readback_not_settled");
}

// ---------------------------------------------------------------------------
// Download list / native save panel
// ---------------------------------------------------------------------------

/** All nodes carrying the business report title and the frozen date range. */
export function businessDownloadRows(page, dateRange) {
  const normalize = (value) => String(value).replaceAll("/", "-");
  const wanted = normalize(dateRange);
  return page.nodes.filter((node) => {
    const text = normalize(textOf(node));
    return text.includes("营业分组表") && text.includes(wanted);
  });
}

/**
 * Bind a download-list row to the unique new task ID from the complete
 * inventory.  `rows` must be structured rows from the host:
 *   {taskId, label, dateRange, status}
 * A generic "导出完成" somewhere on the page is never evidence for this row.
 */
export function uniqueNewDownloadRow({ rows, taskIds, priorTaskIds, label, dateRange = null }) {
  if (!Array.isArray(taskIds) || !Array.isArray(priorTaskIds) || !Array.isArray(rows))
    throw new PageError("download_inventory_incomplete");
  if (!taskIds.every((id) => typeof id === "string" && id) || new Set(taskIds).size !== taskIds.length
      || !priorTaskIds.every((id) => taskIds.includes(id)))
    throw new PageError("download_inventory_invalid");
  const newIds = taskIds.filter((id) => !priorTaskIds.includes(id));
  if (newIds.length !== 1) throw new PageError("download_new_item_ambiguous");
  const taskId = newIds[0];
  if (!rows.every((row) => row && typeof row === "object" && typeof row.taskId === "string" && row.taskId))
    throw new PageError("download_row_task_unbound");
  const matches = rows.filter((row) => row.taskId === taskId
    && String(row.label ?? "").includes(label)
    && row.status === "导出完成"
    && (dateRange === null || String(row.dateRange ?? "").replaceAll("/", "-")
      === String(dateRange).replaceAll("/", "-")));
  if (matches.length !== 1) throw new PageError("download_new_row_not_verified");
  return { row: matches[0], taskId };
}

/**
 * A native save panel belongs to the parent browser window only if the app
 * owner agrees and either an explicit parentWindowId link or containing
 * window geometry proves the relationship.  Never accept a panel just by name.
 */
export function assertSavePanel(panelWindow, parentWindow, expectedAppName = null) {
  if (!panelWindow || typeof panelWindow !== "object") throw new PageError("save_panel_not_observed");
  if (!parentWindow || typeof parentWindow !== "object") throw new PageError("save_panel_parent_required");
  const appOf = (window) => window.appName ?? window.application ?? "";
  if (!panelWindow.appName && !panelWindow.application) throw new PageError("save_panel_app_unproven");
  const appName = appOf(panelWindow);
  if (appName !== appOf(parentWindow)) throw new PageError("save_panel_wrong_app");
  if (expectedAppName && appName !== expectedAppName) throw new PageError("save_panel_wrong_app");
  if (panelWindow.windowId === parentWindow.windowId) throw new PageError("save_panel_is_parent");
  if (panelWindow.parentWindowId !== undefined && panelWindow.parentWindowId !== parentWindow.windowId)
    throw new PageError("save_panel_wrong_parent");
  const inside = (child, parent) => {
    const c = child.bounds, p = parent.bounds;
    if (!c || !p || c.length !== 4 || p.length !== 4) return false;
    return c[0] >= p[0] && c[1] >= p[1]
      && c[0] + c[2] <= p[0] + p[2] && c[1] + c[3] <= p[1] + p[3];
  };
  if (panelWindow.parentWindowId !== parentWindow.windowId && !inside(panelWindow, parentWindow))
    throw new PageError("save_panel_parent_unproven");
  return { windowId: panelWindow.windowId, title: panelWindow.title ?? "" };
}

/**
 * Set the filename in an already-observed save panel (same panel window) and
 * click its Save control.  It refuses overwrite/replace prompts and cannot
 * change the directory.  Use assertSavePanel first with the parent window.
 */
export async function saveWithNativePanel(panelPage, { filename, permit, panel, parent }) {
  assertSavePanel(panel, parent);
  if (!panel.parentWindowId || panel.windowId !== panelPage.win.windowId ||
      !/^[^/\\]+\.(xlsx|zip)$/i.test(filename))
    throw new PageError("save_panel_unproven");
  if (!panelPage.nodes) throw new PageError("observe_required");
  if (panelPage.nodes.some((node) => /替换|覆盖|已存在|replace/i.test(textOf(node))))
    throw new PageError("save_panel_overwrite_prompt");
  const fields = panelPage.nodes.filter((node) => /存储为|保存为|名称|name/i.test(node.name ?? "")
    && String(node.role).includes("TextField"));
  if (fields.length !== 1) throw new PageError("save_panel_name_field_ambiguous");
  if (fields[0].valueWritable !== true) throw new PageError("save_panel_name_not_writable");
  await panelPage.setValue(fields[0], filename, { permit });
  await panelPage.observe();
  const after = panelPage.nodes.find((node) => String(node.role).includes("TextField")
    && /存储为|保存为|名称|name/i.test(node.name ?? ""));
  if (!after || after.value !== filename) throw new PageError("save_panel_name_not_changed");
  const buttons = panelPage.nodes.filter((node) => ["AXButton"].includes(node.role)
    && ["存储", "保存", "Save"].includes(node.name) && node.enabled);
  if (buttons.length !== 1) throw new PageError("save_panel_button_ambiguous");
  await panelPage.saveDownload(buttons[0], panel, parent, { permit });
  return "dispatched";
}
