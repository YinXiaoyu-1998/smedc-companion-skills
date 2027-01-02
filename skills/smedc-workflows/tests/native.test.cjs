const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const filename = path.join(__dirname, "../scripts/native-adapters.js");
// Record connector calls even when a provider error would otherwise be caught.
const mailCalls = [];
test.afterEach(() => assert.deepEqual(mailCalls.splice(0), []));
const factory = () => {
  const create = vm.runInNewContext(fs.readFileSync(filename, "utf8"), {
    setTimeout,
    clearTimeout,
  });
  return (tools, options = {}) =>
    create(new Proxy(tools, {
      get(target, name) {
        if (typeof name === "string" && name.includes("__gmail_"))
          return async () => { mailCalls.push(name); throw new Error("Mail is disabled"); };
        return target[name];
      },
    }), {
      officialBinding: {
        entryName: "smedc",
        namespace: "mcp__smedc__",
        serviceOrigin: "https://api.smedatacenter.xyz",
      },
      ...options,
    });
};
const hostTask = {
  id: "task-new",
  kind: "cron",
  projectId: "project-new",
  executionEnvironment: "local",
  status: "PAUSED",
  rrule: "FREQ=DAILY;BYHOUR=3;BYMINUTE=45",
  model: "gpt-6.1-sol",
  reasoningEffort: "high",
  notificationPolicy: "failed_runs_only",
  prompt: "Use installed workflow",
};
test("install reads native host schedule and repeats without a duplicate task", async () => {
  let creates = 0;
  let actual = hostTask;
  const journal = {};
  const tools = {
    mcp__codex_app__list_projects: async () => ({
      projects: [{ id: "project-new", type: "local" }],
    }),
    mcp__codex_app__automation_update: async (input) => {
      if (input.mode === "create") {
        creates++;
        actual = { ...hostTask, ...input };
      }
      return {
        content: [
          { type: "text", text: "Created automation in the app." },
          {
            type: "text",
            text: JSON.stringify({
              automationId: "task-new",
              mode: input.mode,
              status: "PAUSED",
            }),
          },
        ],
      };
    },
    exec_command: async () => ({
      exit_code: 0,
      output: JSON.stringify(actual),
    }),
  };
  const native = factory()(tools, { localScript: "/isolated/workflow.py" });
  const input = {
    workflowId: "flow",
    projectId: "project-new",
    prompt: "Use installed workflow",
    name: "Example",
    rrule: hostTask.rrule,
    model: hostTask.model,
    reasoningEffort: "high",
    timezone: "Asia/Shanghai",
    platform: "macos",
  };
  await native.install(input, journal, async () => {});
  await native.install(input, journal, async () => {});
  assert.equal(creates, 1);
  assert.equal(journal.hostSnapshot.state, "paused");
});
test("lost host create response is not retried on a repeated install", async () => {
  let creates = 0;
  const journal = {};
  const native = factory()({
    mcp__codex_app__list_projects: async () => ({ projects: [{ id: "p" }] }),
    mcp__codex_app__automation_update: async () => {
      creates++;
      throw new Error("timeout");
    },
  });
  const input = {
    workflowId: "w",
    projectId: "p",
    platform: "macos",
    timezone: "Asia/Shanghai",
    model: "gpt-6.1-sol",
    reasoningEffort: "high",
    name: "Synthetic",
    prompt: "Use installed workflow",
    rrule: "FREQ=DAILY;BYHOUR=3;BYMINUTE=45",
  };
  await assert.rejects(native.install(input, journal, async () => {}));
  await assert.rejects(
    native.install(input, journal, async () => {}),
    /unknown/,
  );
  assert.equal(creates, 1);
});
test("legacy email intents stop locally before checking or claiming any action", async () => {
  let requests = 0;
  const native = factory()({
    mcp__smedc__manage_workflow_run: async () => { requests++; },
    mcp__smedc__record_workflow_action: async () => { requests++; },
  });
  for (const removed of ["sendEmail", "gmailIdentity", "reconcileEmail"])
    assert.equal(native[removed], undefined);
  for (const purpose of ["weekly_report", "review_drafts", "exception"]) {
    const intent = { actionId: "old", identity: { kind: "email", purpose } };
    for (const invoke of [native.claim, native.check])
      await assert.rejects(invoke({}, intent), { code: "WORKFLOW_EMAIL_DISABLED" });
  }
  assert.equal(requests, 0);
});

test("email history is recovered only from central receipts without rewriting unknown results", async () => {
  const actions = ["intent", "unknown", "confirmed"].map((state) => ({
    actionId: "old-" + state, runId: "old", state, identity: { kind: "email" },
    ...(state === "intent" ? {} : { receipt: { state, receiptId: "old-" + state } }),
  }));
  const expected = structuredClone(actions);
  const native = factory()({
    mcp__smedc__get_workflow_status: async () => ({
      workflowId: "workflow", runActionRefs: actions, nextRunActionCursor: null,
    }),
    mcp__smedc__record_workflow_action: async ({ operation }) => {
      assert.equal(operation.kind, "get");
      return { actions };
    },
  });
  const saved = [];
  const summary = await native.recoverActions({ workflowId: "workflow", runId: "old" },
    async page => saved.push(page));
  assert.equal(summary.confirmed, 1);
  assert.equal(summary.unresolved, 2);
  assert.deepEqual(saved[0].actions, expected);
});

test("migration previews and sealed bundles cannot enable workflow email", async () => {
  const native = factory()({});
  for (const key of ["draftNotification", "delivery"]) {
    const configuration = { [key]: { enabled: true, recipients: ["old@example.test"] } };
    const bundle = { manifest: { workflows: [{ configuration }] } };
    const saved = { migration: { confirmationDigest: "old" } };
    await assert.rejects(native.migrate("flow", bundle, {}, () => {}), { code: "WORKFLOW_EMAIL_DISABLED" });
    await assert.rejects(native.installation("flow", { kind: "migration_preview", manifest: bundle.manifest }),
      { code: "WORKFLOW_EMAIL_DISABLED" });
    await assert.rejects(native.advanceMigration("flow", bundle, saved, "imported", "old", () => {}),
      { code: "WORKFLOW_EMAIL_DISABLED" });
    assert.equal(configuration[key].enabled, true);
  }
});

test("long native operation renews its lease and retains uncertain outcome after renewal failure", async () => {
  let timer;
  let renews = 0;
  let finish;
  const durable = [];
  const clock = {
    setTimeout: (fn) => {
      timer = fn;
      return 1;
    },
    clearTimeout: () => {
      timer = undefined;
    },
  };
  const native = factory()(
    {
      mcp__smedc__manage_workflow_run: async () => {
        renews++;
        if (renews === 2) throw new Error("revoked");
        return {};
      },
    },
    { timers: clock },
  );
  const session = {
    workflowId: "w",
    installationId: "i",
    runId: "r",
    assignmentEpoch: 1,
    controlVersion: 1,
    renewAfterSeconds: 30,
  };
  const operation = native.withLease(
    session,
    { stage: "download", effect: "external_write" },
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
    async (event) => durable.push(event),
  );
  await new Promise((resolve) => setImmediate(resolve));
  timer();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(renews, 1);
  timer();
  await new Promise((resolve) => setImmediate(resolve));
  finish({ jobId: "original-job" });
  await assert.rejects(operation, /lease/i);
  assert.equal(durable.at(-1).state, "unknown");
  assert.equal(durable.at(-1).result.jobId, "original-job");
  await assert.rejects(native.check(session, { actionId: "next" }), /lease/i);
});
test("host activation is refused when the central assignment belongs to another installation", async () => {
  let updates = 0;
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => ({
      workflowId: "w",
      controlState: "active",
      assignedInstallationId: "another",
      capability: {
        id: "enterprise-workflows-v1",
        version: "1.2.0",
        configurationSchemaVersion: 1,
        minimumLauncherVersion: "0.29.0",
      },
    }),
    mcp__codex_app__automation_update: async () => {
      updates++;
    },
  });
  await assert.rejects(
    native.setHostState(
      {
        workflowId: "w",
        enterpriseKey: "demo",
        workflowType: "weekly-business-report",
        installationId: "mine",
        handoff: {
          kind: "legacy_paused",
          acknowledged: true,
          proofHash: "a".repeat(64),
          confirmedAt: "2026-11-02T00:00:00Z",
        },
      },
      { workflowId: "w", taskId: "task", hostSnapshot: {} },
      "enabled",
      async () => {},
    ),
    /assignment/i,
  );
  assert.equal(updates, 0);
});
test("a stored legacy migration bundle previews without grants and keeps its original hashes", async () => {
  const sourceSnapshotHash = "a".repeat(64);
  const workflow = {
    workflowId: "weekly",
    configuration: { type: "weekly-business-report", storeNames: ["Demo"] },
    completedActions: [],
    unresolved: [],
  };
  const source = {
    ...workflow,
    authorizations: [{ kind: "email" }],
  };
  const chunk = [{ workflowId: workflow.workflowId, completedActions: [], unresolved: [] }];
  const page = { sequence: 1, chunk, chunkHash: "b".repeat(64) };
  const bundle = {
    manifest: { sourceSnapshotHash, targetVersion: 2, workflows: [source] },
    pages: [page],
    chunkCount: 2,
    recordCount: 0,
    chunksDigest: "c".repeat(64),
  };
  const operations = [];
  const native = factory()({
    mcp__smedc__manage_workflow_installation: async ({ workflowId, operation }) => {
      assert.equal(workflowId, "weekly");
      operations.push(JSON.parse(JSON.stringify(operation)));
      return { migrationId: "original", version: operations.length,
        ...(operation.kind === "migration_seal" ? { sealedAt: "now" } : {}) };
    },
  });
  const state = await native.migrate("weekly", bundle, {}, async () => {});
  assert.equal(state.migrationId, "original");
  assert.deepEqual(operations, [
    { kind: "migration_preview", manifest: { ...bundle.manifest, workflows: [workflow] } },
    { kind: "migration_append", migrationId: "original", expectedVersion: 1, ...page },
    {
      kind: "migration_seal", migrationId: "original", expectedVersion: 2,
      chunkCount: 2, recordCount: 0, chunksDigest: bundle.chunksDigest,
    },
  ]);
  assert.deepEqual(bundle.manifest.workflows[0].authorizations, [{ kind: "email" }]);
});

test("a fresh machine discovers all migration pages and restores original unknown metadata without old local state", async () => {
  const crypto = require("node:crypto");
  const hash = (value) =>
    crypto.createHash("sha256").update(JSON.stringify(value)).digest("hex");
  const chunks = [
    [
      {
        completedActions: [],
        recoveryItems: [
          {
            disposition: "open",
            itemId: "unfinished",
            kind: "business",
            scope: {
              kind: "report",
              storeNames: ["Demo"],
              window: { endDate: "2025-10-26", startDate: "2025-10-20" },
            },
            stage: "delivering",
          },
        ],
        unresolved: [],
        workflowId: "weekly",
      },
    ],
    [
      {
        completedActions: [],
        recoveryItems: [
          {
            disposition: "waived",
            itemId: "waived-evidence",
            kind: "evidence",
            resolutionReason: "Explicit legacy waiver",
            scope: { kind: "unknown_scope", reason: "missing_local_evidence" },
            stage: "finished",
          },
        ],
        unresolved: [],
        workflowId: "weekly",
      },
    ],
  ];
  // Literal objects are in canonical key order; independent crypto computes the expected chain.
  const chunkHashes = chunks.map(hash);
  let chain = "0".repeat(64);
  chunks.forEach((_, i) => (chain = hash([chain, i, chunkHashes[i], 1])));
  const summary = {
    migrationId: "discovered-migration",
    workflowIds: ["daily", "reviews", "weekly"],
    stage: "imported",
    sourceSnapshotHash: "a".repeat(64),
    recordCount: 2,
    chunkCount: 2,
    chunksDigest: chain,
    targetVersion: 1,
    createdAt: "2026-10-01T00:00:00Z",
  };
  const archived = [];
  let created = 0;
  const current = {
    workflowId: "weekly",
    enterpriseKey: "demo-enterprise",
    workflowType: "weekly-business-report",
    version: 7,
    integration: { version: 4 },
    controlVersion: 3,
    assignmentEpoch: 2,
    assignedInstallationId: "old-managed",
    configuration: { delivery: { recipients: ["new-owner@example.test"] } },
    capability: {
      id: "enterprise-workflows-v1",
      version: "1.2.0",
      configurationSchemaVersion: 1,
      minimumLauncherVersion: "0.29.0",
    },
  };
  const tools = {
    mcp__smedc__query_enterprise_workflows: async () => current,
    mcp__smedc__get_workflow_status: async () => ({
      ...current,
      pendingActions: [
        { actionId: "unknown-mail", runId: "old-run", state: "unknown" },
      ],
      nextActionCursor: null,
      migrations: [summary],
      nextMigrationCursor: null,
      installations: [
        {
          installationId: "old-managed",
          hostSnapshot: {
            cron: "current-confirmed-schedule",
            model: "gpt-6.1-sol",
            state: "paused",
          },
        },
      ],
    }),
    mcp__smedc__record_workflow_action: async () => ({
      actions: [
        {
          actionId: "unknown-mail",
          state: "unknown",
          identity: { kind: "email" },
          identityHash: "b".repeat(64),
          artifactHash: "c".repeat(64),
          correlationMarker: "original-provider-marker",
        },
      ],
    }),
    mcp__smedc__manage_workflow_installation: async ({ operation }) => {
      const i = operation.cursor ?? 0;
      return {
        ...summary,
        manifest: {
          workflows: [
            {
              workflowId: "weekly",
              configuration: {
                delivery: { recipients: ["obsolete-owner@example.test"] },
              },
              hostSnapshot: { cron: "historical-schedule" },
            },
          ],
        },
        chunks: [{ sequence: i, chunk: chunks[i], chunkHash: chunkHashes[i] }],
        nextCursor: i === 0 ? 1 : null,
      };
    },
    mcp__codex_app__automation_update: async () => {
      created++;
    },
  };
  let state;
  const restored = await factory()(tools).restoreMachine(
    {
      enterpriseKey: "demo-enterprise",
      workflowType: "weekly-business-report",
    },
    async (value) => {
      state = value;
    },
    async (page) => {
      archived.push(page);
      return "local-page-" + archived.length;
    },
  );
  assert.equal(restored.configurationVersion, 7);
  assert.equal(restored.hostSnapshot.cron, "current-confirmed-schedule");
  assert.equal(restored.pendingActionCount, 1);
  assert.equal(restored.recoveryItemCounts.open, 1);
  assert.equal(restored.recoveryItemCounts.waived, 1);
  assert.equal(
    archived.find((p) => p.kind === "pending_actions").actions[0]
      .correlationMarker,
    "original-provider-marker",
  );
  assert.equal(archived.filter((p) => p.kind === "migration_chunk").length, 2);
  assert.equal(state.restorationComplete, true);
  assert.equal(restored.readyForActivation, false);
  assert.equal(created, 0);
});

test("the actual local audit bridge persists redacted full errors and preserves the tool result", async () => {
  const os = require("node:os"),
    cp = require("node:child_process");
  const run = fs.realpathSync(
    fs.mkdtempSync(path.join(os.tmpdir(), "smedc-audit-")),
  );
  const logger = path.join(__dirname, "../scripts/audit_log.py");
  const source = fs.readFileSync(
    path.join(__dirname, "../scripts/audited-tool.js"),
    "utf8",
  );
  const audit = vm.runInNewContext(source);
  const original = {
    isError: true,
    content: [
      { type: "text", text: "Synthetic full failure; Bearer SYNTHETIC_SECRET" },
    ],
  };
  try {
    const tools = {
      exec_command: async ({ cmd }) => {
        try {
          return {
            exit_code: 0,
            output: cp.execFileSync("/bin/sh", ["-c", cmd], {
              encoding: "utf8",
            }),
          };
        } catch (error) {
          return {
            exit_code: error.status,
            output: String(error.stdout) + String(error.stderr),
          };
        }
      },
    };
    const result = await audit(
      tools,
      logger,
      run,
      { stage: "query", tool: "synthetic", effect: "read" },
      async () => original,
      "python3",
    );
    assert.equal(result, original);
    const file = fs
      .readdirSync(path.join(run, "call-audit"))
      .find((name) => name.endsWith(".json"));
    const persisted = JSON.parse(
      fs.readFileSync(path.join(run, "call-audit", file), "utf8"),
    );
    assert.equal(persisted.status, "failed");
    assert(!JSON.stringify(persisted).includes("SYNTHETIC_SECRET"));
    assert(JSON.stringify(persisted).includes("Synthetic full failure"));
  } finally {
    fs.rmSync(run, { recursive: true, force: true });
  }
});
async function checkScheduledGoalMaintenance(workflowType) {
  let actual,
    creates = 0,
    updates = 0;
  const tools = {
    mcp__codex_app__list_projects: async () => ({
      projects: [{ id: "project-new", type: "local" }],
    }),
    mcp__codex_app__automation_update: async (input) => {
      if (input.mode === "create") {
        creates++;
        actual = { ...hostTask, ...input, id: "task-new" };
      }
      if (input.mode === "update") {
        updates++;
        actual = { ...actual, ...input };
      }
      return { automationId: "task-new" };
    },
    exec_command: async () => ({
      exit_code: 0,
      output: JSON.stringify(actual),
    }),
  };
  const native = factory()(tools, { localScript: "/isolated/workflow.py" }),
    journal = {};
  const input = {
    workflowId: workflowType,
    name: "Example",
    prompt: "Use installed workflow",
    rrule: hostTask.rrule,
    model: hostTask.model,
    reasoningEffort: "high",
    projectId: "project-new",
    platform: "macos",
    timezone: "Asia/Shanghai",
  };
  await native.install(input, journal, async () => {});
  const legacyPrompt = [
    "核验安装锁和依赖，加载锁定版本的 smedc-workflows 定时运行入口及 native adapter。",
    "使用下方绑定的 workflowId，先调用 native.beginGoal({ workflowId, goalRequested: true })。本定时任务明确授权由该入口创建或复用持久 Goal。",
    "不要直接调用 create_goal。入口成功后再按定时运行流程核对中央运行并开始业务。",
    "自动任务禁用邮件，旧邮件动作只读核对中央历史。不检查或调用邮箱工具。按已保存的企微配置交接。",
    "",
    "Use updated versioned workflow",
  ].join("\n");
  actual.prompt = legacyPrompt;
  await native.install(
    { ...input, prompt: legacyPrompt, update: true },
    journal,
    async () => {},
  );
  assert.equal(creates, 1);
  assert.equal(updates, 1);
  assert.ok(actual.prompt.startsWith("核验安装锁"));
  assert.ok(
    actual.prompt.includes("native.beginGoal({ workflowId, goalRequested: true })"),
  );
  assert.match(actual.prompt, /不要直接调用 create_goal/);
  assert.match(actual.prompt, /mode=current_chat/);
  assert.match(actual.prompt, /仅每日入库.*native\.nextDailyRun.*native\.finishDailyRun/);
  assert.equal(actual.prompt.match(/native\.beginGoal/g).length, 1);
  assert.match(actual.prompt, /自动任务禁用邮件/);
  assert.match(actual.prompt, /Use updated versioned workflow$/);
  const installedPrompt = actual.prompt;
  await native.install(
    { ...input, prompt: installedPrompt, update: true },
    journal,
    async () => {},
  );
  assert.equal(actual.prompt, installedPrompt);
  assert.equal(actual.rrule, hostTask.rrule);
  assert.equal(actual.model, hostTask.model);
  assert.equal(actual.reasoningEffort, hostTask.reasoningEffort);
  assert.equal(journal.taskId, "task-new");
}

for (const workflowType of [
  "meituan-daily-ingestion",
  "meituan-review-operations",
  "weekly-business-report",
]) {
  test(`package maintenance updates the same paused ${workflowType} task with the Goal entrypoint`, () =>
    checkScheduledGoalMaintenance(workflowType),
  );
}
test("activation cannot mutate central installation state while its real local host task is active", async () => {
  let mutations = 0;
  const tools = {
    mcp__smedc__query_enterprise_workflows: async () => ({
      workflowId: "w",
      assignedInstallationId: "i",
      controlState: "active",
      capability: {
        id: "enterprise-workflows-v1",
        version: "1.2.0",
        configurationSchemaVersion: 1,
        minimumLauncherVersion: "0.29.0",
      },
    }),
    exec_command: async () => ({
      exit_code: 0,
      output: JSON.stringify({ id: "task", kind: "cron", status: "ACTIVE" }),
    }),
    mcp__smedc__manage_workflow_installation: async () => {
      mutations++;
    },
  };
  const native = factory()(tools, { localScript: "/isolated/workflow.py" });
  await assert.rejects(
    native.activate(
      {
        workflowId: "w",
        enterpriseKey: "demo",
        workflowType: "meituan-daily-ingestion",
        installationId: "i",
        handoff: {
          kind: "legacy_paused",
          acknowledged: true,
          proofHash: "a".repeat(64),
          confirmedAt: "2026-11-02T00:00:00Z",
        },
      },
      { workflowId: "w", taskId: "task", hostSnapshot: { taskId: "task" } },
      async () => {},
    ),
    /PAUSED/,
  );
  assert.equal(mutations, 0);
});

test("workflow discovery forwards the enterprise filter and pagination and preserves the page", async () => {
  const filters = { enterpriseKey: "demo", cursor: "page-2", limit: 1 };
  const page = {
    workflows: [
      { enterpriseKey: "demo", workflowType: "weekly-business-report" },
    ],
    nextCursor: "page-3",
    needsConfiguration: false,
    setupUrl: "https://example.test/admin/test-org/workflows/demo",
    capability: {
      id: "enterprise-workflows-v1",
      version: "1.2.0",
      configurationSchemaVersion: 1,
      minimumLauncherVersion: "0.29.0",
    },
  };
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async (input) => {
      assert.deepEqual(JSON.parse(JSON.stringify(input)), {
        query: { mode: "list", ...filters },
      });
      return { structuredContent: { data: page } };
    },
  });
  assert.deepEqual(await native.discover(filters), page);
});

test("workflow detail requires the compatible live launcher minimum", async () => {
  const selector = {
    enterpriseKey: "demo",
    workflowType: "weekly-business-report",
  };
  const detail = {
    ...selector,
    workflowId: "weekly",
    version: 2,
    capability: {
      id: "enterprise-workflows-v1",
      version: "1.2.0",
      configurationSchemaVersion: 1,
      minimumLauncherVersion: "0.29.0",
    },
  };
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async (input) => {
      assert.deepEqual(JSON.parse(JSON.stringify(input)), {
        query: { mode: "detail", ...selector },
      });
      return { structuredContent: { data: detail } };
    },
  });
  assert.deepEqual(await native.getWorkflow(selector), detail);

  detail.capability.minimumLauncherVersion = "0.28.0";
  await assert.rejects(
    native.getWorkflow(selector),
    /WORKFLOW_VERSION_INCOMPATIBLE/,
  );
});

test("the native bridge refuses missing official bindings and foreign server suffix matches", async () => {
  let calls = 0;
  const tools = {
    mcp__smedc__query_enterprise_workflows: async () => {
      calls++;
    },
    mcp__other__query_enterprise_workflows: async () => {
      calls++;
    },
  };
  await assert.rejects(
    factory()(tools, { officialBinding: null }).getWorkflow({
      enterpriseKey: "demo",
      workflowType: "weekly-business-report",
    }),
    /core-verified/,
  );
  await assert.rejects(
    factory()(tools, {
      smedcTools: {
        query_enterprise_workflows: "mcp__other__query_enterprise_workflows",
      },
    }).getWorkflow({
      enterpriseKey: "demo",
      workflowType: "weekly-business-report",
    }),
    /Nonofficial/,
  );
  assert.equal(calls, 0);
});
test("the concrete exec bridge roundtrips shell metacharacters as JSON data without executing them", async () => {
  const os = require("node:os"),
    cp = require("node:child_process");
  const run = fs.realpathSync(
      fs.mkdtempSync(path.join(os.tmpdir(), "smedc-shell-")),
    ),
    sentinel = path.join(run, "must-not-exist");
  const text =
    "Synthetic ' \" $(touch " +
    sentinel +
    ") `touch " +
    sentinel +
    "`\nStore 😀";
  const expected = {
    enterpriseName: text,
    storeName: text,
    sourceAccount: text,
  };
  try {
    const tools = {
      exec_command: async ({ cmd }) => {
        try {
          return {
            exit_code: 0,
            output: cp.execFileSync("/bin/sh", ["-c", cmd], {
              encoding: "utf8",
            }),
          };
        } catch (error) {
          return {
            exit_code: error.status,
            output: String(error.stdout) + String(error.stderr),
          };
        }
      },
    };
    const native = factory()(tools, {
      localScript: path.join(__dirname, "../scripts/workflow.py"),
    });
    const target = path.join(run, "state's data.json");
    await native.saveLocal(target, expected);
    assert.deepEqual(JSON.parse(fs.readFileSync(target, "utf8")), expected);
    assert.equal(fs.existsSync(sentinel), false);
    const alias = path.join(run, "alias");
    fs.symlinkSync(run, alias, "dir");
    await assert.rejects(
      native.saveLocal(path.join(alias, "rejected.json"), expected),
      (error) =>
        error.code === "LOCAL_CHECKPOINT_PERSISTENCE_FAILED" &&
        error.exitCode === 2 &&
        error.message.includes("Canonical state path required") &&
        error.toolResult.output.includes("Canonical state path required"),
    );
    assert.equal(fs.existsSync(path.join(run, "rejected.json")), false);
  } finally {
    fs.rmSync(run, { recursive: true, force: true });
  }
});

test("host readback records a user changed schedule instead of restoring a stale snapshot", async () => {
  let recorded;
  const actual = {
    id: "task",
    kind: "cron",
    status: "PAUSED",
    execution_environment: "local",
    name: "Example",
    prompt: "Use workflow",
    target: { type: "projectless" },
    rrule: "RRULE:FREQ=DAILY;BYHOUR=9;BYMINUTE=15",
    model: "gpt-6.1-sol",
    reasoning_effort: "high",
    notification_policy: "failed_runs_only",
  };
  const tools = {
    exec_command: async () => ({
      exit_code: 0,
      output: JSON.stringify(actual),
    }),
    mcp__codex_app__automation_update: async () => ({ automationId: "task" }),
    mcp__smedc__manage_workflow_installation: async ({ operation }) => {
      recorded = operation.hostSnapshot;
      return { version: 2 };
    },
  };
  const journal = {
    workflowId: "w",
    taskId: "task",
    hostSnapshot: {
      host: "codex",
      platform: "macos",
      taskId: "task",
      projectRef: "projectless",
      cron: "old-schedule",
      timezone: "Asia/Shanghai",
      model: "old-model",
      reasoningEffort: "low",
      state: "paused",
    },
  };
  await factory()(tools, { localScript: "/isolated/workflow.py" }).setHostState(
    { workflowId: "w", installationId: "i" },
    journal,
    "paused",
    async () => {},
  );
  assert.equal(recorded.cron, actual.rrule);
  assert.equal(recorded.model, actual.model);
  assert.equal(recorded.reasoningEffort, "high");
});

test("openRun rebinds the original run to current verified control and assignment", async () => {
  const snapshot = {
    workflowType: "meituan-daily-ingestion",
    window: { startDate: "2026-10-01", endDate: "2026-10-01" },
    configuration: { datasets: ["business"] },
  };
  const current = {
    capability: {
      id: "enterprise-workflows-v1",
      version: "1.2.0",
      configurationSchemaVersion: 1,
      minimumLauncherVersion: "0.29.0",
    },
    workflowId: "flow",
    controlState: "active",
    assignedInstallationId: "mac-a",
    assignmentEpoch: 1,
    controlVersion: 5,
  };
  const persisted = {
    workflowId: "flow",
    runId: "original-run",
    installationId: "mac-a",
    assignmentEpoch: 1,
    controlVersion: 2,
    snapshot,
  };
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => current,
    mcp__smedc__manage_workflow_run: async ({ workflowId, operation }) => {
      assert.equal(workflowId, "flow");
      assert.equal(operation.kind, "resume");
      assert.equal(operation.runId, "original-run");
      assert.equal(operation.installationId, current.assignedInstallationId);
      assert.equal(operation.assignmentEpoch, current.assignmentEpoch);
      assert.equal(operation.controlVersion, current.controlVersion);
      return { runId: "original-run", snapshot };
    },
  });
  const input = {
    enterpriseKey: "demo",
    workflowType: snapshot.workflowType,
    installationId: "mac-a",
    resume: persisted,
  };
  const resumed = await native.openRun(input);
  assert.deepEqual(resumed.snapshot, snapshot);
  current.assignedInstallationId = "mac-b";
  current.assignmentEpoch = 2;
  const adopted = await native.openRun({ ...input, installationId: "mac-b" });
  assert.equal(adopted.runId, "original-run");
  assert.deepEqual(adopted.snapshot.window, snapshot.window);
  await assert.rejects(native.openRun(input), /assigned elsewhere/);
});

test("cold recovery discovers an unfinished run on a later page instead of starting twice", async () => {
  const operations = [];
  const snapshot = {
    workflowType: "meituan-daily-ingestion",
    window: { startDate: "2026-11-02", endDate: "2026-11-02" },
  };
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => ({
      capability: {
        id: "enterprise-workflows-v1",
        version: "1.2.0",
        configurationSchemaVersion: 1,
        minimumLauncherVersion: "0.29.0",
      },
      workflowId: "flow",
      controlState: "active",
      assignedInstallationId: "mac",
      assignmentEpoch: 2,
      controlVersion: 3,
    }),
    mcp__smedc__get_workflow_status: async ({ cursor }) => ({
      workflowId: "flow",
      runs: cursor
        ? [
            {
              id: "original",
              finishedAt: null,
              workflowPackageVersion: "1.0.4",
            },
          ]
        : [{ id: "finished", finishedAt: "2026-11-01T00:00:00Z" }],
      nextCursor: cursor ? null : "page-2",
    }),
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      operations.push(operation);
      if (operation.kind === "start") throw new Error("WORKFLOW_BUSY");
      return { runId: "original", snapshot };
    },
  });
  const run = await native.recoverRun({
    workflowId: "flow",
    enterpriseKey: "demo",
    workflowType: snapshot.workflowType,
    installationId: "mac",
    packageVersion: "1.0.4",
    window: { startDate: "2026-11-03", endDate: "2026-11-03" },
  });
  assert.equal(run.runId, "original");
  assert.equal(run.snapshot.window.startDate, "2026-11-02");
  assert.equal(operations.length, 1);
  assert.equal(operations[0].kind, "resume");
  const upgraded = await native.recoverRun({
    workflowId: "flow",
    enterpriseKey: "demo",
    workflowType: snapshot.workflowType,
    installationId: "mac",
    packageVersion: "1.1.0",
  });
  assert.equal(upgraded.runId, "original");
  assert.equal(upgraded.installedPackageVersion, "1.1.0");
  assert.equal(operations[1].kind, "resume");
  await assert.rejects(
    native.recoverRun({
      workflowId: "flow",
      enterpriseKey: "demo",
      workflowType: snapshot.workflowType,
      installationId: "mac",
      packageVersion: "1.0.5",
    }),
    /original package version/,
  );
  assert.equal(operations.length, 2);
});

const authorizedGoal = { workflowId: "flow", goalRequested: true };

for (const prefix of ["", "goals__"]) {
  test(`Goal uses ${prefix || "flat"} tools to start, resume and complete the original Goal`, async () => {
    let goal = null;
    let created = 0;
    const updated = [];
    const native = factory()({
      [prefix + "get_goal"]: async () => ({ goal }),
      [prefix + "create_goal"]: async ({ objective }) => {
        created++;
        goal = { objective, status: "active" };
        return { goal };
      },
      [prefix + "update_goal"]: async ({ status }) => {
        updated.push(status);
        goal = { ...goal, status };
        return { goal };
      },
    });
    await assert.rejects(native.beginGoal({ workflowId: "flow" }), /Explicit/);
    await assert.rejects(native.completeGoal({ workflowId: "flow" }), /Explicit/);
    assert.equal((await native.beginGoal(authorizedGoal)).mode, "goal");
    assert.equal((await native.beginGoal(authorizedGoal)).goal, goal);
    assert.equal(created, 1);
    assert.match(goal.objective, /For daily ingestion, include any catch-up dates authorized/);
    assert.match(goal.objective, /Workflow email is disabled/);

    const mismatched = { ...authorizedGoal, workflowId: "other" };
    await assert.rejects(native.beginGoal(mismatched), /different Goal/);
    await assert.rejects(native.completeGoal(mismatched), /different Goal/);
    goal.status = "paused";
    await assert.rejects(native.beginGoal(authorizedGoal), /user resumption/);
    await assert.rejects(native.completeGoal(authorizedGoal), /user resumption/);
    assert.equal(created, 1);
    assert.deepEqual(updated, []);

    goal.status = "active";
    assert.equal((await native.completeGoal(authorizedGoal)).goal.status, "complete");
    assert.equal((await native.completeGoal(authorizedGoal)).goal.status, "complete");
    assert.deepEqual(updated, ["complete"]);
  });
}

test("Codex without independent Goal tools uses the current chat without creating an automation", async () => {
  const native = factory()({
    mcp__codex_app__automation_update: async () => assert.fail("unexpected automation"),
  });
  const current = await native.beginGoal(authorizedGoal);
  assert.equal(current.mode, "current_chat");
  assert.equal(current.goal, undefined);
  await assert.rejects(native.beginGoal({ workflowId: "flow" }), /Explicit/);
  await assert.rejects(native.beginGoal({ goalRequested: true }), /Stable workflow ID/);
  await assert.rejects(native.completeGoal(authorizedGoal), /Incomplete native Goal/);
});

test("a partially exposed or failing Goal toolset cannot fall back to current chat", async () => {
  const incomplete = factory()({ create_goal: async () => assert.fail("unexpected Goal creation") });
  await assert.rejects(incomplete.beginGoal(authorizedGoal), /Incomplete native Goal/);
  const malformed = factory()({ goals__get_goal: async () => ({}) });
  await assert.rejects(malformed.beginGoal(authorizedGoal), /Invalid native Goal response/);

  const denied = factory()({
    goals__get_goal: async () => ({ isError: true, structuredContent: { error: { code: "AUTH_REQUIRED" } } }),
    get_goal: async () => assert.fail("unexpected Goal read through another alias"),
  });
  await assert.rejects(denied.beginGoal(authorizedGoal), /AUTH_REQUIRED/);

  const timeout = factory()({
    get_goal: async () => ({ goal: null }),
    create_goal: async () => { throw new Error("Goal creation response timed out"); },
    update_goal: async () => assert.fail("unexpected Goal update"),
  });
  await assert.rejects(timeout.beginGoal(authorizedGoal), /timed out/);
});

test("a workflow mention inside another Goal does not give it ownership", async () => {
  const native = factory()({
    get_goal: async () => ({
      goal: { objective: "Another task. Mention SMEDC workflow flow: for reference", status: "active" },
    }),
  });
  await assert.rejects(native.beginGoal(authorizedGoal), /different Goal/);
  await assert.rejects(native.completeGoal(authorizedGoal), /different Goal/);
});

test("cold action recovery discovers terminal receipts without local action IDs and saves every page", async () => {
  const pages = [],
    reads = [];
  const native = factory()({
    mcp__smedc__get_workflow_status: async (input) => {
      assert.equal(input.workflowId, "flow");
      assert.equal(input.runId, "run");
      assert.equal(input.limit, 100);
      if (!input.actionCursor)
        return {
          workflowId: "flow",
          runActionRefs: [{ actionId: "a", runId: "run", state: "confirmed" }],
          nextRunActionCursor: "a",
        };
      assert.equal(input.actionCursor, "a");
      assert.equal(pages.length, 1, "persist before fetching the next page");
      return {
        workflowId: "flow",
        runActionRefs: [
          { actionId: "b", runId: "run", state: "unknown" },
          { actionId: "c", runId: "run", state: "failed" },
        ],
        nextRunActionCursor: null,
      };
    },
    mcp__smedc__record_workflow_action: async ({ operation }) => {
      assert.equal(operation.kind, "get");
      reads.push([...operation.actionIds]);
      return {
        actions: operation.actionIds.map((actionId) => ({
          actionId,
          runId: "run",
          state: { a: "confirmed", b: "unknown", c: "failed" }[actionId],
          receipt: {
            state: { a: "confirmed", b: "unknown", c: "failed" }[actionId],
            providerReceiptId: "synthetic-" + actionId,
          },
        })),
      };
    },
  });
  const result = await native.recoverActions(
    { workflowId: "flow", runId: "run" },
    async (page) => pages.push(page),
  );
  assert.equal(result.actionCount, 3);
  assert.equal(result.confirmed, 1);
  assert.equal(result.unresolved, 1);
  assert.equal(result.failed, 1);
  assert.deepEqual(reads, [["a"], ["b", "c"]]);
  assert.equal(pages[0].actions[0].receipt.providerReceiptId, "synthetic-a");
});

test("cold action recovery fails closed on an old service or a foreign run", async () => {
  let response = { workflowId: "flow", pendingActions: [] },
    lookups = 0;
  const native = factory()({
    mcp__smedc__get_workflow_status: async () => response,
    mcp__smedc__record_workflow_action: async () => {
      lookups++;
      return { actions: [] };
    },
  });
  const input = { workflowId: "flow", runId: "run" };
  await assert.rejects(
    native.recoverActions(input, async () => {}),
    /inventory unavailable/,
  );
  response = {
    workflowId: "flow",
    runActionRefs: [{ actionId: "a", runId: "other", state: "confirmed" }],
    nextRunActionCursor: null,
  };
  await assert.rejects(
    native.recoverActions(input, async () => {}),
    /cross-run/,
  );
  assert.equal(lookups, 0);
});

test("a blank daily host reuses the completed current window instead of creating duplicate work", async () => {
  const window = { startDate: "2026-11-02", endDate: "2026-11-02" };
  let starts = 0,
    workflowType = "meituan-daily-ingestion";
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => ({
      capability: {
        id: "enterprise-workflows-v1",
        version: "1.2.0",
        configurationSchemaVersion: 1,
        minimumLauncherVersion: "0.29.0",
      },
      workflowId: "flow",
      controlState: "active",
      assignedInstallationId: "mac",
      assignmentEpoch: 1,
      controlVersion: 3,
      version: 3,
      integration: { version: 2 },
    }),
    mcp__smedc__get_workflow_status: async () => ({
      workflowId: "flow",
      workflowType,
      assignedInstallationId: "mac",
      controlState: "active",
      observedAt: new Date().toISOString(),
      installations: [readyInstallation()],
      nextCursor: null,
      runs: [
        {
          id: "finished-original",
          status: "succeeded",
          finishedAt: "2026-11-03T03:00:00Z",
          snapshot: {
            workflowType,
            configurationVersion: 3,
            integrationVersion: 2,
            window,
          },
          summary: { status: "succeeded" },
        },
      ],
    }),
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      starts++;
      assert.equal(operation.kind, "start");
      return { runId: "fresh-run", snapshot: { workflowType, window } };
    },
  });
  const result = await native.recoverRun({
    workflowId: "flow",
    enterpriseKey: "demo",
    workflowType: "meituan-daily-ingestion",
    installationId: "mac",
    packageVersion: "1.0.6",
    window,
  });
  assert.equal(result.alreadyCompleted, true);
  assert.equal(result.runId, "finished-original");
  assert.equal(starts, 0);
  workflowType = "meituan-review-operations";
  const input = {
    workflowId: "flow",
    enterpriseKey: "demo",
    installationId: "mac",
    packageVersion: "1.0.6",
    window,
  };
  assert.equal(
    (await native.recoverRun({ ...input, workflowType })).runId,
    "fresh-run",
  );
  workflowType = "meituan-daily-ingestion";
  assert.equal(
    (
      await native.recoverRun({
        ...input,
        workflowType,
        backfill: { confirmationDigest: "synthetic-approved-preview" },
      })
    ).runId,
    "fresh-run",
  );
  assert.equal(starts, 2);
});

test("installation without an explicit schedule creates no native task", async () => {
  let creates = 0;
  const native = factory()({
    mcp__codex_app__automation_update: async () => {
      creates++;
    },
  });
  await assert.rejects(
    native.install(
      {
        workflowId: "flow",
        projectId: null,
        prompt: "Use workflow",
        name: "Example",
        model: "available-model",
        reasoningEffort: "high",
        timezone: "Asia/Shanghai",
        platform: "macos",
      },
      {},
      async () => {},
    ),
    /needs_configuration/,
  );
  assert.equal(creates, 0);
});

const preflightCapabilities = [
  "configuration", "permissions", "workspace", "dependencies", "host_schedule",
  "host_timezone", "host_model", "meituan_reviews", "download", "meituan_erp",
];
function readyInstallation() {
  return {
    installationId: "mac", state: "enabled", hostSnapshot: {},
    workflowPackageVersion: "1.0.6", firstRunVerification: "verified",
    readinessChecks: preflightCapabilities.map((capability) => ({
      capability, status: "ready", checkedAt: new Date().toISOString(),
    })),
  };
}
test("expired or missing checks stop a new run until actual results are recorded", async () => {
  const installation = readyInstallation();
  const workflowType = "meituan-review-operations";
  const input = { workflowId: "flow", workflowType, installationId: "mac", packageVersion: "1.0.6" };
  installation.readinessChecks.find(c => c.capability === "meituan_reviews").checkedAt =
    new Date(Date.now() - 86400000).toISOString();
  installation.readinessChecks = installation.readinessChecks.filter(c => c.capability !== "workspace");
  installation.readinessChecks.find(c => c.capability === "download").status = "unsupported";
  const operations = [];
  const starts = [];
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => ({
      capability: {
        id: "enterprise-workflows-v1", version: "1.2.0",
        configurationSchemaVersion: 1, minimumLauncherVersion: "0.29.0",
      },
      workflowId: "flow", assignedInstallationId: "mac", controlState: "active",
      version: 1, integration: { version: 1 }, assignmentEpoch: 1, controlVersion: 1,
    }),
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      starts.push(operation.kind);
      assert.equal(operations.length, 2);
      return { runId: "new-run", snapshot: { workflowType } };
    },
    mcp__smedc__get_workflow_status: async () => ({
      ...input, observedAt: new Date().toISOString(), installations: [installation],
      assignedInstallationId: "mac", controlState: "active",
    }),
    mcp__smedc__manage_workflow_installation: async ({ operation }) => {
      operations.push(operation);
      installation.readinessChecks = operation.checks;
      return installation;
    },
  });
  await assert.rejects(native.openRun(input), /workspace, meituan_reviews/);
  assert.equal(operations.length, 0);
  const recheck = (status) => async (names) => {
    assert.deepEqual(Array.from(names), status === "ready" ? ["meituan_reviews"] : ["workspace", "meituan_reviews"]);
    return Array.from(names, capability => ({
      capability, status: capability === "meituan_reviews" ? status : "ready",
      checkedAt: new Date(Date.now() - (status === "ready" ? 0 : 1000)).toISOString(),
    }));
  };
  await assert.rejects(native.openRun({ ...input, refreshChecks: recheck("needs_login") }), /meituan_reviews/);
  assert.equal(operations[0].kind, "record_checks");
  assert.equal(operations[0].firstRunVerification, "verified");
  assert.equal(starts.length, 0);
  assert.equal((await native.openRun({ ...input, refreshChecks: recheck("ready") })).runId, "new-run");
  assert.deepEqual(starts, ["start"]);
  await native.ensureRunReadiness(input);
  assert.equal(operations.length, 2);
  assert.equal(installation.readinessChecks.find(c => c.capability === "download").status, "unsupported");
});

function readinessStatus(installation = {}, status = {}) {
  const mac = readyInstallation();
  return {
    workflowId: "flow", workflowType: "meituan-daily-ingestion",
    assignedInstallationId: "mac", controlState: "active", observedAt: new Date().toISOString(),
    version: 8, integration: { version: 10 }, controlVersion: 1, assignmentEpoch: 1,
    installations: [{
      ...mac, launcherVersion: "0.35.0", workflowPackageVersion: "1.3.0", version: 7,
      readinessChecks: mac.readinessChecks.filter((check) => check.capability !== "workspace"),
      ...installation,
    }],
    runs: [], nextCursor: null, ...status,
  };
}

function activationFixture(state = "enabled", workflowType = "weekly-business-report") {
  const actual = {
    ...hostTask, execution_environment: "local", reasoning_effort: "high",
    notification_policy: "failed_runs_only",
  };
  const status = readinessStatus({
    state, hostSnapshot: { taskId: actual.id, state: "paused" },
    readinessChecks: readyInstallation().readinessChecks,
  }, { workflowType });
  const row = status.installations[0];
  const input = {
    workflowId: "flow", installationId: "mac", workflowType, packageVersion: "1.3.0",
    enterpriseKey: "demo", handoff: {
      kind: "legacy_paused", acknowledged: true, proofHash: "a".repeat(64),
      confirmedAt: status.observedAt,
    },
  };
  const journal = { workflowId: "flow", taskId: actual.id, hostSnapshot: row.hostSnapshot };
  const writes = [];
  const native = factory()({
    exec_command: async () => ({ exit_code: 0, output: JSON.stringify(actual) }),
    mcp__smedc__query_enterprise_workflows: async () => ({
      ...status, capability: {
        id: "enterprise-workflows-v1", version: "1.2.0",
        configurationSchemaVersion: 1, minimumLauncherVersion: "0.29.0",
      },
    }),
    mcp__smedc__get_workflow_status: async () => structuredClone(status),
    mcp__smedc__manage_workflow_installation: async ({ operation: op }) => {
      writes.push(op.kind);
      if (op.kind === "record_host") row.hostSnapshot = op.hostSnapshot;
      if (op.kind === "record_checks") {
        assert.equal(op.firstRunVerification, "not_run");
        row.readinessChecks = op.checks;
      }
      if (op.kind === "set_state") {
        assert.equal(op.expectedVersion, row.version);
        row.state = op.state;
      }
      row.version++;
      return structuredClone(row);
    },
    mcp__codex_app__automation_update: async (op) => {
      writes.push(op.status);
      actual.status = op.status;
      return {};
    },
  }, { localScript: "/isolated/workflow.py" });
  const activate = (refreshChecks) =>
    native.activate({ ...input, refreshChecks }, journal, async () => {});
  return { row, status, actual, writes, activate };
}

test("weekly upgrade reports stale capabilities and activates only with measured replacements", async () => {
  const { row, status, actual, writes, activate } = activationFixture();
  const expired = ["configuration", "permissions", "download"];
  const boundary = new Date(Date.parse(status.observedAt) - 86400000).toISOString();
  for (const check of row.readinessChecks)
    if (expired.includes(check.capability)) check.checkedAt = boundary;
  const optional = { capability: "email_identity", status: "ready", checkedAt: boundary };
  row.readinessChecks.push(optional);
  await assert.rejects(activate(), (error) => {
    assert.equal(error.code, "WORKFLOW_READINESS_REFRESH_REQUIRED");
    assert.deepEqual(Array.from(error.capabilities), expired);
    return true;
  });
  assert.equal(actual.status, "PAUSED");
  assert.deepEqual(writes, ["record_host"]);
  await activate(async (names) => {
    assert.deepEqual(Array.from(names), expired);
    return Array.from(names, (capability) => ({
      capability, checkedAt: new Date().toISOString(), status: "ready", nextStep: "",
    }));
  });
  assert.deepEqual(writes.slice(1), ["record_host", "record_checks", "set_state", "ACTIVE", "record_host"]);
  assert.ok(!row.readinessChecks.some(c => c.capability === optional.capability));
  assert.equal(row.readinessChecks.filter(c => c.capability === "assignment").length, 1);
  assert.equal(row.hostSnapshot.state, "enabled");
});

test("activation supports first installs and paused hosts but never enables failed or changed checks", async () => {
  for (const state of ["pending", "paused"]) {
    const f = activationFixture(state);
    await f.activate(() => assert.fail("current checks should be reused"));
    assert.equal(f.actual.status, "ACTIVE");
  }
  for (const scenario of ["failed", "incomplete", "changed", "edited"]) {
    const f = activationFixture("paused", "meituan-daily-ingestion");
    f.row.readinessChecks = f.row.readinessChecks.filter(c => c.capability !== "meituan_erp");
    await assert.rejects(f.activate(async (caps) => {
      assert.deepEqual(Array.from(caps), ["meituan_erp"]);
      if (scenario === "incomplete") return [];
      if (scenario === "changed") f.status.integration.version++;
      if (scenario === "edited") f.actual.rrule = "FREQ=WEEKLY";
      return [{ capability: "meituan_erp", checkedAt: new Date().toISOString(),
        status: scenario === "failed" ? "needs_login" : "ready", nextStep: "" }];
    }), { failed: /REFRESH_REQUIRED.*meituan_erp/, incomplete: /fresh results/,
      changed: /changed/, edited: /changed/ }[scenario]);
    assert.equal(f.actual.status, "PAUSED");
    assert.ok(!f.writes.includes("set_state"));
  }
});

test("review activation rejects revoked installs and replaces future timestamps without requiring download", async () => {
  const revoked = activationFixture("revoked");
  await assert.rejects(revoked.activate(), /registered paused host/);
  assert.deepEqual(revoked.writes, ["record_host"]);

  const f = activationFixture("pending", "meituan-review-operations");
  f.row.readinessChecks = f.row.readinessChecks.filter(c => c.capability !== "download");
  f.row.readinessChecks.find(c => c.capability === "meituan_reviews").checkedAt =
    new Date(Date.parse(f.status.observedAt) + 61000).toISOString();
  await f.activate(async (caps) => {
    assert.deepEqual(Array.from(caps), ["meituan_reviews"]);
    return [{ capability: "meituan_reviews", status: "ready", checkedAt: new Date().toISOString() }];
  });
  assert.equal(f.actual.status, "ACTIVE");
});

function checkReadiness({ pages, code = "WORKFLOW_SOURCE_UNAVAILABLE", failAgain = false }) {
  const operations = [];
  const native = factory()({
    mcp__smedc__get_workflow_status: async () => {
      assert.ok(pages.length, "unexpected status read");
      return pages.shift();
    },
    mcp__smedc__manage_workflow_installation: async ({ operation }) => {
      operations.push(operation);
      if (operations.length === 1 || failAgain)
        return { isError: true, structuredContent: { error: { code } } };
      return { installationId: operation.installationId, readinessChecks: operation.checks };
    },
  });
  const result = native.ensureRunReadiness({
    workflowId: "flow", workflowType: "meituan-daily-ingestion",
    installationId: "mac", packageVersion: "1.3.0",
    refreshChecks: async (capabilities) => Array.from(capabilities, (capability) => ({
      capability, status: "ready", checkedAt: new Date().toISOString(), nextStep: "",
    })),
  });
  return { operations, result };
}
const previousSuccess = {
  installationId: "mac", status: "succeeded", finishedAt: "2026-11-01T00:00:00Z",
  configurationVersion: 7, integrationVersion: 9, workflowPackageVersion: "1.3.0",
};
test("stale verification reuses the exact checks once after a status readback", async () => {
  for (const [code, firstRunVerification] of [
    ["WORKFLOW_SOURCE_UNAVAILABLE", "verified"], ["WORKFLOW_VERSION_CONFLICT", "not_run"],
  ]) {
    const { operations, result } = checkReadiness({
      code, pages: [readinessStatus(), readinessStatus({ firstRunVerification }, { runs: [previousSuccess] })],
    });
    await result;
    assert.deepEqual(operations.map((op) => op.firstRunVerification), ["verified", "not_run"]);
    assert.deepEqual(operations[1].checks, operations[0].checks);
    assert.ok(operations[1].checks.some((check) => check.capability === "workspace"));
  }
});
test("current success, incomplete history or binding changes on any page prevent a reset", async () => {
  const success = { ...previousSuccess, configurationVersion: 8, integrationVersion: 10 };
  for (const last of [
    readinessStatus({}, { runs: [success] }),
    readinessStatus({}, { version: 9 }),
    readinessStatus({}, { integration: { version: 11 } }),
    readinessStatus({ version: 8 }),
    readinessStatus({ state: "paused" }),
    readinessStatus({ workflowPackageVersion: "1.3.1" }),
    readinessStatus({}, { assignedInstallationId: "other" }),
    readinessStatus({}, { nextCursor: "page-2" }),
    readinessStatus({}, { runs: undefined }),
  ]) {
    const pages = [readinessStatus(), readinessStatus({}, { runs: [previousSuccess], nextCursor: "page-2" }), last];
    const { operations, result } = checkReadiness({ pages });
    await assert.rejects(result, { code: "WORKFLOW_SOURCE_UNAVAILABLE" });
    assert.equal(operations.length, 1);
    assert.equal(pages.length, 0);
  }
});
test("other errors and a failed fallback propagate without replay", async () => {
  for (const [code, pages, count] of [
    ["WORKFLOW_PERMISSION_DENIED", [readinessStatus()], 1],
    ["WORKFLOW_SOURCE_UNAVAILABLE", [readinessStatus({ firstRunVerification: "not_run" })], 1],
    ["WORKFLOW_VERSION_CONFLICT", [readinessStatus(), readinessStatus()], 1],
    ["WORKFLOW_SOURCE_UNAVAILABLE", [readinessStatus(), readinessStatus()], 2],
  ]) {
    const { operations, result } = checkReadiness({ pages, code, failAgain: true });
    await assert.rejects(result, { code });
    assert.equal(operations.length, count);
    assert.equal(pages.length, 0);
  }
});

test("preserves a structured same-receipt rejection without inferring it from prose", () => {
  const native = factory()({});
  const failure = (body) => ({ isError: true, content: [{ type: "text", text: body }] });
  assert.throws(
    () => native.unwrap(failure(JSON.stringify({ error: { code: "RECEIPT_ID_CONFLICT" } }))),
    { code: "RECEIPT_ID_CONFLICT" },
  );
  assert.throws(
    () => native.unwrap(failure("Timeout while checking for RECEIPT_ID_CONFLICT")),
    { code: "TOOL_REJECTED" },
  );
});

test("finished cleanup uses the original successful run and rejects unresolved later pages", async () => {
  const session = { workflowId: "flow", runId: "run", installationId: "mac" };
  const run = {
    id: "run", workflowId: "flow", installationId: "mac", status: "succeeded",
    finishedAt: "2026-11-14T01:05:00Z", summary: { unresolved: [] },
  };
  let lastState = "confirmed";
  const native = factory()({
    mcp__smedc__get_workflow_status: async ({ actionCursor }) => ({
      workflowId: "flow", workflowType: "meituan-daily-ingestion", runs: [run],
      runActionRefs: [actionCursor
        ? { actionId: "b", runId: "run", state: lastState }
        : { actionId: "a", runId: "run", state: "confirmed" }],
      nextRunActionCursor: actionCursor ? null : "a",
    }),
    mcp__smedc__record_workflow_action: async ({ operation }) => ({
      actions: operation.actionIds.map((actionId) => {
        const state = actionId === "a" ? "confirmed" : lastState;
        return { actionId, runId: "run", state, receipt: { state } };
      }),
    }),
  });
  assert.equal((await native.finishedCleanupProof(session)).runId, session.runId);
  lastState = "unknown";
  await assert.rejects(native.finishedCleanupProof(session), /Unresolved central action/);
  run.status = "partial";
  await assert.rejects(native.finishedCleanupProof(session), /successful central run/);
});

test("syncs successful and failed central jobs into an empty host's history", async () => {
  const saved = [];
  const native = factory()({
    mcp__smedc__query_jobs: async ({ query }) => {
      if (query.mode === "action")
        return { jobs: [{ actionId: "upload", result: "accepted", job: { id: "original-job", status: "failed" } }], nextCursor: null };
      assert.equal(query.enterpriseKey, "enterprise");
      if (query.kind !== "partition_import") return { jobs: [], nextCursor: null };
      const job = { status: query.cursor ? "failed" : "published", kind: query.kind, enterpriseKey: query.enterpriseKey };
      return { jobs: [job], nextCursor: query.cursor ? null : "page-2" };
    }
  });
  const counts = await native.syncJobHistory("enterprise", async (page) => saved.push(page));
  assert.equal(counts.partition_import, 2);
  assert.deepEqual(saved.flatMap((page) => Array.from(page.jobs, (job) => job.status)), ["published", "failed"]);
  const session = { workflowId: "flow", runId: "run", installationId: "new-mac", assignmentEpoch: 2, controlVersion: 3 };
  const original = await native.findUploadJob(session, "upload");
  assert.equal(original.job.id, "original-job");
  assert.equal(original.job.status, "failed");
  const args = native.linkedUploadArgs(session, { actionId: "upload", identity: { kind: "upload", dataset: "business" } }, { dataset: "business" });
  assert.equal(args.workflowAction.runId, "run");
  assert.equal(args.workflowAction.actionId, "upload");
});

test("queries typed upload receipts separately from job history", async () => {
  const native = factory()({
    mcp__smedc__query_jobs: async ({ query }) => {
      assert.equal(query.mode, "import_receipt");
      if (query.jobRef.kind === "row_import")
        return { jobRef: query.jobRef, importBatch: { status: "applied" } };
      if (query.jobRef.id === "mismatch")
        return { jobRef: { kind: "partition_import", id: "other" }, status: "published" };
      return { jobRef: query.jobRef, status: "published" };
    },
  });
  assert.equal((await native.queryImportReceipt({ kind: "row_import", id: "a" })).importBatch.status, "applied");
  assert.equal((await native.queryImportReceipt({ kind: "partition_import", id: "b" })).status, "published");
  await assert.rejects(native.queryImportReceipt({ kind: "partition_import", id: "mismatch" }), /did not match/);
  await assert.rejects(native.queryImportReceipt({ kind: "workflow_run", id: "b" }), /Typed import/);
});

function weeklyDeliveryFixture({ email = false } = {}) {
  const crypto = require("node:crypto");
  const html = "<html>Synthetic verified weekly report</html>";
  const artifactHash = crypto.createHash("sha256").update(html).digest("hex");
  const target = (chatId, chatType) => ({ chatId, chatType });
  const targets = [target("reachable-group", "group"), target("missing-group", "group"),
    target("reachable-person", "single")];
  const reachable = [targets[0], targets[2]];
  const session = {
    workflowId: "weekly", enterpriseKey: "demo", installationId: "device", runId: "run",
    assignmentEpoch: 1, controlVersion: 1,
    snapshot: {
      workflowPackageVersion: "1.1.0",
      workflowType: "weekly-business-report",
      configurationVersion: 4,
      window: { startDate: "2026-10-26", endDate: "2026-11-01" },
      configuration: {
        type: "weekly-business-report", storeNames: ["Demo"],
        delivery: { enabled: email, recipients: ["owner@example.test"], allowedSender: "sender@example.test" },
        wecomDelivery: { enabled: true, botId: "weekly-bot", targets },
      },
    },
  };
  const input = {
    workspaceRoot: "/demo",
    reportPath: "/demo/runs/period/report.html",
    verifiedArtifactHash: artifactHash,
    email: {
      payload: {
        mime_type: "multipart/mixed",
        parts: [{
          mime_type: "text/html", filename: "report.html",
          content_disposition: "attachment", body: { content: html },
        }],
      },
    },
  };
  const actions = new Map(), savedOutcomes = new Map(), provider = [], journal = [], summaries = [];
  const failure = new Map([
    ["reachable-group/attachment", "failed"],
    ["reachable-person/attachment", "unknown"],
  ]);
  let revoke, onJournal, discovery, loseHostResponse;
  let currentSummary = null, version = "0.29.0";
  const assertLocalBinding = (value) => {
    assert.equal(value.workflowId, "weekly");
    assert.equal(value.installationId, "device");
    assert.equal(value.workspaceRoot, "/demo");
  };
  const tools = {
    mcp__smedc__query_enterprise_workflows: async ({ query }) => {
      assert.equal(query.enterpriseKey, "demo");
      return {
        workflowId: "weekly", wecomDiscovery: discovery,
        capability: { id: "enterprise-workflows-v1", version: "1.2.0",
          configurationSchemaVersion: 1, minimumLauncherVersion: "0.29.0" },
      };
    },
    mcp__smedc__get_workflow_status: async ({ runId }) => ({
      workflowId: "weekly", enterpriseKey: "demo", workflowType: "weekly-business-report",
      assignedInstallationId: "device",
      installations: [{ installationId: "device", launcherVersion: version,
        readinessChecks: [], firstRunVerification: "not_run" }],
      runs: runId === "run" ? [{
        id: "run", workflowId: "weekly", installationId: "device",
        finishedAt: null, summary: currentSummary,
      }] : [],
    }),
    mcp__smedc__manage_workflow_installation: async ({ operation }) => {
      assert.equal(operation.kind, "record_checks");
      discovery = { ...operation.wecomDiscovery, installationId: "device", deviceAlias: "Demo" };
      return { installationId: "device", readinessChecks: operation.checks };
    },
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      if (operation.kind === "record_summary") {
        currentSummary = operation.summary;
        summaries.push(currentSummary);
      }
      if (operation.kind === "check_actions") {
        const code = revoke?.(operation.actions[0], actions);
        if (code)
          return { isError: true, structuredContent: { error: { code } } };
        return { allowed: true, intentRequired: true };
      }
      return {};
    },
    mcp__smedc__record_workflow_action: async ({ operation }) => {
      if (operation.kind === "get")
        return { actions: operation.actionIds.map((id) => actions.get(id)).filter(Boolean) };
      if (operation.kind === "intent") {
        const [intent] = operation.actions;
        assert.equal(intent.artifactHash, artifactHash);
        assert.equal(intent.identity.deliveryVersion, session.snapshot.configurationVersion);
        assert.equal(intent.identity.kind, "wecom");
        const prior = actions.get(intent.actionId);
        if (prior && prior.state !== "failed")
          return { actions: [{ ...prior, permitted: false, conflictActionIds: [prior.actionId] }] };
        const action = { ...intent, runId: session.runId, state: "intent",
          identityHash: "a".repeat(64), permitted: true };
        actions.set(intent.actionId, action);
        return { actions: [action] };
      }
      const [receipt] = operation.receipts;
      const action = actions.get(receipt.actionId);
      assert.ok(action);
      if (receipt.evidence === "wecom_send_ack") {
        assert.equal(receipt.wecomSendAck.artifactHash, artifactHash);
        assert.equal(receipt.wecomSendAck.correlationMarker, action.correlationMarker);
        assert.equal(receipt.wecomSendAck.identityHash, action.identityHash);
      }
      Object.assign(action, { state: receipt.state, receipt });
      return { recorded: 1 };
    },
    exec_command: async ({ cmd }) => {
      const match = cmd.match(/ wecom --json '([^']+)'$/);
      assert.ok(match, cmd);
      const value = JSON.parse(match[1]);
      assertLocalBinding(value);
      const result = (data) => ({ exit_code: 0, output: JSON.stringify(data) });
      switch (value.operation) {
        case "freeze":
          assert.equal(value.verifiedArtifactHash, artifactHash);
          return result({ artifactHash });
        case "probe":
          return result({
            checks: [{ capability: "wecom_targets", status: "unavailable" }],
            discovery: { discoveredAt: "2026-11-02T03:01:00.000Z",
              bots: [{ botId: "weekly-bot", displayName: "Synthetic",
                targets: reachable.map((item) => ({ ...item, displayName: "Same Name" })) }] },
          });
        case "outcome":
          return result({ outcome: savedOutcomes.get(value.actionId) ?? null });
        case "target":
          if (reachable.includes(targets.find((target) => target.chatId === value.target.chatId)))
            return result({ target: { ...value.target, liveChatId: "opaque-" + value.target.chatId } });
          return result({ target: null });
        case "upload":
          assert.equal(value.reportPath, input.reportPath);
          assert.equal(value.artifactHash, artifactHash);
          return result({ mediaId: "upload-ref" });
        case "send": {
          assert.equal(actions.get(value.actionId).state, "intent");
          assert.equal(value.liveChatId, "opaque-" + value.target.chatId);
          if (value.part === "attachment") assert.equal(value.mediaId, "upload-ref");
          const key = value.target.chatId + "/" + value.part;
          provider.push(key);
          const outcome = { state: failure.get(key) ?? "confirmed", verifiedAt: "2026-11-02T03:02:00.000Z" };
          savedOutcomes.set(value.actionId, outcome);
          if (loseHostResponse === key) throw new Error("host tool interrupted after saving CLI response");
          return result(outcome);
        }
        default:
          assert.fail("Unexpected local command");
      }
    },
  };
  const native = factory()(tools, {
    localScript: "/demo/workflow.py",
    saveOutcome: async (entry) => {
      journal.push(entry);
      await onJournal?.(entry);
    },
  });
  return { native, session, input, actions, provider, failure, journal, summaries,
    revokeWhen: (predicate) => { revoke = predicate; },
    duringJournal: (callback) => { onJournal = callback; },
    loseHostResponseFor: (key) => { loseHostResponse = key; },
    setVersion: (oldVersion) => { version = oldVersion; },
    setSummary: (summary) => { currentSummary = summary; },
  };
}

test("weekly WeCom works without Gmail and safely resumes individual failed or unknown parts", async () => {
  const f = weeklyDeliveryFixture();
  const first = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(first.email.state, "not_applicable");
  assert.deepEqual(f.provider, [
    "reachable-group/message", "reachable-group/attachment",
    "reachable-person/message", "reachable-person/attachment",
  ]);
  assert.equal(first.wecom[0].message.state, "confirmed");
  assert.equal(first.wecom[0].attachment.state, "failed");
  assert.equal(first.wecom[1].message.state, "failed");
  assert.equal(first.wecom[1].attachment.state, "failed");
  assert.equal(first.wecom[2].attachment.state, "unknown");
  assert.equal(f.actions.size, 4);
  assert.equal(f.summaries[0].status, "partial");
  assert.equal(f.summaries[0].unresolved.length, 4);
  assert.match(f.summaries[0].unresolved.find((item) => /第 2 个/.test(item.nextStep)).nextStep, /已选群聊/);
  assert.ok(f.journal.some((entry) => entry.meta.stage === "weekly_delivery"));

  f.failure.delete("reachable-group/attachment");
  const resumed = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(resumed.wecom[0].message.alreadyDelivered, true);
  assert.equal(resumed.wecom[0].attachment.state, "confirmed");
  assert.equal(resumed.wecom[2].attachment.state, "unknown");
  assert.deepEqual(f.provider.slice(4), ["reachable-group/attachment"]);

  const unknown = f.actions.get(resumed.wecom[2].attachment.actionId);
  Object.assign(unknown, { state: "failed", receipt: { state: "failed", evidence: "manual_resolution" } });
  f.failure.delete("reachable-person/attachment");
  const resolved = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(resolved.wecom[2].attachment.state, "confirmed");
  assert.deepEqual(f.provider.slice(5), ["reachable-person/attachment"]);
});

test("legacy enabled mail never affects WeCom outcome or replays a recovered WeCom message", async () => {
  const f = weeklyDeliveryFixture({ email: true });
  f.loseHostResponseFor("reachable-group/message");
  const first = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(first.email.reason, "WORKFLOW_EMAIL_DISABLED");
  assert.equal(first.wecom[0].message.state, "confirmed");
  await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(f.provider.filter((value) => value === "gmail").length, 0);
  assert.equal(f.provider.filter((value) => value === "reachable-group/message").length, 1);
});

test("weekly report remains local with WeCom disabled for all legacy mailbox states", async () => {
  for (const state of ["enabled", "disabled", "absent"]) {
    const f = weeklyDeliveryFixture({ email: state === "enabled" });
    const config = f.session.snapshot.configuration;
    config.wecomDelivery.enabled = false;
    if (state === "absent") delete config.delivery;
    const before = structuredClone(config);
    const result = await f.native.deliverWeeklyReport(f.session, f.input);
    assert.equal(result.artifactHash, f.input.verifiedArtifactHash);
    assert.equal(result.email.state, "not_applicable");
    assert.equal(result.email.reason, "WORKFLOW_EMAIL_DISABLED");
    assert.equal(result.wecom.length, 0);
    assert.equal(result.unresolved.length, 0);
    assert.equal(f.actions.size, 0);
    assert.deepEqual(f.provider, []);
    assert.deepEqual(config, before);
  }
});

test("revoked WeCom control between intent and dispatch blocks the exact send", async () => {
  const f = weeklyDeliveryFixture();
  const changed = new Set();
  f.duringJournal(async ({ meta, state }) => {
    if (meta.stage === "wecom_send" && state === "started" &&
        f.actions.get(meta.actionId).identity.target.chatId === "reachable-group") {
      changed.add(meta.actionId);
    }
  });
  f.revokeWhen((intent) => changed.has(intent.actionId) && "WORKFLOW_CONTROL_REVOKED");
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(result.wecom[0].message.state, "failed");
  assert.equal(result.wecom[0].attachment.state, "failed");
  assert.equal(f.summaries[0].unresolved[0].code, "WORKFLOW_CONTROL_REVOKED");
  assert.deepEqual(f.provider, ["reachable-person/message", "reachable-person/attachment"]);
});

test("old launcher blocks WeCom checks and dispatch while local verified HTML remains available", async () => {
  const f = weeklyDeliveryFixture();
  f.setVersion("0.28.0");
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(result.wecom[0].message.state, "failed");
  assert.match(result.wecom[0].message.reason, /WORKFLOW_VERSION_INCOMPATIBLE/);
  assert.equal(f.provider.length, 0);
  assert.equal(f.actions.size, 0);
});


test("weekly delivery preserves current non-delivery summary entries and reports overflow locally", async () => {
  const prior = {
    phase: "delivering", status: "needs_attention", cleanup: "retained",
    observations: [{ dataset: "business", storeName: "Demo" }],
    unresolved: [{ code: "WORKFLOW_SOURCE_UNAVAILABLE", actionId: "download-original", nextStep: "Check original" }],
  };
  const f = weeklyDeliveryFixture();
  f.setSummary(prior);
  await f.native.deliverWeeklyReport(f.session, f.input);
  assert.deepEqual(f.summaries[0].observations, prior.observations);
  assert.deepEqual(f.summaries[0].unresolved[0], prior.unresolved[0]);
  assert.equal(f.summaries[0].status, "needs_attention");

  const full = weeklyDeliveryFixture();
  full.setSummary({ ...prior, observations: Array(99).fill(prior.observations[0]) });
  const result = await full.native.deliverWeeklyReport(full.session, full.input);
  assert.equal(full.summaries.length, 0);
  assert.equal(result.summaryRecorded, false);
  assert.match(result.summaryError, /Prior summary retained/);
  assert.ok(full.journal.some((entry) => entry.meta.stage === "weekly_delivery_summary"
    && entry.result.reason === result.summaryError));
});

test("menu uploads bind exact actions, recover receipts and never replay a pending import", async () => {
  const session = { workflowId: "w", runId: "r", installationId: "mac", assignmentEpoch: 1, controlVersion: 2 };
  const identity = { accountRef: "erp", dataset: "item_sales", kind: "upload", storeNames: ["合成一店"] };
  const intent = { actionId: "a", identity };
  const prepared = { intent, args: { dataset: "item_sales" } };
  let prior, job, receipt, uploads = 0, checks = 0;
  const native = factory()({
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      if (operation.kind === "check_actions") checks++;
      return {};
    },
    mcp__smedc__record_workflow_action: async ({ operation }) => {
      if (operation.kind === "intent" && !prior) {
        prior = { ...intent, runId: "r", state: "intent",
          identityHash: require("node:crypto").createHash("sha256").update(JSON.stringify(identity)).digest("hex") };
        return { actions: [{ ...prior, permitted: true }] };
      }
      if (operation.kind === "resolve_unknown") {
        receipt = operation.receipt;
        prior = { ...prior, receipt, state: receipt.state };
      }
      return { actions: [{ ...prior, permitted: false }] };
    },
    mcp__smedc__upload_structured_dataset: async (input) => {
      assert.equal(input.workflowAction.actionId, "a");
      assert.equal(input.workflowAction.assignmentEpoch, 1);
      assert.equal(checks, 2);
      uploads++;
      throw new Error("lost response");
    },
    mcp__smedc__query_jobs: async ({ query }) => query.mode === "action"
      ? { jobs: job ? [{ result: "accepted", actionId: "a", job }] : [], nextCursor: null }
      : { jobRef: job, status: "published" },
  }, { saveOutcome: async () => {} });
  await assert.rejects(native.submitMenu(session, "合成餐饮", prepared), /lost response/);
  prior.state = "unknown";
  assert.equal((await native.reconcileMenu(session, intent)).state, "unknown");
  assert.equal((await native.submitMenu(session, "合成餐饮", prepared)).state, "unknown");
  job = { kind: "partition_import", id: "original" };
  assert.equal((await native.reconcileMenu(session, intent)).state, "confirmed");
  assert.equal(receipt.jobId, "original");
  assert.equal((await native.submitMenu(session, "合成餐饮", prepared)).state, "confirmed");
  assert.equal(uploads, 1);
});

test("reconcile a retained menu publication without downloading expired job details", async () => {
  const session = { workflowId:"w",runId:"r",installationId:"mac",assignmentEpoch:1,controlVersion:2 };
  const intent = {actionId:"old",identity:{kind:"upload",dataset:"item_sales"}};
  let receipt;
  const native = factory()({
    mcp__smedc__record_workflow_action: async ({operation})=>{
      if(operation.kind==="resolve_unknown") receipt=operation.receipt;
      return {actions:[{...intent,state:"unknown",runId:"r"}]};
    },
    mcp__smedc__query_jobs:async ({query})=>{
      assert.equal(query.mode,"action");
      return {jobs:[{actionId:"old",result:"accepted",job:{kind:"partition_import",id:"saved",status:"published"}}],nextCursor:null};
    }
  });
  assert.equal((await native.reconcileMenu(session,intent)).state,"confirmed");
  assert.equal(receipt.jobId,"saved");
});

test("only an identical unresolved catalog can resume batches under a live lease", async () => {
  const session = { workflowId: "w", runId: "r", installationId: "mac", assignmentEpoch: 1, controlVersion: 2 };
  const intent = { actionId: "catalog", identity: { kind: "upload", dataset: "dish_catalog", sourceHash: "c" } };
  const prepared = { intent, args: { workbookPath: "/synthetic.xlsx" } };
  const action = { ...intent, state: "intent", runId: "r" };
  let batches = 0;
  const native = factory()({
    mcp__smedc__manage_workflow_run: async () => ({}),
    mcp__smedc__record_workflow_action: async () => ({ actions: [action] }),
    mcp__smedc__upsert_dish_catalog: async (input) => {
      batches++;
      assert.equal(input.workflowAction.actionId, "catalog");
      assert.equal(input.dataset, undefined);
      action.state = "confirmed";
      return { completedBatches: 2 };
    },
  }, { saveOutcome: async () => {} });
  await assert.rejects(native.resumeCatalog({ ...session, leaseLost: true }, "合成餐饮", prepared), /lease/);
  await native.resumeCatalog(session, "合成餐饮", prepared);
  assert.equal((await native.resumeCatalog(session, "合成餐饮", prepared)).state, "confirmed");
  assert.equal(batches, 1);
});


function serverWeeklyDeliveryFixture({ email = false } = {}) {
  const crypto = require("node:crypto");
  const html = "<html>Synthetic verified weekly report</html>";
  const artifactHash = crypto.createHash("sha256").update(html).digest("hex");
  const targets = [
    { chatId: "binding-group", chatType: "group" },
    { chatId: "binding-single", chatType: "single" },
  ];
  const session = {
    workflowId: "weekly", enterpriseKey: "demo", installationId: "device", runId: "run",
    assignmentEpoch: 1, controlVersion: 1,
    snapshot: {
      workflowPackageVersion: "1.2.0",
      workflowType: "weekly-business-report",
      configurationVersion: 4,
      window: { startDate: "2026-10-26", endDate: "2026-11-01" },
      configuration: {
        type: "weekly-business-report", storeNames: ["Demo"],
        delivery: { enabled: email, recipients: ["owner@example.test"], allowedSender: "sender@example.test" },
        wecomDelivery: {
          enabled: true, mode: "server", botId: "robot-1", targets,
          effectiveFrom: "2026-10-26",
        },
      },
    },
  };
  const input = {
    workspaceRoot: "/demo",
    reportPath: "/demo/runs/period/report.html",
    verifiedArtifactHash: artifactHash,
  };
  if (email) input.email = {
    payload: {
      mime_type: "multipart/mixed",
      parts: [{
        mime_type: "text/html", filename: "report.html",
        content_disposition: "attachment", body: { content: html },
      }],
    },
  };
  const localOperations = [], summaries = [], provider = [], actions = new Map();
  let handoffCalls = 0, handoffRequest, handoff = null, handoffBehavior = "ok";
  let handoffOverride = null;
  let launcherVersion = "0.34.0", packageVersion = "1.2.0", serverWecom = true;
  let summary = null, actionCalls = 0;
  const accepted = () => ({
    state: "accepted", artifactHash,
    parts: targets.flatMap((target) => ["message", "attachment"].map((part) => ({
      chatId: target.chatId, chatType: target.chatType, part,
      state: "pending", actionId: "server-" + target.chatId + "-" + part,
    }))),
  });
  const tools = {
    mcp__smedc__query_enterprise_workflows: async ({ query }) => {
      assert.equal(query.mode, "detail");
      return {
        workflowId: "weekly", workflowType: "weekly-business-report",
        configuration: session.snapshot.configuration,
        capability: {
          id: "enterprise-workflows-v1", version: "1.2.0",
          configurationSchemaVersion: 1, minimumLauncherVersion: "0.29.0",
          ...(serverWecom ? { serverWecom: true } : {}),
        },
      };
    },
    mcp__smedc__get_workflow_status: async () => ({
      workflowId: "weekly", enterpriseKey: "demo", workflowType: "weekly-business-report",
      assignedInstallationId: "device", controlState: "active",
      installations: [{
        installationId: "device", state: "enabled", launcherVersion, workflowPackageVersion: packageVersion,
        readinessChecks: [], firstRunVerification: "not_run",
      }],
      runs: [{
        id: "run", workflowId: "weekly", installationId: "device",
        finishedAt: null, summary,
        wecomHandoff: handoff ?? { state: "pending", parts: [] },
      }],
    }),
    mcp__smedc__manage_workflow_run: async ({ workflowId, operation }) => {
      assert.equal(workflowId, "weekly");
      if (operation.kind === "handoff_weekly") {
        handoffCalls++;
        handoffRequest = { workflowId, operation };
        if (handoffOverride) return handoffOverride(operation);
        if (handoffBehavior === "throw-before-commit")
          throw new Error("lost response before commit");
        handoff = accepted();
        if (handoffBehavior === "throw-after-commit")
          throw new Error("lost response after commit");
        return { runId: "run", wecomHandoff: handoff };
      }
      if (operation.kind === "finish") {
        assert.equal(operation.summary.status, "succeeded");
        return { status: "partial", finishedAt: "2026-11-02T03:00:00Z" };
      }
      if (operation.kind === "record_summary") {
        summary = operation.summary;
        summaries.push(summary);
        return {};
      }
      if (operation.kind === "renew") return {};
      if (operation.kind === "check_actions") return { allowed: true, intentRequired: true };
      throw new Error("unexpected manage_workflow_run " + operation.kind);
    },
    mcp__smedc__record_workflow_action: async ({ operation }) => {
      actionCalls++;
      throw new Error("server mode must not write local delivery actions");
    },
    exec_command: async ({ cmd }) => {
      const match = cmd.match(/ wecom --json '([^']+)'$/);
      assert.ok(match, cmd);
      const value = JSON.parse(match[1]);
      localOperations.push(value.operation);
      assert.equal(value.operation, "freeze");
      assert.equal(value.verifiedArtifactHash, artifactHash);
      return { exit_code: 0, output: JSON.stringify({ artifactHash }) };
    },
  };
  const native = factory()(tools, {
    localScript: "/demo/workflow.py",
    saveOutcome: async () => {},
  });
  return {
    native, session, input, artifactHash, targets, actions, summaries, provider,
    localOperations,
    get handoffCalls() { return handoffCalls; },
    get handoffRequest() { return handoffRequest; },
    get actionCalls() { return actionCalls; },
    acceptedHandoff: accepted,
    setHandoff: (value) => { handoff = value; },
    setHandoffBehavior: (value) => { handoffBehavior = value; },
    setHandoffOverride: (value) => { handoffOverride = value; },
    setLauncherVersion: (value) => { launcherVersion = value; },
    setPackageVersion: (value) => { packageVersion = value; },
    setServerWecom: (value) => { serverWecom = value; },
  };
}

test("server WeCom hands off the verified HTML without local CLI or WeCom actions", async () => {
  const f = serverWeeklyDeliveryFixture();
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(result.artifactHash, f.artifactHash);
  assert.equal(result.wecomHandoff.state, "accepted");
  assert.equal(result.wecomHandoff.artifactHash, f.artifactHash);
  assert.equal(result.unresolved.length, 0);
  assert.equal(f.handoffCalls, 1);
  assert.equal(f.handoffRequest.workflowId, "weekly");
  const operation = f.handoffRequest.operation;
  assert.equal(operation.kind, "handoff_weekly");
  assert.equal(operation.installationId, "device");
  assert.equal(operation.runId, "run");
  assert.equal(operation.assignmentEpoch, 1);
  assert.equal(operation.controlVersion, 1);
  assert.equal(operation.artifactHash, f.artifactHash);
  assert.equal(operation.filePath, f.input.reportPath);
  assert.deepEqual(Array.from(f.localOperations), ["freeze"]);
  assert.equal(f.actionCalls, 0);
  assert.equal(result.wecom.length, 2);
  assert.equal(result.wecom[0].message.state, "pending");
  assert.equal(result.wecom[1].attachment.actionId, "server-binding-single-attachment");
});

test("server handoff response loss reads the original run back without another upload", async () => {
  const f = serverWeeklyDeliveryFixture();
  f.setHandoffBehavior("throw-after-commit");
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(f.handoffCalls, 1);
  assert.equal(result.wecomHandoff.state, "accepted");
  assert.equal(result.wecomHandoff.artifactHash, f.artifactHash);
  assert.equal(result.unresolved.length, 0);
});

test("server handoff response loss before commit blocks and retries only after a fresh status read", async () => {
  const f = serverWeeklyDeliveryFixture();
  f.setHandoffBehavior("throw-before-commit");
  const first = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(f.handoffCalls, 1);
  assert.equal(first.unresolved.length, 1);
  assert.equal(first.unresolved[0].code, "WORKFLOW_ACTION_UNKNOWN");
  assert.equal(first.wecomHandoff, undefined);
  assert.equal(f.summaries.length, 1);
  assert.equal(f.summaries[0].unresolved.length, 1);
  f.setHandoffBehavior("ok");
  const second = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(f.handoffCalls, 2);
  assert.equal(second.unresolved.length, 0);
  assert.equal(second.wecomHandoff.state, "accepted");
  assert.equal(f.summaries.length, 2);
  assert.equal(f.summaries[1].unresolved.length, 0);
  assert.equal(f.summaries[1].status, "running");
});

test("the official launcher status fallback after response loss is read as the same handoff", async () => {
  const f = serverWeeklyDeliveryFixture();
  const accepted = f.acceptedHandoff();
  f.setHandoffOverride(() => ({ workflowId: "weekly",
    runs: [{ runId: "run", wecomHandoff: accepted }] }));
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(f.handoffCalls, 1);
  assert.equal(result.wecomHandoff.state, "accepted");
  assert.equal(result.unresolved.length, 0);

  const absent = serverWeeklyDeliveryFixture();
  absent.setHandoffOverride(() => ({ workflowId: "weekly", runs: [{ runId: "run" }] }));
  const blocked = await absent.native.deliverWeeklyReport(absent.session, absent.input);
  assert.equal(blocked.unresolved.length, 1);
  assert.equal(blocked.unresolved[0].code, "WORKFLOW_ACTION_UNKNOWN");
  assert.equal(blocked.wecomHandoff, undefined);
});


test("a resumed server weekly run reuses the accepted handoff without a second upload", async () => {
  const f = serverWeeklyDeliveryFixture();
  f.setHandoff(f.acceptedHandoff());
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(f.handoffCalls, 0);
  assert.equal(result.wecomHandoff.state, "accepted");
  assert.equal(result.wecomHandoff.artifactHash, f.artifactHash);
  assert.equal(result.unresolved.length, 0);

  const conflict = serverWeeklyDeliveryFixture();
  conflict.setHandoff({ ...conflict.acceptedHandoff(), artifactHash: "b".repeat(64) });
  const blocked = await conflict.native.deliverWeeklyReport(conflict.session, conflict.input);
  assert.equal(conflict.handoffCalls, 0);
  assert.equal(blocked.unresolved[0].code, "WORKFLOW_VERSION_CONFLICT");
});

test("server WeCom blocks on incompatible package, launcher, capability or effective week without local fallback", async () => {
  const mutations = [
    ["package", (f) => { f.session.snapshot.workflowPackageVersion = "1.1.0"; }, "WORKFLOW_VERSION_INCOMPATIBLE"],
    ["launcher", (f) => f.setLauncherVersion("0.33.0"), "WORKFLOW_VERSION_INCOMPATIBLE"],
    ["installation", (f) => f.setPackageVersion("1.1.0"), "WORKFLOW_VERSION_INCOMPATIBLE"],
    ["expired lease", (f) => { f.session.leaseLost = true; }, "WORKFLOW_CONTROL_REVOKED"],
    ["short week", (f) => { f.session.snapshot.window.endDate = "2026-10-31"; }, "WORKFLOW_VERSION_CONFLICT"],
    ["non-Monday activation", (f) => { f.session.snapshot.configuration.wecomDelivery.effectiveFrom = "2026-10-20"; }, "WORKFLOW_VERSION_CONFLICT"],
    ["capability", (f) => f.setServerWecom(false), "WORKFLOW_VERSION_INCOMPATIBLE"],
    ["effective week", (f) => {
      f.session.snapshot.configuration.wecomDelivery.effectiveFrom = "2026-11-02";
    }, "WORKFLOW_VERSION_CONFLICT"],
    ["missing effective week", (f) => {
      delete f.session.snapshot.configuration.wecomDelivery.effectiveFrom;
    }, "WORKFLOW_VERSION_CONFLICT"],
    ["non-Monday window", (f) => {
      f.session.snapshot.window = { startDate: "2026-10-27", endDate: "2026-11-02" };
    }, "WORKFLOW_VERSION_CONFLICT"],
  ];
  for (const [name, mutate, code] of mutations) {
    await (async () => {
      const f = serverWeeklyDeliveryFixture();
      mutate(f);
      const result = await f.native.deliverWeeklyReport(f.session, f.input);
      assert.equal(f.handoffCalls, 0, name);
      assert.equal(f.actionCalls, 0, name);
      assert.equal(result.unresolved.length, 1, name);
      assert.equal(result.unresolved[0].code, code, name);
      assert.deepEqual(Array.from(f.localOperations), ["freeze"], name);
    })();
  }
});

test("server WeCom receives only the verified HTML even on old mail-enabled snapshots", async () => {
  const f = serverWeeklyDeliveryFixture({ email: true });
  const result = await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal(result.email.state, "not_applicable");
  assert.equal(f.handoffCalls, 1);
  assert.equal(result.wecomHandoff.state, "accepted");
  assert.deepEqual(f.provider, []);
  assert.equal(f.handoffRequest.operation.artifactHash, f.artifactHash);
  assert.equal(f.actionCalls, 0);
});


test("package 1.2.0 resumes a frozen 1.1.0 weekly run but an old package cannot resume 1.2.0", async () => {
  const operations = [];
  let pinned = "1.1.0";
  const snapshot = {
    workflowType: "weekly-business-report",
    window: { startDate: "2026-10-26", endDate: "2026-11-01" },
  };
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => ({
      capability: {
        id: "enterprise-workflows-v1", version: "1.2.0",
        configurationSchemaVersion: 1, minimumLauncherVersion: "0.29.0",
      },
      workflowId: "flow", controlState: "active", assignedInstallationId: "mac",
      assignmentEpoch: 1, controlVersion: 3, version: 3, integration: { version: 2 },
    }),
    mcp__smedc__get_workflow_status: async () => ({
      workflowId: "flow", workflowType: "weekly-business-report",
      assignedInstallationId: "mac", controlState: "active",
      observedAt: new Date().toISOString(),
      installations: [readyInstallation()], nextCursor: null,
      runs: [{
        id: "old-run", finishedAt: null, workflowPackageVersion: pinned,
        snapshot: { ...snapshot, workflowPackageVersion: pinned, configurationVersion: 3, integrationVersion: 2 },
      }],
    }),
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      operations.push(operation);
      return { runId: "old-run", snapshot: { ...snapshot, workflowPackageVersion: pinned } };
    },
  });
  const input = {
    workflowId: "flow", enterpriseKey: "demo", workflowType: "weekly-business-report",
    installationId: "mac", packageVersion: "1.2.0",
  };
  const resumed = await native.recoverRun(input);
  assert.equal(resumed.runId, "old-run");
  assert.equal(operations[0].kind, "resume");
  assert.equal(operations[0].workflowPackageVersion, undefined);
  pinned = "1.2.0";
  await assert.rejects(native.recoverRun({ ...input, packageVersion: "1.1.0" }), /original package version/);
  assert.equal(operations.length, 1);
});

test("a finished server weekly run awaiting delivery does not start the same window twice", async () => {
  const window = { startDate: "2026-10-26", endDate: "2026-11-01" };
  let starts = 0, finishedAt = "2026-11-02T01:00:00Z";
  const snapshot = {
    workflowType: "weekly-business-report", workflowPackageVersion: "1.2.0",
    configurationVersion: 1, integrationVersion: 1, window,
    configuration: { type: "weekly-business-report", storeNames: ["Demo"] },
  };
  const wecomHandoff = {
    state: "accepted", artifactHash: "a".repeat(64),
    parts: [{ chatId: "binding-group", chatType: "group", part: "message", state: "pending" }],
  };
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => ({
      capability: {
        id: "enterprise-workflows-v1", version: "1.2.0",
        configurationSchemaVersion: 1, minimumLauncherVersion: "0.29.0",
      },
      workflowId: "flow", controlState: "active", assignedInstallationId: "mac",
      assignmentEpoch: 1, controlVersion: 3, version: 3, integration: { version: 2 },
    }),
    mcp__smedc__get_workflow_status: async () => ({
      workflowId: "flow", workflowType: "weekly-business-report",
      assignedInstallationId: "mac", controlState: "active",
      observedAt: new Date().toISOString(),
      installations: [readyInstallation()], nextCursor: null,
      runs: [{
        id: "handed-off", status: "partial", finishedAt,
        snapshot, summary: { status: "partial", unresolved: [] }, wecomHandoff,
      }],
    }),
    mcp__smedc__manage_workflow_run: async ({ operation }) => {
      if (operation.kind === "resume") return { runId: "handed-off", snapshot };
      starts++;
      throw new Error("must not start");
    },
  });
  const recover = () => native.recoverRun({
    workflowId: "flow", enterpriseKey: "demo", workflowType: "weekly-business-report",
    installationId: "mac", packageVersion: "1.2.0", window,
  });
  const result = await recover();
  assert.equal(starts, 0);
  assert.equal(result.alreadyCompleted, true);
  assert.equal(result.serverDeliveryPending, true);
  assert.equal(result.runId, "handed-off");
  assert.equal(result.wecomHandoff.state, "accepted");
  finishedAt = null;
  const resumed = await recover();
  assert.equal(resumed.runId, "handed-off");
  assert.equal(resumed.weeklyArtifactHash, wecomHandoff.artifactHash);
  assert.equal(resumed.serverDeliveryPending, true);
  assert.equal(starts, 0);
});

test("server handoff requires the same run, a committed state and the verified digest", async () => {
  for (const mutate of [
    (f) => ({ runId: "run", wecomHandoff: { ...f.acceptedHandoff(), artifactHash: undefined } }),
    (f) => ({ runId: "run", wecomHandoff: { ...f.acceptedHandoff(), state: "pending" } }),
    (f) => ({ workflowId: "other", runs: [{ runId: "run", wecomHandoff: f.acceptedHandoff() }] }),
  ]) {
    const f = serverWeeklyDeliveryFixture();
    f.setHandoffOverride(() => mutate(f));
    const result = await f.native.deliverWeeklyReport(f.session, f.input);
    assert.equal(result.unresolved[0].code, "WORKFLOW_ACTION_UNKNOWN");
    assert.equal(result.wecomHandoff, undefined);
    assert.equal(f.handoffCalls, 1);
    assert.equal(f.actionCalls, 0);
  }
});

test("a server weekly host only finishes after acceptance and retains the server's partial state", async () => {
  const f = serverWeeklyDeliveryFixture();
  const finish = () => f.native.closeRun(f.session, { phase: "finished", status: "succeeded" });
  await assert.rejects(finish, /WORKFLOW_ACTION_UNKNOWN/);
  await f.native.deliverWeeklyReport(f.session, f.input);
  assert.equal((await finish()).status, "partial");
  f.setHandoff({ ...f.acceptedHandoff(), artifactHash: "b".repeat(64) });
  await assert.rejects(finish, /WORKFLOW_VERSION_CONFLICT/);
  assert.equal(f.handoffCalls, 1);
  assert.equal(f.actionCalls, 0);
});

test("a recovered server handoff never re-freezes changed bytes or falls back to the local CLI", async () => {
  const f = serverWeeklyDeliveryFixture();
  f.session.wecomHandoff = f.acceptedHandoff();
  f.session.weeklyArtifactHash = f.artifactHash;
  await assert.rejects(f.native.deliverWeeklyReport(f.session, {
    ...f.input, verifiedArtifactHash: "f".repeat(64),
  }), /WORKFLOW_VERSION_CONFLICT/);
  delete f.session.snapshot.configuration.wecomDelivery.mode;
  await assert.rejects(f.native.deliverWeeklyReport(f.session, f.input), /WORKFLOW_VERSION_CONFLICT/);
  assert.deepEqual(f.localOperations, []);
  assert.equal(f.handoffCalls, 0);
  assert.equal(f.actionCalls, 0);
});

test("review handoff binds the frozen record, has no Gmail dependency and cannot override recipients", async () => {
  const calls = [];
  const native = factory()({
    mcp__smedc__manage_workflow_run: async (input) => {
      calls.push(input);
      return { structuredContent: { runId: "run", workflowId: "workflow" } };
    },
  });
  const session = {
    workflowId: "workflow", runId: "run", installationId: "mac", assignmentEpoch: 1, controlVersion: 1,
    snapshot: { configuration: {
      type: "meituan-review-operations",
      publication: { enabled: true, storeNames: ["A", "B"] },
      draftNotification: { enabled: false },
      wecomNotification: { enabled: true, rules: [{ storeNames: ["A"] }] },
    } },
  };
  const draft = { recordId: "row", syncActionId: "sync", feedbackId: "feedback", draft: "reply" };
  await assert.rejects(native.handoffReview(session, { ...draft, storeName: "B" }), /PERMISSION/);
  assert.equal(calls.length, 0);
  const outcome = await native.handoffReview(session, { ...draft, storeName: "A", botId: "wrong" });
  assert.equal(outcome.accepted, true);
  assert.equal(calls.length, 2);
  assert.equal(calls[0].operation.kind, "renew");
  assert.deepEqual(JSON.parse(JSON.stringify(calls[1].operation)), {
    kind: "handoff_review", runId: "run", installationId: "mac", assignmentEpoch: 1,
    controlVersion: 1, ...draft,
  });
});

test("review handoff obeys the independent switch and never retries by email", async () => {
  for (const result of ["disabled", "failed", "unknown", "accepted"]) {
    const session = {
      workflowId: "flow", installationId: "host", runId: "run", controlVersion: 1, assignmentEpoch: 1,
      snapshot: { configuration: {
        type: "meituan-review-operations",
        publication: { enabled: true, storeNames: ["A"] },
        draftNotification: { enabled: true, recipients: ["old@example.test"] },
        wecomNotification: { enabled: result !== "disabled", rules: [{ storeNames: ["A"] }] },
      } },
    };
    const calls = [];
    const native = factory()({
      mcp__smedc__manage_workflow_run: async ({ operation }) => {
        calls.push(operation.kind);
        if (operation.kind === "renew") return {};
        if (result === "failed") throw new Error("failed");
        if (result === "unknown") return { runId: "other" };
        return { runId: "run", workflowId: "flow" };
      },
    });
    const attempt = native.handoffReview(session, {
      recordId: "row", syncActionId: "sync", storeName: "A", feedbackId: "id", draft: "answer",
    });
    if (result === "accepted") assert.equal((await attempt).accepted, true);
    else await assert.rejects(attempt, { disabled: /PERMISSION/, failed: /failed/, unknown: /UNKNOWN/ }[result]);
    assert.deepEqual(calls, result === "disabled" ? [] : ["renew", "handoff_review"]);
    assert.equal(session.snapshot.configuration.publication.enabled, true);
  }
});

test("group review handoff preserves order, validates every row and bounds complete requests", async () => {
  const calls = [];
  const native = factory()({
    mcp__smedc__manage_workflow_run: async (input) => {
      calls.push(input);
      return { structuredContent: { runId: "run", workflowId: "wf" } };
    },
  });
  const session = {
    workflowId: "wf", runId: "run", installationId: "mac", assignmentEpoch: 1, controlVersion: 1,
    snapshot: { configuration: {
      type: "meituan-review-operations",
      publication: { enabled: true, storeNames: ["A", "B"] },
      wecomNotification: { enabled: true, rules: [{ storeNames: ["A", "B"] }] },
    } },
  };
  const items = Array.from({length: 20}, (_, i) => ({
    storeName: i % 2 ? "B" : "A", targets: ["ignored"], botId: "ignored",
    recordId: "record-" + i, syncActionId: "sync-" + i,
    feedbackId: "feedback-" + i, draft: "draft-" + i,
  }));
  for (const invalid of [
    [], [...items, items[0]], [items[0], items[0]],
    [items[0], { ...items[1], storeName: "C" }],
    [items[0], { ...items[1], syncActionId: "" }],
    [items[0], { ...items[1], draft: "x".repeat(4001) }],
    items.map((item) => ({ ...item, draft: "\u0001".repeat(4000) })),
  ]) {
    await assert.rejects(native.handoffReview(session, invalid), /PERMISSION|Split/);
  }
  assert.equal(calls.length, 0);
  const receipt = await native.handoffReview(session, items);
  assert.equal(calls.length, 2);
  assert.deepEqual([...receipt.recordIds], items.map((item) => item.recordId));
  assert.equal(receipt.recordId, items[0].recordId);
  const { additionalDrafts, ...first } = JSON.parse(JSON.stringify(calls[1].operation));
  assert.equal(first.recordId, "record-0");
  assert.equal(first.storeName, undefined);
  assert.deepEqual(additionalDrafts, items.slice(1).map(({ recordId, syncActionId, feedbackId, draft }) =>
    ({ recordId, syncActionId, feedbackId, draft })));
});

const dailySession = {
  workflowId: "daily", runId: "day", installationId: "mac",
  controlVersion: 1, assignmentEpoch: 2,
  snapshot: { workflowType: "meituan-daily-ingestion" },
};
function dailySummary(count) {
  return {
    phase: "finished", status: "succeeded", cleanup: "retained", unresolved: [],
    observations: Array.from({ length: count }, (_, i) => ({
      dataset: "business", date: "2026-12-22", status: "confirmed", storeName: "门店" + i,
    })),
  };
}
function summaryDigest(summary) {
  const sorted = JSON.stringify(summary, (_, value) =>
    value && typeof value === "object" && !Array.isArray(value)
      ? Object.fromEntries(Object.keys(value).sort().map((key) => [key, value[key]]))
      : value);
  return require("node:crypto").createHash("sha256").update(sorted).digest("hex");
}
function summaryFixture(summary, { intercept, changeRead, pageSize = 71 } = {}) {
  const writes = [], reads = [];
  const summaryHash = summaryDigest(summary);
  const totalItems = summary.observations.length + summary.unresolved.length;
  function view(offset, finished = true) {
    const end = Math.min(offset + pageSize, totalItems);
    const split = summary.observations.length;
    return {
      id: "day", runId: "day", workflowId: "daily", installationId: "mac",
      finishedAt: finished ? "2026-12-23T00:01:00Z" : null, status: summary.status,
      summary: {
        ...summary, observations: summary.observations.slice(offset, end),
        unresolved: summary.unresolved.slice(Math.max(0, offset - split), Math.max(0, end - split)),
      },
      summaryPage: { summaryHash, totalItems, offset, nextOffset: end < totalItems ? end : null },
    };
  }
  let finished = false;
  const native = factory()({
    mcp__smedc__manage_workflow_run: async ({ workflowId, operation }) => {
      writes.push(operation);
      assert.equal(workflowId, "daily");
      assert.equal(operation.runId, "day");
      assert.equal(operation.installationId, "mac");
      const batch = operation.summaryBatch;
      if (!batch) return { summary: operation.summary };
      assert.equal(batch.summaryHash, summaryHash);
      assert.equal(batch.totalItems, totalItems);
      assert.ok(Buffer.byteLength(JSON.stringify(operation.summary)) <= 262144);
      assert.ok(operation.summary.observations.length + operation.summary.unresolved.length <= 100);
      finished = operation.kind === "finish";
      const ack = batch.index + 1 < batch.pageCount
        ? { runId: "day", summaryBatch: { ...batch } } : view(0, finished);
      return intercept ? intercept(ack, operation) : ack;
    },
    mcp__smedc__get_workflow_status: async ({ workflowId, runId, summaryPage }) => {
      reads.push(summaryPage);
      assert.equal(workflowId, "daily");
      assert.equal(runId, "day");
      if (summaryPage) assert.equal(summaryPage.summaryHash, summaryHash);
      const row = view(summaryPage?.offset ?? 0, finished);
      return { workflowId, runs: [changeRead ? changeRead(row) : row] };
    },
  });
  return { native, writes, reads };
}
test("daily result is handed to the service once with no local fallback for delivery", async () => {
  for (const outcome of ["disabled", "confirmed", "failed", "unknown"]) {
    const calls = [];
    const native = factory()({
      mcp__smedc__manage_workflow_run: async ({ operation }) => {
        calls.push(operation.kind);
        if (outcome === "unknown") throw new Error("response lost");
        return { runId: "day", status: outcome };
      },
    });
    const session = { ...dailySession, snapshot: { ...dailySession.snapshot,
      configuration: { wecomNotification: { enabled: outcome !== "disabled" } } } };
    const attempt = native.closeRun(session, dailySummary(1));
    if (outcome === "unknown") await assert.rejects(attempt, /response lost/);
    else assert.equal((await attempt).status, outcome);
    assert.deepEqual(calls, ["finish"]);
  }
});

test("a closure-only partial verifies the finish, retains files and rolls to the next scheduled day", async () => {
  const workflowType = "meituan-daily-ingestion";
  const window = {startDate: "2027-01-03", endDate: "2027-01-03"};
  const snapshot = {workflowType, window, lecaiWindow: {startDate: "2026-12-28", endDate: window.endDate},
    configurationVersion: 1, integrationVersion: 1};
  const session = {...dailySession, snapshot};
  const summary = {...dailySummary(1), status: "partial", unresolved: [
    {code: "WORKFLOW_SOURCE_UNAVAILABLE", nextStep: "[attendance:not_closed] 已核验的范围将保留。"}]};
  const current = {workflowId: "daily", workflowType, assignedInstallationId: "mac", controlState: "active",
    version: 1, integration: {version: 1}, assignmentEpoch: 2, controlVersion: 1,
    capability: {id: "enterprise-workflows-v1", version: "1.3.0", configurationSchemaVersion: 1,
      minimumLauncherVersion: "0.29.0", lecai: true}};
  const history = {workflowId: "daily", id: "day", runId: "day", installationId: "mac", snapshot};
  const calls = [];
  let state = "unknown";
  const native = factory()({
    mcp__smedc__query_enterprise_workflows: async () => current,
    mcp__smedc__get_workflow_status: async () => ({
      ...current, observedAt: new Date().toISOString(), runs: [history], nextCursor: null,
      installations: [{...readyInstallation(), workflowPackageVersion: "1.4.0", launcherVersion: "0.40.0"}],
      runActionRefs: [{runId: "day", actionId: "a"}], nextRunActionCursor: null,
    }),
    mcp__smedc__record_workflow_action: async () => ({
      actions: [{runId: "day", actionId: "a", state, receipt: {state}}],
    }),
    mcp__smedc__manage_workflow_run: async ({operation}) => {
      calls.push(operation.kind);
      if (operation.kind === "finish") {
        Object.assign(history, {status: "partial", summary: operation.summary, finishedAt: "2027-01-04T01:00:00Z"});
        throw new Error("lost committed finish response");
      }
      assert.equal(operation.kind, "start");
      return {runId: "next", snapshot: {...snapshot, window: operation.window,
        lecaiWindow: {startDate: "2026-12-29", endDate: operation.window.endDate}}};
    },
  }, {verifiedInstallation: {launcherVersion: "0.40.0"}});
  for (state of ["unknown", "intent", "failed"])
    await assert.rejects(native.closeRun(session, summary), /outstanding actions/);
  assert.deepEqual(calls, []);
  state = "confirmed";
  const result = await native.closeRun(session, summary);
  assert.deepEqual(result.summary, summary);
  assert.ok(result.finishedAt);
  await assert.rejects(native.finishedCleanupProof(session), /successful central run/);
  const input = {workflowId: "daily", workflowType, installationId: "mac", packageVersion: "1.4.0", window};
  assert.equal((await native.recoverRun(input)).alreadyCompleted, true);
  assert.deepEqual(calls, ["finish"]);
  const next = await native.recoverRun({...input, window: {startDate: "2027-01-04", endDate: "2027-01-04"}});
  assert.equal(next.snapshot.lecaiWindow.startDate, "2026-12-29");
  assert.deepEqual(calls, ["finish", "start"]);
  history.summary = {...summary, unresolved: [{code:"WORKFLOW_SOURCE_UNAVAILABLE", nextStep:"其他来源"}]};
  assert.equal((await native.recoverRun(input)).runId, "next");
});

test("daily summaries use bounded writes and independently paged, verified readback", async () => {
  for (const count of [100, 120, 1001]) {
    const summary = dailySummary(count);
    const { native, writes, reads } = summaryFixture(summary);
    const result = await native.closeRun(dailySession, summary);
    assert.equal(summaryDigest(result.summary), summaryDigest(summary));
    assert.equal(writes.length, Math.ceil(count / 100));
    assert.equal(writes.filter((op) => op.kind === "finish").length, 1);
    assert.equal(writes.at(-1).kind, "finish");
    assert.equal(summaryDigest(writes.flatMap((op) => op.summary.observations)),
      summaryDigest(summary.observations));
    if (count === 100) {
      assert.equal(writes[0].summaryBatch, undefined);
      assert.equal(reads.length, 0);
    } else {
      assert.equal(reads.length, Math.ceil(count / 71) - 1);
      writes.forEach((op, index) => {
        assert.equal(op.summaryBatch.index, index);
        assert.equal(op.summaryBatch.pageCount, writes.length);
        assert.equal(op.summaryBatch.target, "finish");
      });
    }
  }
});
test("daily recordSummary splits on UTF-8 byte size, keeping observations before issues", async () => {
  const summary = {
    ...dailySummary(3), phase: "preparing", status: "running",
    unresolved: Array.from({ length: 60 }, () => ({
      code: "WORKFLOW_SOURCE_UNAVAILABLE", nextStep: "核".repeat(1900),
    })),
  };
  const { native, writes } = summaryFixture(summary, { pageSize: 30 });
  const result = await native.recordSummary(dailySession, summary);
  assert.equal(summaryDigest(result.summary), summaryDigest(summary));
  assert.equal(writes.length, 2);
  assert.ok(writes.every((op) => op.kind === "record_summary" && op.summaryBatch.target === op.kind));
  assert.equal(writes[1].summary.observations.length, 0);
  assert.equal(writes.flatMap((op) => op.summary.unresolved).length, 60);
});
test("daily batching stops before finish on invalid acknowledgement or unsupported launcher", async () => {
  for (const intercept of [
    (ack) => ({ ...ack, runId: "another" }),
    (ack) => ({ ...ack, summaryBatch: { ...ack.summaryBatch, index: 9 } }),
    () => { throw new Error("MCP -32602"); },
  ]) {
    const summary = dailySummary(120);
    const { native, writes } = summaryFixture(summary, { intercept });
    await assert.rejects(native.closeRun(dailySession, summary));
    assert.equal(writes.length, 1);
    assert.equal(writes[0].kind, "record_summary");
  }
});
test("daily summary rejects missing, corrupt, out-of-order, cross-run and changed pages", async () => {
  for (const changeRead of [
    (row) => ({ ...row, summaryPage: undefined }),
    (row) => ({ ...row, id: "another" }),
    (row) => ({ ...row, summaryPage: { ...row.summaryPage, offset: 0 } }),
    (row) => ({ ...row, summaryPage: { ...row.summaryPage, summaryHash: "f".repeat(64) } }),
    (row) => ({ ...row, summary: { ...row.summary, observations: row.summary.observations.slice(1) } }),
    (row) => ({ ...row, summary: { ...row.summary, observations: row.summary.observations.toReversed() } }),
  ]) {
    const summary = dailySummary(120);
    const { native, writes } = summaryFixture(summary, { changeRead });
    await assert.rejects(native.closeRun(dailySession, summary));
    assert.equal(writes.length, 2);
  }
});
test("lost final acknowledgement reconciles the same finished daily run without replay", async () => {
  const summary = dailySummary(120);
  const { native, writes, reads } = summaryFixture(summary, {
    intercept(ack, op) {
      if (op.kind === "finish") throw new Error("transport interrupted");
      return ack;
    },
  });
  const result = await native.closeRun(dailySession, summary);
  assert.ok(result.finishedAt);
  assert.equal(summaryDigest(result.summary), summaryDigest(summary));
  assert.equal(writes.length, 2);
  assert.equal(reads[0], undefined);
});

test("workflow capability negotiation follows the verified local launcher for list, detail and status", async () => {
  for (const [launcherVersion, aware] of [[undefined, false], ["0.39.9", false], ["0.40.0", true], ["1.2.0", true]]) {
    const observed = [];
    const native = factory()({
      mcp__smedc__query_enterprise_workflows: async ({query}) => {
        observed.push(query);
        return {capability: {id: "enterprise-workflows-v1", configurationSchemaVersion: 1,
          version: query.lecaiAware ? "1.3.0" : "1.2.0", minimumLauncherVersion: "0.29.0"}};
      },
      mcp__smedc__get_workflow_status: async input => {
        observed.push(input);
        return {workflowId:"w", runActionRefs: [{runId:"r", actionId:"a"}], nextRunActionCursor:null};
      },
      mcp__smedc__record_workflow_action: async input => {
        observed.push(input);
        return {actions:[{runId:"r", actionId:"a", state:"intent"}]};
      },
    }, {officialBinding: {entryName: "smedc", namespace: "mcp__smedc__",
      serviceOrigin: "https://api.smedatacenter.xyz", launcherVersion}});
    await native.discover({lecaiAware: !aware});
    await native.getWorkflow({enterpriseKey: "e", workflowType: "weekly-business-report"});
    await native.status({workflowId: "w", actionCursor: "page", lecaiAware: !aware});
    await native.recoverActions({workflowId: "w", runId: "r"}, async () => {});
    assert.equal(observed.length, 5);
    assert.equal(observed[4].operation.kind, "get");
    for (const input of observed) {
      assert.equal(Object.hasOwn(input, "lecaiAware"), aware);
      if (aware) assert.equal(input.lecaiAware, true);
    }
  }
});

test("attendance uses an existing lease, reconciles a lost response and never repeats the import", async () => {
  const hash = value => require("node:crypto").createHash("sha256").update(JSON.stringify(value)).digest("hex");
  const day = "2027-01-03", runId = "run";
  const identity = { companyRef: "lc", kind: "attendance", sourceHash: "a".repeat(64),
    storeNames: ["甲店"], window: { endDate: day, startDate: day } };
  const actionId = "attendance_" + hash([runId, identity]).slice(0, 48);
  const session = { snapshot: { workflowType: "meituan-daily-ingestion", workflowPackageVersion: "1.7.1",
    lecaiWindow: {startDate: "2026-12-28", endDate: day},
    configuration: { lecai: {companyRef: "lc", companyName: "集团", stores: [{storeId: "s", storeName: "甲店", fromDay: day, paths: ["集团/甲店"], orgCodes: ["001"]}]} } },
    runId, lecaiAvailable: true, assignmentEpoch: 1, controlVersion: 2, installationId: "m",
    lecaiReady: true, lecaiDiscovery: {discoveredAt: new Date().toISOString(), installationId: "m",
      companyRef: "lc", companyName: "集团", stores: [{code: "001", path: "集团/甲店", departments: []}]},
    workflowId: "flow", enterpriseKey: "e" };
  const prepared = { intent: { actionId, identity }, args: {file: {encoding:"path", path: "/tmp/" + identity.sourceHash + ".json"}} };
  let sent = 0, claims = 0;
  const native = factory()({
    mcp__smedc__manage_workflow_run: async () => ({allowed:true}),
    mcp__smedc__record_workflow_action: async ({operation}) => {
      if (operation.kind === "intent") {
        claims++;
        if (claims === 1) throw new Error("claim response lost");
        if (claims === 2) session.leaseLost = true;
        return {actions:[{actionId, state: "intent", permitted: !sent, identityHash:hash(identity)}]};
      }
      return {actions: [!sent ? {actionId, identity, runId, state:"intent"}
        : {actionId, identity, runId, state:"confirmed", receipt:{state:"confirmed", attendance:{
          receiptId:"receipt", action:"import_external_attendance", days:[{storeId:"s", day}]
        }}}]};
    },
    mcp__smedc__manage_workforce: async ({request}) => {
      sent++;
      assert.equal(request.workflowAction.actionId, actionId);
      assert.equal(request.file.path, prepared.args.file.path);
      assert.equal(request.enterpriseKey, "e");
      throw new Error("response lost");
    },
  }, {saveOutcome: async () => {}});
  assert.equal((await native.submitAttendance(session, prepared)).state, "intent");
  assert.equal((await native.submitAttendance(session, prepared)).state, "intent");
  assert.equal(sent, 0);
  session.leaseLost = false;
  assert.equal((await native.submitAttendance(session, prepared)).state, "confirmed");
  assert.equal((await native.submitAttendance(session, prepared)).receipt.receiptId, "receipt");
  await assert.rejects(native.submitAttendance({...session, lecaiAvailable:false}, prepared), /Lecai/);
  await assert.rejects(native.submitAttendance({...session, lecaiReady:false}, prepared), /Lecai/);
  session.lecaiDiscovery.stores[0].code = "002";
  await assert.rejects(native.submitAttendance(session, prepared), /Lecai/);
  assert.equal(sent, 1);
});

test("manual Lecai readback before enablement preserves checks and does not start a run", async () => {
  const old = {capability: "meituan_erp", status: "ready", checkedAt: new Date().toISOString(), nextStep: ""};
  const installation = {installationId: "m", version: 3, state: "paused", launcherVersion: "0.41.3",
    workflowPackageVersion: "1.5.0", firstRunVerification: "verified", readinessChecks: [old]};
  const status = {workflowId: "flow", enterpriseKey: "e", workflowType: "meituan-daily-ingestion",
    assignedInstallationId: "m", installations: [installation]};
  const directory = {companyName: "集团", discoveredAt: new Date().toISOString(),
    stores: [{code: "001", path: "集团/甲店", departments: ["集团/甲店/前厅"]}]};
  const check = {capability: "lecai", status: "ready", checkedAt: directory.discoveredAt, nextStep: ""};
  const operation = {kind: "record_checks", installationId: "m", expectedVersion: 3, firstRunVerification: "verified",
    checks: [old, check], lecaiDiscovery: directory};
  let writes = 0;
  const native = factory()({
    mcp__smedc__get_workflow_status: async () => status,
    mcp__smedc__manage_workflow_installation: async (value) => {
      assert.equal(value.operation.kind, "record_checks");
      assert.equal(value.operation.checks[0].checkedAt, old.checkedAt);
      writes++;
      assert.equal(value.operation.expectedVersion, installation.version);
      installation.version++;
      installation.readinessChecks = structuredClone(value.operation.checks);
      return installation;
    },
    mcp__smedc__query_enterprise_workflows: async () => ({
      ...status, capability: {id: "enterprise-workflows-v1", version: "1.3.0", configurationSchemaVersion: 1,
        minimumLauncherVersion: "0.29.0", lecai: true},
      lecaiDiscovery: {...directory, installationId: "m", deviceAlias: "电脑", companyRef: "service-only"},
    }),
  }, {verifiedInstallation: {launcherVersion: "0.41.3"}});
  const args = {workflowId: "flow", installationId: "m", prepared: {workflowId: "flow", operation}};
  const actual = await native.refreshLecai(args);
  assert.equal(actual.lecaiDiscovery.companyRef, "service-only");
  await assert.rejects(native.refreshLecai(args), /assigned/);
  operation.expectedVersion = installation.version;
  directory.stores[0].employeeId = "forbidden";
  await assert.rejects(native.refreshLecai(args), /directory/);
  delete directory.stores[0].employeeId;
  delete operation.lecaiDiscovery;
  check.status = "needs_login";
  await assert.rejects(native.refreshLecai(args), /directory/);
  check.checkedAt = new Date(Date.parse(directory.discoveredAt) + 1000).toISOString();
  assert.equal((await native.refreshLecai(args)).lecaiReady, false);
  status.assignedInstallationId = "other";
  await assert.rejects(native.refreshLecai(args), /assigned/);
  assert.equal(writes, 2);
});

test("explicit same-window attendance retry preserves only confirmed business evidence", async () => {
  const workflowType = "meituan-daily-ingestion";
  const window = {startDate: "2027-01-03", endDate: "2027-01-03"};
  const configuration = {type: workflowType, lecai: {stores: [{storeId:"s", fromDay:"2026-12-29"}]}};
  const snapshot = {workflowType, window, configuration, workflowPackageVersion:"1.4.0",
    lecaiWindow:{startDate:"2026-12-28",endDate:window.endDate}, configurationVersion:1, integrationVersion:1};
  const summary = {...dailySummary(120),status:"partial",unresolved:[
    {code:"WORKFLOW_SOURCE_UNAVAILABLE",nextStep:"[attendance:not_closed] 已延期"}]};
  const prior = {...dailySession,id:"day",snapshot,userAccountId:"u",mode:"scheduled",status:"partial",
    finishedAt:"2027-01-04T01:00:00Z",summary};
  const current = {workflowId:"daily",workflowType,configuration,assignedInstallationId:"mac",controlState:"active",
    version:1,integration:{version:1},assignmentEpoch:2,controlVersion:1,expectedWindow:window,
    capability:{id:"enterprise-workflows-v1",version:"1.3.1",configurationSchemaVersion:1,minimumLauncherVersion:"0.29.0",lecai:true}};
  const next={...prior, id:"next",runId:"next",workflowPackageVersion:"1.4.1",status:"running",
    snapshot:{...snapshot,workflowPackageVersion:"1.4.1"},finishedAt:null,summary:null};
  const calls=[];
  let state="confirmed", kind="upload", running=false;
  const native=factory()({
    mcp__smedc__query_enterprise_workflows:async()=>current,
    mcp__smedc__get_workflow_status:async({runId,summaryPage})=>{
      const offset=summaryPage?.offset??0;
      const old={...prior,summary:{...summary,observations:summary.observations.slice(offset,offset+100),
        unresolved:offset?summary.unresolved:[]},summaryPage:{offset,totalItems:121,summaryHash:summaryDigest(summary),
          nextOffset:offset?null:100}};
      return {...current,observedAt:new Date().toISOString(),runs:running&&!runId?[next,old]:[old],nextCursor:null,
        installations:[{...readyInstallation(),workflowPackageVersion:"1.4.1",launcherVersion:"0.40.0"}],
        runActionRefs:runId==="next"?[]:[{runId:"day",actionId:"a"}],nextRunActionCursor:null};
    },
    mcp__smedc__record_workflow_action: async({operation})=>{
      assert.equal(operation.kind,"get");
      return {actions:[{runId:"day",actionId:"a",identity:{kind},state,receipt:{state}}]};
    },
    mcp__smedc__manage_workforce: async()=>assert.fail("must not write during recovery"),
    mcp__smedc__manage_workflow_run: async({operation})=>{
      calls.push(operation.kind);
      if(operation.kind==="start") assert.equal(operation.mode,"scheduled");
      else assert.equal(operation.kind,"resume");
      return next;
    }
  },{verifiedInstallation:{launcherVersion:"0.40.0"}});
  const input={workflowType,workflowId:"daily",installationId:"mac",window,packageVersion:"1.4.1",retryAttendanceRunId:"day"};
  await assert.rejects(native.recoverRun({...input,backfill:{}}),/same assigned/);
  await assert.rejects(native.recoverRun({...input,retryAttendanceRunId:"different"}),/same assigned/);
  current.capability.version="1.3.0";
  await assert.rejects(native.recoverRun(input),/same assigned/);
  current.capability.version="1.3.1";
  current.expectedWindow={startDate:"2027-01-04",endDate:"2027-01-04"};
  await assert.rejects(native.recoverRun(input),/same assigned/);
  current.expectedWindow=window;
  kind="attendance";
  await assert.rejects(native.recoverRun(input),/prior attendance/);
  kind="upload"; state="unknown";
  await assert.rejects(native.recoverRun(input),/outstanding/);
  state="confirmed";
  assert.deepEqual(calls,[]);
  const retry=await native.recoverRun(input);
  assert.equal(retry.runId,"next");
  assert.equal(retry.attendanceRetry.sourceRunId,"day");
  assert.equal(retry.attendanceRetry.observations.length,120);
  await assert.rejects(native.claim(retry,{identity:{kind:"upload"}}),/Attendance-only/);
  assert.throws(()=>native.linkedUploadArgs(retry,{},{}),/Attendance-only/);

  await assert.rejects(native.closeRun(retry,dailySummary(1)),/business observations/);
  running=true;
  await assert.rejects(native.recoverRun(input),/same assigned/);
  assert.equal((await native.recoverRun({...input,resume:{runId:"next"}})).runId,"next");
  assert.deepEqual(calls,["start","resume"]);

  const upgrade={...input, retryAttendanceRunId:undefined, packageVersion:"1.4.2",
    window:{startDate:"2027-01-04",endDate:"2027-01-04"}};
  await assert.rejects(native.recoverRun(upgrade),/original package/);
  current.capability.version="1.3.2";
  next.mode="backfill";
  await assert.rejects(native.recoverRun(upgrade),/original package/);
  next.mode="scheduled";
  const resumed=await native.recoverRun(upgrade);
  assert.equal(resumed.runId,"next");
  assert.deepEqual(resumed.snapshot.window,window);
  assert.equal(resumed.attendanceRetry.sourceRunId,"day");
  assert.deepEqual(calls,["start","resume","resume"]);
  running=false;
  summary.unresolved[0].nextStep="[attendance:file] retained";
  await assert.rejects(native.recoverRun(input),/finished attendance deferral/);
  assert.equal((await native.recoverRun({...input, packageVersion:"1.4.2",retryAttendanceRunId:undefined})).alreadyCompleted,true);
  await assert.rejects(native.closeRun(resumed,{...summary,observations:[]}),/daily evidence/);
});

function dailyInvocationFixture() {
  const workflowType = "meituan-daily-ingestion";
  const input = { workflowId: "daily", workflowType, installationId: "mac", enterpriseKey: "demo",
    packageVersion: "1.5.0" };
  const window = day => ({ startDate: day, endDate: day });
  const targetDate = "2027-01-03";
  const status = { workflowId: "daily", workflowType, assignedInstallationId: "mac", controlState: "active",
    assignmentEpoch: 2, controlVersion: 1, version: 3, integration: { version: 4 },
    configuration: { type: workflowType, datasets: ["business"], storeNames: ["A", "B"] },
    capability: { id: "enterprise-workflows-v1", version: "1.4.0", configurationSchemaVersion: 1,
      minimumLauncherVersion: "0.40.0", lecai: true },
    expectedWindow: window(targetDate),
    dailyCatchUp: { targetDate, dates: ["2027-01-01", "2027-01-02"], deferredDates: ["2026-12-30"] } };
  const runs = [], calls = [], actions = [];
  function open(day, version = input.packageVersion) {
    const id = "daily-" + runs.length;
    const run = { ...dailySession, id, runId: id, workflowPackageVersion: version,
      mode: "scheduled", finishedAt: null, status: "running",
      snapshot: { workflowType, window: window(day), workflowPackageVersion: version,
        configuration: status.configuration, configurationVersion: 3, integrationVersion: 4,
        ...(day === targetDate ? { lecaiWindow: {startDate: "2026-12-28", endDate: day} } :
          version === input.packageVersion ?
            { catchUp: {targetDate, remaining: [{dataset:"business",storeNames:["B"]}]} } : {}) } };
    runs.unshift(run);
    return run;
  }
  const tools = {
    mcp__smedc__query_enterprise_workflows: async () => status,
    mcp__smedc__get_workflow_status: async ({runId, cursor}) => {
      const rows = runId ? runs.filter(r => r.id === runId) : cursor ? runs.slice(1) : runs.slice(0,1);
      return { ...status, observedAt: new Date().toISOString(), runs: rows,
        nextCursor: !cursor && !runId && runs.length > 1 ? "older" : null,
        dailyCatchUp: cursor || runId ? undefined : status.dailyCatchUp,
        installations: [{...readyInstallation(),workflowPackageVersion:input.packageVersion,launcherVersion:"0.40.0"}],
        runActionRefs: actions.filter(a => a.runId === runId), nextRunActionCursor: null };
    },
    mcp__smedc__record_workflow_action: async ({operation}) => {
      assert.equal(operation.kind, "get");
      return { actions: actions.filter(a => operation.actionIds.includes(a.actionId)) };
    },
    mcp__smedc__query_jobs: async ({query}) => {
      assert.equal(query.mode, "action");
      calls.push(["query", query.actionId]);
      return {jobs:[],nextCursor:null};
    },
    mcp__smedc__manage_workflow_run: async ({operation}) => {
      const {kind,runId,summary} = operation;
      calls.push([kind, operation.window?.startDate ?? runId]);
      if (kind === "start") {
        assert.equal(operation.mode, "scheduled");
        assert.equal(operation.window.startDate, operation.window.endDate);
        return open(operation.window.startDate);
      }
      const run = runs.find(r => r.id === runId);
      assert.ok(run && !run.finishedAt);
      if (kind === "resume") return run;
      assert.equal(kind, "finish");
      const zeros = summary.observations.filter(o => o.status === "observed_zero");
      if (zeros.length) {
        const {zeroSource, ...row} = zeros[0];
        const conflict = {...summary,status:"needs_attention",cleanup:"blocked",
          observations:[{...row,status:"incomplete"}]};
        Object.assign(run,{status:conflict.status,summary:conflict});
        return {...run,zeroConflicts:[{...row,conflictHash:"b".repeat(64)}]};
      }
      return Object.assign(run,{status:summary.status,summary,finishedAt:new Date().toISOString()});
    }
  };
  const create = () => factory()(tools, {verifiedInstallation:{launcherVersion:"0.40.0"}});
  return {input,status,tools,create,open,calls,actions,runs};
}
test("a single daily invocation resumes first, crosses failed and unknown dates once and ends with yesterday", async () => {
  const {input,create,open,calls,actions} = dailyInvocationFixture();
  const old = open("2026-12-31","1.4.2");
  const failed = { ...dailySummary(0), status: "failed",
    unresolved: [{code:"WORKFLOW_SOURCE_UNAVAILABLE",nextStep:"核对原件"}] };
  let step = await create().nextDailyRun(input);
  assert.equal(step.session.runId, old.id);
  assert.equal(step.session.snapshot.workflowPackageVersion, "1.4.2");
  assert.equal(step.deferredDates[0],"2026-12-30");
  const next = () => create().nextDailyRun(input, JSON.parse(JSON.stringify(step.batch)));
  assert.equal((await next()).session.runId, old.id);
  await create().finishDailyRun(step.session, failed);
  step = await next();
  assert.equal(step.session.snapshot.window.endDate,"2027-01-01");
  const identity = {kind:"upload",dataset:"business",storeNames:["A"],window:step.session.snapshot.window};
  await assert.rejects(create().claim(step.session,{identity}), /outside/);
  assert.throws(() => create().linkedUploadArgs(step.session,{identity},{}), /outside/);
  await create().finishDailyRun(step.session, failed);
  step = await next();
  assert.equal(step.session.snapshot.window.endDate,"2027-01-02");
  actions.push({actionId:"uncertain",state:"unknown",runId:step.session.runId,identity:{kind:"upload",dataset:"business"}});
  await assert.rejects(create().finishDailyRun(step.session,dailySummary(0)),/unknown daily action/);
  const unknown = {...failed,status:"unknown",
    unresolved:[{code:"WORKFLOW_ACTION_UNKNOWN",actionId:"uncertain",nextStep:"核对原任务"}]};
  const saved = await create().finishDailyRun(step.session,unknown);
  assert.equal(saved.status,"unknown");
  assert.ok(saved.finishedAt);
  assert.equal((await create().finishDailyRun(step.session,unknown)).finishedAt,saved.finishedAt);
  step = await next();
  assert.equal(step.session.snapshot.lecaiWindow.startDate,"2026-12-28");
  await create().finishDailyRun(step.session,failed);
  assert.equal((await next()).done,true);
  assert.deepEqual(calls.map(c=>c.join("/")),["resume/daily-0","resume/daily-0","finish/daily-0",
    "start/2027-01-01","finish/daily-1","start/2027-01-02","query/uncertain","finish/daily-2",
    "start/2027-01-03","finish/daily-3"]);
});
test("daily selection ignores unsupported plans, deduplicates terminal windows and stops at midnight",async()=>{
  for (const reason of ["old","absent","attendance"]) {
    const {input,open,status,create,calls}=dailyInvocationFixture();
    if (reason==="old") status.capability.version="1.3.2";
    else delete status.dailyCatchUp;
    const run=open("2027-01-03");
    const summary=reason==="attendance"?{...dailySummary(1),status:"partial",
      unresolved:[{code:"WORKFLOW_SOURCE_UNAVAILABLE",nextStep:"[attendance:not_closed] 未收档"}]}:dailySummary(1);
    Object.assign(run,{finishedAt:new Date().toISOString(),status:summary.status,summary});
    const step=await create().nextDailyRun(input);
    assert.ok(step.session.alreadyCompleted);
    assert.equal((await create().nextDailyRun(input,step.batch)).done,true);
    assert.deepEqual(calls,[]);
  }
  const {input,create,status}=dailyInvocationFixture();
  const step = await create().nextDailyRun(input);
  await create().finishDailyRun(step.session,{...dailySummary(0),status:"failed",
    unresolved:[{code:"WORKFLOW_SOURCE_UNAVAILABLE",nextStep:"核对原件"}]});
  status.expectedWindow={startDate:"2027-01-04",endDate:"2027-01-04"};
  const stopped=await create().nextDailyRun(input,step.batch);
  assert.equal(stopped.done,true);
  assert.equal(stopped.windowChanged,true);
  assert.equal(stopped.remainingDates.join(","),"2027-01-02,2027-01-03");
});
test("daily control, permission, binding, uncertain finish and lease failures stop the invocation",async()=>{
  const {input,create,status,calls,tools}=dailyInvocationFixture();
  status.controlState="paused";
  await assert.rejects(create().nextDailyRun(input),/paused/);
  status.controlState="active";
  status.dailyCatchUp.dates.reverse();
  await assert.rejects(create().nextDailyRun(input),/Invalid central/);
  status.dailyCatchUp.dates.reverse();
  assert.deepEqual(calls,[]);
  const step=await create().nextDailyRun(input);
  await assert.rejects(create().finishDailyRun(step.session,dailySummary(1)),/outside/);
  const result={...dailySummary(0),observations:[
    {dataset:"business",storeName:"B",date:"2027-01-01",status:"confirmed"}]};
  await assert.rejects(create().finishDailyRun({...step.session,leaseLost:true},result),/lease/);
  await assert.rejects(create().finishDailyRun(step.session,{...result,status:"failed",
    unresolved:[{code:"WORKFLOW_PERMISSION_DENIED",nextStep:"停止"}]}),/authority/);
  tools.mcp__smedc__manage_workflow_run=async()=>({ok:false,error:{code:"WORKFLOW_PERMISSION_DENIED"}});
  await assert.rejects(create().finishDailyRun(step.session,result),/PERMISSION_DENIED/);
  tools.mcp__smedc__manage_workflow_run=async()=>{throw new Error("transport lost")};
  await assert.rejects(create().finishDailyRun(step.session,result),/Reconcile daily finish/);
  status.assignmentEpoch++;
  await assert.rejects(create().nextDailyRun(input,step.batch),/changed/);
});
test("daily zero conflicts retain the incomplete evidence, never consent, and allow the next date",async()=>{
  const {input,create,calls}=dailyInvocationFixture();
  const step=await create().nextDailyRun(input);
  const zero={dataset:"business",date:"2027-01-01",storeName:"B",status:"observed_zero",evidenceHash:"a".repeat(64)};
  const result=await create().finishDailyRun(step.session,{...dailySummary(0),observations:[zero]});
  assert.equal(result.status,"needs_attention");
  assert.equal(result.summary.observations[0].status,"incomplete");
  assert.equal(result.summary.cleanup,"retained");
  assert.equal(result.zeroConflicts[0].conflictHash,"b".repeat(64));
  assert.equal(calls.filter(([kind])=>kind==="finish").length,2);
  assert.equal((await create().nextDailyRun(input,step.batch)).session.snapshot.window.endDate,"2027-01-02");
});

test("the server can prioritize yesterday, reuse all terminal outcomes and isolate part of a history date", async () => {
  for (const result of ["partial", "failed", "needs_attention", "unknown", "succeeded"]) {
    const {input,create,status,open,calls}=dailyInvocationFixture();
    const day = status.dailyCatchUp.targetDate;
    const target = open(day);
    Object.assign(target, {finishedAt:new Date().toISOString(), status:result, summary:{...dailySummary(1),status:result}});
    const old = open("2027-01-01");
    Object.assign(old, {finishedAt:new Date().toISOString(), status:"succeeded", summary:dailySummary(0)});
    Object.assign(status.dailyCatchUp, {prioritizeTarget:true, targetRunId:target.id, deferredDates:["2027-01-01"]});
    const step = await create().nextDailyRun(input);
    assert.ok(step.session.alreadyCompleted);
    assert.equal(step.session.status, result);
    assert.equal((await create().recoverRun({...input, window:status.expectedWindow})).runId,target.id);
    assert.deepEqual(calls, []);
    const next = await create().nextDailyRun(input,step.batch);
    assert.equal(next.deferredDates[0],"2027-01-01");
    assert.equal(next.session.snapshot.catchUp.remaining[0].storeNames.join(","),"B");
    assert.deepEqual(calls,[["start","2027-01-01"]]);
  }
});

test("yielded runs reconcile original jobs, keep observations and unknowns and release yesterday", async () => {
  const {input,status,create,open,calls,actions,tools}=dailyInvocationFixture();
  status.dailyCatchUp.prioritizeTarget=true;
  const old = open("2027-01-01");
  const observation = {dataset:"business",storeName:"B",date:"2027-01-01",status:"confirmed"};
  old.summary={...dailySummary(0),phase:"running",status:"running",observations:[observation]};
  old.yieldDaily=true;
  for (const actionId of ["missing","done","conflicting"])
    actions.push({actionId,state:"unknown",runId:old.id,identity:{kind:"upload",dataset:"business"}});
  const get=tools.mcp__smedc__record_workflow_action;
  tools.mcp__smedc__record_workflow_action=async arg=>{
    if (arg.operation.kind==="get") return get(arg);
    assert.equal(arg.operation.kind,"resolve_unknown");
    const {receipt}=arg.operation;
    assert.equal(receipt.actionId,"done");
    assert.equal(receipt.jobId,"original");
    assert.equal(receipt.state,"confirmed");
    Object.assign(actions[1],{state:"confirmed",receipt});
    return {actions:[actions[1]]};
  };
  tools.mcp__smedc__query_jobs=async ({query})=>({jobs:query.actionId==="done" ?
    [{result:"accepted",actionId:"done",job:{kind:"partition_import",id:"original",status:"published"}}] :
    query.actionId==="conflicting"?[{result:"receipt_conflict",actionId:"conflicting",
      job:{kind:"row_import",id:"previous",status:"applied"}}]:[], nextCursor:null});
  const step = await create().nextDailyRun(input);
  assert.deepEqual(calls,[["resume",old.id]]);
  const session=JSON.parse(JSON.stringify(step.session));
  await assert.rejects(create().claim(session,{identity:{kind:"upload"}}),/stalled/);
  await assert.rejects(create().deferStalledDaily({...session,yieldDaily:undefined}),/authority/);
  const closed=await create().deferStalledDaily(session);
  assert.equal(closed.status,"needs_attention");
  assert.equal(closed.summary.cleanup,"retained");
  assert.equal(closed.summary.unresolved[1].actionId,"missing");
  assert.equal(closed.summary.unresolved[2].actionId,"conflicting");
  assert.deepEqual(closed.summary.observations,[observation]);
  assert.ok(closed.finishedAt);
  assert.equal((await create().deferStalledDaily(session)).finishedAt,closed.finishedAt);
  assert.equal((await create().nextDailyRun(input,step.batch)).session.snapshot.window.endDate,status.dailyCatchUp.targetDate);
  assert.deepEqual(calls,[["resume",old.id],["finish",old.id],["start","2027-01-03"]]);
});

test("attendance retries resume before yesterday with or without legacy local state", async()=>{
  for (const marked of [true,false]) {
    const {input,status,create,open,calls,tools,actions}=dailyInvocationFixture();
    status.configuration.lecai={stores:[{storeName:"A"}]};
    tools.mcp__smedc__manage_workforce=async()=>assert.fail("no attendance write");
    const original=open(status.dailyCatchUp.targetDate);
    // get_workflow_status pages by random ID. Earlier runs can be on the first page.
    original.startedAt="2027-01-04T02:00:00Z";
    Object.assign(open(status.dailyCatchUp.targetDate), {startedAt:"2027-01-04T00:00:00Z",
      finishedAt:"2027-01-04T01:00:00Z",status:"failed"});
    const summary={...dailySummary(1),status:"partial",unresolved:[
      {code:"WORKFLOW_SOURCE_UNAVAILABLE",nextStep:"[attendance:not_closed] 未收档"}]};
    Object.assign(original,{finishedAt:new Date().toISOString(),userAccountId:"u",status:"partial",summary});
    const retry=open(status.dailyCatchUp.targetDate);
    retry.userAccountId="u";
    if (marked) retry.snapshot.attendanceRetrySourceRunId=original.id;
    status.expectedWindow={startDate:"2027-01-04",endDate:"2027-01-04"};
    status.dailyCatchUp.targetDate="2027-01-04";
    const step=await create().nextDailyRun(input);
    assert.equal(step.session.attendanceRetry.sourceRunId,original.id);
    assert.deepEqual(step.session.attendanceRetry.observations,summary.observations);
    assert.deepEqual(calls,[["resume",retry.id]]);
    await assert.rejects(create().claim(step.session,{identity:{kind:"upload"}}),/Attendance-only/);
    const resumed=await create().nextDailyRun({...input,resume:step.session},step.batch);
    assert.equal(resumed.session.attendanceRetry.sourceRunId,original.id);
    actions.push({actionId:"alien",runId:retry.id,state:"unknown",identity:{kind:"upload"}});
    await assert.rejects(create().nextDailyRun(input),/repurpose/);
  }
});

test("persisted conflict after a lost response never resends the conflicting zero", async () => {
  for (const restart of [false,true]) {
    const {input,create,tools,calls,runs}=dailyInvocationFixture();
    const step=await create().nextDailyRun(input);
    const zero={dataset:"business",date:"2027-01-01",storeName:"B",status:"observed_zero",evidenceHash:"a".repeat(64)};
    const summary={...dailySummary(0),observations:[zero]};
    const manage=tools.mcp__smedc__manage_workflow_run;
    let attempts=0;
    tools.mcp__smedc__manage_workflow_run=async arg=>{
      const result=await manage(arg);
      if (arg.operation.summary?.observations[0]?.status==="observed_zero") {
        attempts++;
        runs[0].zeroConflicts=result.zeroConflicts;
        throw new Error("transport lost after conflict");
      }
      return result;
    };
    if (restart) {
      await assert.rejects(create().closeRun(step.session,summary),/transport lost/);
      step.session=(await create().nextDailyRun(input,step.batch)).session;
    }
    const result=await create().finishDailyRun(step.session,restart ? step.session.summary : summary);
    assert.equal(result.summary.observations[0].status,"incomplete");
    assert.equal(result.summary.observations[0].evidenceHash,zero.evidenceHash);
    assert.equal(result.status,"needs_attention");
    assert.equal(attempts,1);
    assert.equal(calls.filter(([kind])=>kind==="finish").length,2);
  }
});

test("a rejected success closes as needs_attention only after verifying the original run",async()=>{
  const {input,create,tools}=dailyInvocationFixture();
  const step=await create().nextDailyRun(input);
  const manage=tools.mcp__smedc__manage_workflow_run;
  tools.mcp__smedc__manage_workflow_run=async arg=>arg.operation.summary?.status==="succeeded"
    ? {ok:false,error:{code:"WORKFLOW_ACTION_UNKNOWN"}} : manage(arg);
  const saved=await create().finishDailyRun(step.session,dailySummary(0));
  assert.equal(saved.status,"needs_attention");
  assert.equal(saved.summary.unresolved[0].code,"WORKFLOW_ACTION_UNKNOWN");
  assert.ok(saved.finishedAt);
});

test("upgrading a stranded daily run requests fresh checks before the old lease", async () => {
  const {input,open,tools,create,calls}=dailyInvocationFixture();
  open("2027-01-01","1.4.2");
  const read=tools.mcp__smedc__get_workflow_status;
  tools.mcp__smedc__get_workflow_status=async args=>{
    const result=await read(args);
    result.installations[0].readinessChecks[0].checkedAt="2020-01-01T00:00:00Z";
    return result;
  };
  await assert.rejects(create().nextDailyRun(input),/WORKFLOW_READINESS_REFRESH_REQUIRED/);
  assert.deepEqual(calls,[]);
});
