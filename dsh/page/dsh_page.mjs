import { allowedControl, queryButton } from "./controls.mjs";
// DeepSeek Harness page adapter: parse the macOS accessibility text returned
// by CuaWindow.getAccessibilityTree and dispatch observed element actions.
//
// Only the documented public cua methods are used:
//   cua.getCapabilities(), cua.listApps()
//   app.getWindows(), app.getWindow(id), app.pressKey/typeText (macOS keyboard)
//   window.getAccessibilityTree(), window.invoke(id), window.click(id),
//   window.setValue(id, value)
// A new tree read replaces the app snapshot, so every action is tied to one
// observation epoch.  Callers must re-observe after any dispatched input.

export class PageError extends Error {
  constructor(code, detail = "") {
    super(code);
    this.code = code;
    this.detail = detail;
  }
}

const FLAGS = new Set(["disabled", "focused", "selected"]);

function quotedEnd(text, start) {
  // text[start] === '"'
  let i = start + 1;
  while (i < text.length) {
    if (text[i] === "\\") { i += 2; continue; }
    if (text[i] === '"') return i + 1;
    i += 1;
  }
  throw new PageError("ax_unterminated_string");
}

function bracketEnd(text, start) {
  let depth = 0, quote = false;
  for (let i = start; i < text.length; i += 1) {
    const c = text[i];
    if (quote) { if (c === "\\") i += 1; else if (c === '"') quote = false; continue; }
    if (c === '"') quote = true;
    else if (c === "[") depth += 1;
    else if (c === "]") { depth -= 1; if (depth === 0) return i + 1; }
  }
  throw new PageError("ax_unterminated_list");
}

function parseValue(text, start) {
  if (text[start] === '"') return JSON.parse(text.slice(start, quotedEnd(text, start)));
  if (text[start] === "[") return JSON.parse(text.slice(start, bracketEnd(text, start)));
  const match = /^[^\s]+/.exec(text.slice(start));
  const token = match ? match[0] : "";
  if (token === "true") return true;
  if (token === "false") return false;
  if (/^-?\d+(?:\.\d+)?$/.test(token)) return Number(token);
  return token;
}

/**
 * Parse the exact text shape emitted by the macOS CUA AXTextFormatter:
 *   "  - [7] AXButton \"查询\" actions=[\"Press\"]"
 * Lines without an element id are kept with id=null (e.g. truncation notes).
 */
export function parseAccessibilityTree(text) {
  const nodes = [];
  const lines = String(text ?? "").split(/\r?\n/);
  for (let lineNo = 0; lineNo < lines.length; lineNo += 1) {
    const line = lines[lineNo];
    const match = /^(\s*)- (?:\[(\d+)\]\s+)?(.*)$/.exec(line);
    if (!match) continue;
    const rest = match[3];
    const space = rest.indexOf(" ");
    const role = space < 0 ? rest : rest.slice(0, space);
    const node = {
      line: lineNo + 1, depth: Math.floor(match[1].length / 2),
      id: match[2] ?? null, role, name: "", value: null, valueWritable: null,
      enabled: true, focused: false, selected: false, expanded: null,
      actions: [], attrs: {}, raw: line.trim(),
    };
    let i = space < 0 ? rest.length : space;
    while (i < rest.length) {
      while (i < rest.length && rest[i] === " ") i += 1;
      if (i >= rest.length) break;
      if (rest.startsWith("= ", i) && rest[i + 2] === '"') {
        const end = quotedEnd(rest, i + 2);
        node.value = JSON.parse(rest.slice(i + 2, end));
        i = end;
        continue;
      }
      if (rest[i] === '"') {
        const end = quotedEnd(rest, i);
        const textValue = JSON.parse(rest.slice(i, end));
        if (!node.name) node.name = textValue;
        i = end;
        continue;
      }
      let j = i;
      while (j < rest.length && rest[j] !== " ") j += 1;
      let token = rest.slice(i, j);
      let value = true;
      const eq = rest.indexOf("=", i);
      if (eq >= 0 && eq < j) {
        const key = rest.slice(i, eq);
        value = parseValue(rest, eq + 1);
        if (Array.isArray(value) && key === "actions") node.actions = value;
        else if (key === "value") node.value = value;
        else if (key === "valueWritable") node.valueWritable = value;
        else node.attrs[key] = value;
        i = eq + 1;
        if (rest[i] === '"') i = quotedEnd(rest, i);
        else if (rest[i] === "[") i = bracketEnd(rest, i);
        else { while (i < rest.length && rest[i] !== " ") i += 1; }
        continue;
      }
      if (FLAGS.has(token)) {
        if (token === "disabled") node.enabled = false;
        if (token === "focused") node.focused = true;
        if (token === "selected") node.selected = true;
      } else {
        node.attrs[token] = true;
      }
      i = j;
    }
    nodes.push(node);
  }
  return nodes;
}

export function findNodes(nodes, spec = {}) {
  const role = spec.role ? (Array.isArray(spec.role) ? new Set(spec.role) : new Set([spec.role])) : null;
  const exact = spec.name ?? spec.nameEquals ?? null;
  const includes = spec.nameIncludes ?? null;
  const actionable = spec.actionable !== false;
  return nodes.filter((node) => {
    if (role && !role.has(node.role)) return false;
    if (exact !== null && node.name !== exact) return false;
    if (includes !== null && !node.name.includes(includes)) return false;
    if (actionable && (node.id === null || !node.enabled)) return false;
    return true;
  });
}

export function findUnique(nodes, spec = {}) {
  const found = findNodes(nodes, spec);
  if (found.length !== 1) {
    throw new PageError(found.length ? "control_ambiguous" : "control_missing",
      `${spec.name ?? spec.nameIncludes ?? "?"} matched ${found.length}`);
  }
  return found[0];
}

/** Check a capability snapshot (cua.getCapabilities()) before any UI work. */
export function checkCapabilities(capabilities) {
  if (!capabilities || typeof capabilities !== "object") throw new PageError("capabilities_missing");
  const problems = [];
  if (capabilities.sessionLocked !== false) problems.push("desktop_locked_or_unknown");
  const permissions = capabilities.permissions ?? {};
  if (permissions.accessibility !== true) problems.push("accessibility_denied");
  if (permissions.screenRecording !== true) problems.push("screen_recording_denied");
  if (capabilities.platform !== "macos") problems.push("platform_not_macos");
  return {
    ok: problems.length === 0, problems,
    systemInput: capabilities.systemInput === true,
    keyboard: capabilities.keyboard ?? [], browser: capabilities.browser === false ? null : capabilities.browser,
  };
}

/** Read-only capability snapshot; writes nothing and moves no pointer. */
export async function collectCapabilities(cua) {
  const capabilities = await cua.getCapabilities();
  let apps = [];
  try { apps = await cua.listApps(); } catch { /* optional */ }
  return {
    capabilities,
    apps: apps.map((app) => ({
      id: app.id, displayName: app.displayName, running: app.isRunning,
      pid: app.pid ?? null,
    })),
  };
}

/** Narrow visible window rows to candidate 美团管家 windows; never activates. */
export function browserWindowCandidates(windows, { titleIncludes = "美团管家", titleEquals = null } = {}) {
  return (windows ?? []).filter((row) => {
    if (row.isOnScreen === false || row.onCurrentSpace === false) return false;
    const title = String(row.title ?? "");
    return titleEquals !== null ? title === titleEquals : title.includes(titleIncludes);
  });
}

export class DshPage {
  /**
   * @param {object} opts { win, app?, now? } - app only for macOS app-scope keys.
   * The window object must expose getAccessibilityTree and element actions.
   */
  constructor({ win, app = null, assertFocus = null, now = () => Date.now() } = {}) {
    if (!win) throw new PageError("window_required");
    this.win = win;
    this.app = app;
    this.assertFocus = assertFocus;
    this.now = now;
    this.epoch = 0;
    this.observedWindowId = null;
    this.nodes = null;
    this.issuedIds = new Set();
    this.uncertain = null;   // set after a throw, cleared only by explicit reconciliation
    this.dirty = false;      // after a dispatched action the old tree is stale
    this.observedAt = null;
  }

  async observe(options = {}) {
    this.dirty = true;
    const text = await this.win.getAccessibilityTree({
      details: true, maxElements: options.maxElements ?? 4000, maxDepth: options.maxDepth ?? 80,
      ...(options.includeMenus ? { includeMenus: true } : {}),
    });
    if (typeof text !== "string") throw new PageError("accessibility_text_missing");
    this.text = text;
    this.nodes = parseAccessibilityTree(text);
    this.epoch += 1;
    this.observedWindowId = this.win.windowId ?? null;
    for (const node of this.nodes) {
      node.observation = this.epoch;
      Object.freeze(node.attrs);
      Object.freeze(node.actions);
      Object.freeze(node);
    }
    Object.freeze(this.nodes);
    this.dirty = false;
    this.observedAt = this.now();
    this.issuedIds = new Set(this.nodes.filter((n) => n.id !== null).map((n) => `${this.epoch}:${n.id}`));
    return this.nodes;
  }

  _node(nodeOrSpec) {
    if (!this.nodes) throw new PageError("observe_required");
    if (this.dirty) throw new PageError("stale_observation");
    if (nodeOrSpec && typeof nodeOrSpec === "object" && Object.hasOwn(nodeOrSpec, "id")) {
      // Identity, not a forgeable {id, observation} copy, decides validity.
      if (!this.nodes.includes(nodeOrSpec)) throw new PageError("invalid_node_reference");
      if (nodeOrSpec.observation !== this.epoch) throw new PageError("stale_observation");
      if (!this.issuedIds.has(`${this.epoch}:${nodeOrSpec.id}`)) throw new PageError("stale_observation");
      return nodeOrSpec;
    }
    if (nodeOrSpec?.nameIncludes != null) throw new PageError("exact_control_required");
    return findUnique(this.nodes, nodeOrSpec);
  }

  _permit(permit, control) {
    if (this.observedWindowId !== (this.win.windowId ?? null))
      throw new PageError("observed_window_changed");
    // Must be a callback evaluated at this exact input; no constant authorisation.
    if (typeof permit !== "function") throw new PageError("permit_callback_required");
    let ok;
    try { ok = permit(control); } catch { throw new PageError("input_permit_denied"); }
    if (ok && typeof ok.then === "function") throw new PageError("permit_async_not_allowed");
    if (ok !== true) throw new PageError("input_permit_denied");
  }

  /** Public, one-shot permit evaluation for callers (e.g. navigation callbacks). */
  assertPermit(permit) { this._permit(permit); }

  /** Mark the current accessibility snapshot stale after a host navigation. */
  invalidate() { this.dirty = true; }

  _focusGate() {
    // cua.getState() currently returns only {apps, browsers}; no focusedWindowId
    // exists in the public API.  App-scope keyboard is therefore refused unless
    // the host provides an authoritative same-call focus witness.
    if (this.observedWindowId === null || this.observedWindowId !== (this.win.windowId ?? null))
      throw new PageError("observed_window_changed");
    if (typeof this.assertFocus !== "function") throw new PageError("global_input_focus_unproven");
    let ok;
    try { ok = this.assertFocus(); } catch { throw new PageError("global_input_focus_denied"); }
    if (ok !== true) throw new PageError("global_input_focus_denied");
  }

  async _act(nodeOrSpec, operation, { permit, ...args } = {}, nativeSave = false) {
    if (this.uncertain) throw new PageError("reconcile_required", this.uncertain);
    const node = this._node(nodeOrSpec);
    if (node.id === null || !node.enabled) throw new PageError("control_not_actionable");
    if (!allowedControl(node, {nativeSave})) throw new PageError("unsafe_control");
    if (queryButton(node) && this.nodes.filter(queryButton).length !== 1)
      throw new PageError("query_ambiguous");
    // The permission check happens in this call, not from an old snapshot.
    this._permit(permit, node);
    this.dirty = true; // in doubt once the operation is started
    try {
      const result = await operation(node, args);
      if (result && result.dispatched === false) {
        this.dirty = true;
        throw new PageError("not_dispatched");
      }
      this.dirty = true;
      if (result?.dispatched !== true) throw new PageError("input_result_unknown");
      return result;
    } catch (error) {
      if (error instanceof PageError && (error.code === "input_permit_denied" ||
          error.code === "reconcile_required" || error.code === "stale_observation")) throw error;
      if (error instanceof PageError && error.code === "not_dispatched") throw error;
      this.uncertain = { code: error?.code ?? "input_result_unknown", at: this.now() };
      throw new PageError("input_result_unknown", error?.message ?? "");
    }
  }

  async _globalAct(operation, permit) {
    if (this.uncertain) throw new PageError("reconcile_required", this.uncertain);
    if (!this.nodes) throw new PageError("observe_required");
    if (this.dirty) throw new PageError("stale_observation");
    this._permit(permit);
    this._focusGate();
    this.dirty = true;
    try {
      const result = await operation();
      if (result && result.dispatched === false) throw new PageError("not_dispatched");
      if (result?.dispatched !== true) throw new PageError("input_result_unknown");
      return result;
    } catch (error) {
      if (error instanceof PageError && (error.code === "not_dispatched" ||
          error.code === "input_permit_denied" || error.code === "reconcile_required")) throw error;
      this.uncertain = { code: error?.code ?? "input_result_unknown", at: this.now() };
      throw new PageError("input_result_unknown", error?.message ?? "");
    }
  }

  invoke(nodeOrSpec, options = {}) {
    return this._act(nodeOrSpec, (node) => this.win.invoke(node.id), options);
  }

  /** Use only an action the latest observation actually advertises for this node. */
  performAction(nodeOrSpec, action, options = {}) {
    const node = this._node(nodeOrSpec); // fail before wiring the closure
    if (!/^(AX)?(Press|ScrollToVisible|ShowMenu)$/.test(action))
      throw new PageError("action_not_advertised");
    const matched = node.actions.find((name) => name === action || name === "AX" + action);
    if (!matched) throw new PageError("action_not_advertised");
    return this._act(nodeOrSpec, (current) => this.win.performAction(current.id, matched, options.argument), options);
  }

  click(nodeOrSpec, options = {}) {
    return this._act(nodeOrSpec, (node) => this.win.click(node.id), options);
  }

  saveDownload(node, panel, parent, options) {
    if (!panel?.windowId || panel.windowId !== this.win.windowId || !parent?.windowId ||
        panel.parentWindowId !== parent.windowId || !panel.appName || parent.appName !== panel.appName ||
        !["存储", "保存", "Save"].includes(node.name) || node.role !== "AXButton" ||
        this.nodes.some(n => /查询方案|替换|覆盖|已存在|replace|overwrite/i.test(n.raw)))
      throw new PageError("save_panel_unproven");
    return this._act(node, (current) => this.win.invoke(current.id), options, true);
  }

  setValue(nodeOrSpec, value, options = {}) {
    return this._act(nodeOrSpec, (node) => this.win.setValue(node.id, value), options);
  }

  /** Window-directed scrolling is fenced like an element input (permit, fresh tree). */
  scroll(options, { permit } = {}) {
    if (this.uncertain) return Promise.reject(new PageError("reconcile_required", this.uncertain));
    if (!this.nodes) return Promise.reject(new PageError("observe_required"));
    if (this.dirty) return Promise.reject(new PageError("stale_observation"));
    this._permit(permit);
    this.dirty = true;
    return this.win.scroll(options).then((result) => {
      if (result && result.dispatched === false) throw new PageError("not_dispatched");
      if (result?.dispatched !== true) throw new PageError("input_result_unknown");
      return result;
    }).catch((error) => {
      if (error instanceof PageError && error.code === "not_dispatched") throw error;
      this.uncertain = { code: error?.code ?? "input_result_unknown", at: this.now() };
      throw new PageError("input_result_unknown", error?.message ?? "");
    });
  }

  /** macOS advertises keyboard=['app']; use the app object, never invent win.pressKey. */
  pressKey(key, modifiers = [], options = {}) {
    if (!this.app || typeof this.app.pressKey !== "function") throw new PageError("app_keyboard_unavailable");
    return this._globalAct(() => this.app.pressKey(key, modifiers), options.permit);
  }

  typeText(text, options = {}) {
    const target = this.app?.typeText ? this.app : this.win;
    if (typeof target.typeText !== "function") throw new PageError("type_text_unavailable");
    return this._globalAct(() => target.typeText(text), options.permit);
  }

  /** Call only after the caller has checked the unresolved result externally. */
  reconcile(known = false) {
    if (!known) throw new PageError("reconciliation_not_known");
    this.uncertain = null;
    this.dirty = true;
  }
}
