/* Evaluate this function expression in the invoking host with its actual tools object.
   No network, credentials, scheduler file writes or alternate SMEDC client. */
(function createNativeAdapters(tools, options = {}) {
  const names = {
    projects: "mcp__codex_app__list_projects",
    automation: "mcp__codex_app__automation_update",
    archive: "mcp__codex_app__set_thread_archived",
  };
  const now = () => new Date().toISOString();
  const pythonExecutable = options.pythonExecutable ?? "python3";
  const attendancePackageVersion = "1.4.0";
  const attendanceLauncherVersion = "0.40.0";
  const menuPackageVersion = "1.1.0";
  const notificationPackageVersion = "1.3.0";
  const notificationLauncherVersion = "0.35.0";
  const serverWecomPackageVersion = "1.2.0";
  const menuLauncherVersion = "0.32.0";
  const serverWecomLauncherVersion = "0.34.0";
  function versionAtLeast(value, minimum) {
    const actual = /^(\d+)\.(\d+)\.(\d+)$/.exec(value ?? "");
    const wanted = /^(\d+)\.(\d+)\.(\d+)$/.exec(minimum);
    if (!actual || !wanted) return false;
    for (let index = 1; index <= 3; index++) {
      const difference = Number(actual[index]) - Number(wanted[index]);
      if (difference !== 0) return difference > 0;
    }
    return true;
  }
  function unwrap(result) {
    if (!result) throw new Error("TOOL_UNAVAILABLE");
    if (result.isError) {
      let errorCode = result.structuredContent?.error?.code;
      if (
        !result.structuredContent &&
        result.content?.length === 1 &&
        result.content[0].type === "text"
      ) {
        try {
          errorCode = JSON.parse(result.content[0].text)?.error?.code;
        } catch {
          // Plain-text tool failures retain the existing classification.
        }
      }
      const code =
        errorCode === "RECEIPT_ID_CONFLICT"
          ? errorCode
          : (JSON.stringify(result).match(
              /\b(?:WORKFLOW|ORDER_SCOPE|AUTH|LAUNCHER|SMEDC)_[A-Z_]+\b/,
            )?.[0] ?? "TOOL_REJECTED");
      const error = new Error(code);
      error.code = code;
      error.toolResult = redactJournal(result);
      throw error;
    }
    let data = result.structuredContent;
    if (data === undefined && Array.isArray(result.content)) {
      const values = result.content
        .filter((c) => c.type === "text")
        .map((c) => {
          try {
            return JSON.parse(c.text);
          } catch {
            return undefined;
          }
        })
        .filter((v) => v !== undefined);
      if (values.length !== 1)
        throw new Error("No unambiguous structured tool response");
      data = values[0];
    }
    data ??= result;
    if (data.ok === false || data.error) {
      const code =
        typeof data.error?.code === "string" &&
        /^[A-Z0-9_]+$/.test(data.error.code)
          ? data.error.code
          : "TOOL_REJECTED";
      const error = new Error(code);
      error.code = code;
      error.toolResult = redactJournal(result);
      throw error;
    }
    return data.data ?? data;
  }
  async function call(name, input) {
    if (typeof tools[name] !== "function")
      throw new Error("unsupported: missing native tool " + name);
    return unwrap(await tools[name](input));
  }
  function lecaiAware() {
    // Only the local core-verified launcher can opt in. A remote installation
    // (possibly on another computer) is not evidence of this host's version.
    return versionAtLeast(options.officialBinding?.launcherVersion ??
      options.verifiedInstallation?.launcherVersion, attendanceLauncherVersion);
  }
  function workflowQuery({ lecaiAware: ignored, ...query }) {
    return lecaiAware() ? { ...query, lecaiAware: true } : query;
  }
  async function mcp(name, input) {
    const binding = options.officialBinding;
    if (
      !binding ||
      binding.entryName !== "smedc" ||
      binding.namespace !== "mcp__smedc__" ||
      binding.serviceOrigin !== "https://api.smedatacenter.xyz"
    )
      throw new Error("Official core-verified smedc binding required");
    const expected = binding.namespace + name;
    const actual = options.smedcTools?.[name] ?? expected;
    if (actual !== expected)
      throw new Error("Nonofficial or ambiguous SMEDC tool binding");
    if (name === "query_enterprise_workflows") input = { query: workflowQuery(input.query) };
    if (name === "get_workflow_status" || (name === "record_workflow_action" && input.operation.kind === "get"))
      input = workflowQuery(input);
    if (name === "manage_workflow_installation" && input.operation?.kind === "record_checks" &&
        (input.operation.lecaiDiscovery || input.operation.checks.some((c) => c.capability === "lecai")) &&
        (!lecaiAware() || !Number.isSafeInteger(input.operation.expectedVersion)))
      throw new Error("Verified launcher and installation version required for Lecai checks");
    if (name === "manage_workflow_installation" && input.operation?.kind === "migration_preview")
      checkMigrationPolicy(input.operation.manifest);
    return call(actual, input);
  }
  function bind(session) {
    const { installationId, runId, assignmentEpoch, controlVersion } = session;
    if (
      !installationId ||
      !runId ||
      !Number.isInteger(assignmentEpoch) ||
      !Number.isInteger(controlVersion)
    )
      throw new Error("Incomplete live run binding");
    return { installationId, runId, assignmentEpoch, controlVersion };
  }
  function firstAction(result, id) {
    const a = result.actions?.[0];
    if (
      !a ||
      result.actions.length !== 1 ||
      (a.actionId !== id &&
        !(
          a.permitted === false &&
          Array.isArray(a.conflictActionIds) &&
          a.conflictActionIds.includes(a.actionId)
        ))
    )
      throw new Error("Missing or unbound action result");
    return a;
  }
  const quote = (value) => "'" + String(value).replace(/'/g, "'\"'\"'") + "'";
  async function runLocalCommand(input) {
    let result = await tools.exec_command(input),
      output = result.output ?? "";
    while (result.session_id) {
      if (typeof tools.write_stdin !== "function") {
        const error = new Error(
          "Local operation still running; resume original session",
        );
        error.sessionId = result.session_id;
        throw error;
      }
      result = await tools.write_stdin({
        session_id: result.session_id,
        chars: "",
        yield_time_ms: 10000,
        max_output_tokens: input.max_output_tokens ?? 10000,
      });
      output += result.output ?? "";
    }
    return { ...result, output };
  }
  function redactJournal(value) {
    if (Array.isArray(value)) return value.map(redactJournal);
    if (value && typeof value === "object")
      return Object.fromEntries(
        Object.entries(value).map(([key, item]) => [
          key,
          /authorization|cookie|password|secret|access.?token|refresh.?token|api.?key/i.test(
            key,
          )
            ? "<REDACTED>"
            : redactJournal(item),
        ]),
      );
    if (typeof value === "string")
      return value
        .replace(/\bBearer\s+[^\s"']+/gi, "Bearer <REDACTED>")
        .replace(
          /(authorization|cookie|password|access_token|refresh_token|api_key)\s*[:=]\s*[^\r\n]+/gi,
          "$1: <REDACTED>",
        );
    return value;
  }
  function localError(code, message, result) {
    const details = redactJournal(result);
    const reason = String(details.output ?? "").trim();
    const error = new Error(
      message +
        " (exit " +
        String(result.exit_code) +
        ")" +
        (reason ? ": " + reason.slice(0, 2000) : ""),
    );
    return Object.assign(error, {
      code,
      exitCode: result.exit_code,
      toolResult: details,
    });
  }
  async function prepareWorkspace(input) {
    if (!options.localScript || typeof tools.exec_command !== "function")
      throw new Error("Local helper unavailable");
    const result = await runLocalCommand({
      cmd:
        quote(pythonExecutable) +
        " " +
        quote(options.localScript) +
        " prepare-workspace --json " +
        quote(JSON.stringify(input)),
      max_output_tokens: 1500,
    });
    if (result.exit_code !== 0)
      throw localError(
        "WORKSPACE_PREFLIGHT_FAILED",
        "Workspace preflight failed",
        result,
      );
    return JSON.parse(result.output);
  }
  async function saveLocal(path, value) {
    if (!options.localScript || typeof tools.exec_command !== "function")
      throw new Error("Local helper unavailable");
    const text = JSON.stringify(value),
      checksum = sha256(utf8(text));
    const uploadId =
      "state-" +
      Date.now().toString(36) +
      "-" +
      Math.random().toString(36).slice(2, 12);
    let offset = 0;
    for (let start = 0; start < text.length;) {
      let end = Math.min(start + 24000, text.length);
      if (
        end < text.length &&
        text.charCodeAt(end - 1) >= 0xd800 &&
        text.charCodeAt(end - 1) <= 0xdbff
      )
        end--;
      const part = text.slice(start, end),
        final = end === text.length;
      const input = {
        path,
        uploadId,
        offset,
        text: part,
        final,
        checksumSha256: checksum,
      };
      const result = await runLocalCommand({
        cmd:
          quote(pythonExecutable) +
          " " +
          quote(options.localScript) +
          " save-chunk --json " +
          quote(JSON.stringify(input)),
        max_output_tokens: 300,
      });
      if (result.exit_code !== 0)
        throw localError(
          "LOCAL_CHECKPOINT_PERSISTENCE_FAILED",
          "Local checkpoint persistence failed",
          result,
        );
      offset += utf8(part).length;
      start = end;
    }
    return { saved: true };
  }
  async function readHostDefinition(taskId) {
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(taskId))
      throw new Error("Unsafe native task identity");
    if (!options.localScript || typeof tools.exec_command !== "function")
      throw new Error(
        "unsupported: native TOML readback requires the local helper and exec tool",
      );
    const result = await runLocalCommand({
      cmd:
        quote(pythonExecutable) +
        " " +
        quote(options.localScript) +
        " host-read --json " +
        quote(JSON.stringify({ taskId })),
      max_output_tokens: 8000,
    });
    if (result.exit_code !== 0)
      throw Object.assign(new Error("Native definition readback failed"), {
        toolResult: redactJournal(result),
      });
    return JSON.parse(result.output);
  }
  const scheduledPreflight = "核验安装锁和依赖，加载锁定版本的 smedc-workflows 定时运行入口及 native adapter。";
  const scheduledMailPolicy = "自动任务禁用邮件，旧邮件动作只读核对中央历史。不检查或调用邮箱工具。按已保存的企微配置交接。";
  const legacyScheduledGoalStartup = [
    scheduledPreflight,
    "使用下方绑定的 workflowId，先调用 native.beginGoal({ workflowId, goalRequested: true })。本定时任务明确授权由该入口创建或复用持久 Goal。",
    "不要直接调用 create_goal。入口成功后再按定时运行流程核对中央运行并开始业务。",
    scheduledMailPolicy,
  ].join("\n") + "\n\n";
  const scheduledGoalStartup = [
    scheduledPreflight,
    "使用下方绑定的 workflowId，先调用 native.beginGoal({ workflowId, goalRequested: true })。本定时任务明确授权由该入口在提供独立 Goal 的宿主中创建或复用 Goal。",
    "不要直接调用 create_goal。返回 mode=current_chat 时在当前任务聊天继续，保存中央运行与本地执行检查点，不另建调度，也不声称已开启 Persistent。其他错误按实际原因处理。",
    "仅每日入库按 references/invocation.md 的每日定时逐轮追赶执行。重复调用 native.nextDailyRun，落盘 batch 和 session，先恢复未结束轮，再按中央计划核对昨日与历史缺日。仅当 session.yieldDaily 为 true 时用 native.deferStalledDaily 核对原动作并保留待核结果，不再派发旧轮。单日业务失败用 native.finishDailyRun 如实收尾，释放原锁后继续，直到 done 或全局阻塞。",
    scheduledMailPolicy,
  ].join("\n") + "\n\n";

  function scheduledPrompt(prompt) {
    if (prompt.startsWith(scheduledGoalStartup)) return prompt;
    if (prompt.startsWith(legacyScheduledGoalStartup))
      prompt = prompt.slice(legacyScheduledGoalStartup.length);
    return scheduledGoalStartup + prompt;
  }

  async function install(input, journal, save) {
    if (input.platform !== "macos" || input.timezone !== "Asia/Shanghai")
      throw new Error("unsupported: macOS and Asia/Shanghai required");
    if (
      !input.model ||
      !input.reasoningEffort ||
      !input.name ||
      !input.prompt ||
      !input.rrule ||
      !input.workflowId ||
      input.projectId === undefined
    )
      throw new Error(
        "needs_configuration: verify host task fields, model and effort",
      );
    if (input.projectId !== null) {
      const projects = await call(names.projects, {});
      const project = (projects.projects ?? projects).find?.(
        (p) => (p.projectId ?? p.id) === input.projectId,
      );
      if (!project || project.type === "remote" || project.kind === "remote")
        throw new Error(
          "needs_configuration: add/select a local project in Codex",
        );
    } else if (!input.workspaceVerified || !input.workspace)
      throw new Error(
        "needs_configuration: verify an isolated writable local workspace",
      );
    if (journal.workflowId && journal.workflowId !== input.workflowId)
      throw new Error("Installation journal belongs to another workflow");
    if (journal.createPending && !journal.taskId)
      throw new Error(
        "unknown: inspect host automations and bind the original task before retry",
      );
    const expected = {
      kind: "cron",
      destination: "local",
      executionEnvironment: "local",
      projectId: input.projectId,
      model: input.model,
      reasoningEffort: input.reasoningEffort,
      name: input.name,
      prompt: scheduledPrompt(input.prompt),
      rrule: input.rrule,
      notificationPolicy: "failed_runs_only",
      status: "PAUSED",
    };
    const alreadyInstalled = Boolean(journal.taskId);
    if (!journal.taskId) {
      Object.assign(journal, {
        workflowId: input.workflowId,
        createPending: true,
        createRequestedAt: now(),
      });
      await save(journal); // Durable intent BEFORE scheduler mutation; unknown never blindly retries.
      const created = await call(names.automation, {
        mode: "create",
        ...expected,
      });
      journal.taskId =
        created.id ?? created.automation?.id ?? created.automationId;
      if (!journal.taskId)
        throw new Error("unknown: host did not return task identity");
      await save(journal);
    }
    const viewed = await tools[names.automation]({
      mode: "view",
      id: journal.taskId,
    });
    if (viewed?.isError) throw new Error("Native view rejected task identity");
    let task = await readHostDefinition(journal.taskId);
    if (alreadyInstalled && input.update === true) {
      const effort = task.reasoningEffort ?? task.reasoning_effort;
      if (task.status !== "PAUSED")
        throw new Error(
          "Pause the current host before an explicit package update",
        );
      if (
        task.rrule !== expected.rrule ||
        task.model !== expected.model ||
        effort !== expected.reasoningEffort
      )
        throw new Error(
          "Read the current host schedule/model before maintenance; preserve its settings",
        );
      expected.name = task.name ?? expected.name;
      journal.updatePending = true;
      await save(journal);
      await call(names.automation, {
        mode: "update",
        id: journal.taskId,
        ...expected,
      });
      task = await readHostDefinition(journal.taskId);
    }
    if (input.projectId === null && task.target?.type !== "projectless")
      throw new Error("Host projectless target unverified");
    const val = (camel, snake) => task[camel] ?? task[snake];
    const expectedStatus =
      input.update === true
        ? "PAUSED"
        : journal.hostSnapshot?.state === "enabled"
          ? "ACTIVE"
          : "PAUSED";
    if (
      task.kind !== "cron" ||
      task.status !== expectedStatus ||
      task.rrule !== expected.rrule ||
      task.model !== expected.model ||
      task.prompt !== expected.prompt ||
      val("executionEnvironment", "execution_environment") !== "local" ||
      val("reasoningEffort", "reasoning_effort") !== expected.reasoningEffort ||
      (val("projectId", "project_id") &&
        val("projectId", "project_id") !== expected.projectId) ||
      val("notificationPolicy", "notification_policy") !== "failed_runs_only"
    )
      throw new Error(
        "Host readback differs; keep paused and compare exact fields",
      );
    journal.createPending = false;
    journal.updatePending = false;
    journal.hostSnapshot = {
      host: "codex",
      platform: "macos",
      taskId: journal.taskId,
      projectRef: input.projectId ?? "projectless",
      cron: task.rrule,
      timezone: input.timezone,
      model: task.model,
      reasoningEffort: expected.reasoningEffort,
      state: task.status === "ACTIVE" ? "enabled" : "paused",
      verifiedAt: now(),
    };
    await save(journal);
    return journal.hostSnapshot;
  }
  function requireHandoff(input, journal) {
    const handoff = input.handoff;
    if (
      !handoff ||
      !["legacy_paused", "old_device_retired", "no_legacy_tasks"].includes(
        handoff.kind,
      ) ||
      handoff.acknowledged !== true ||
      !/^[a-f0-9]{64}$/.test(handoff.proofHash) ||
      !Number.isFinite(Date.parse(handoff.confirmedAt))
    )
      throw new Error(
        "Assignment readiness requires explicit legacy-task handoff evidence",
      );
    if (
      journal.workflowId !== input.workflowId ||
      journal.createPending ||
      journal.updatePending ||
      !journal.hostSnapshot
    )
      throw new Error(
        "New host installation readback required before activation",
      );
  }
  async function setHostState(input, journal, state, save) {
    if (!["paused", "enabled"].includes(state))
      throw new Error("Unsupported host state");
    if (state === "enabled") {
      requireHandoff(input, journal);
      const current = await getWorkflow({
        enterpriseKey: input.enterpriseKey,
        workflowType: input.workflowType,
      });
      if (
        current.workflowId !== input.workflowId ||
        current.controlState !== "active" ||
        current.assignedInstallationId !== input.installationId
      )
        throw new Error(
          "Central assignment/control does not permit host activation",
        );
      const status = await mcp("get_workflow_status", {
        workflowId: input.workflowId,
        limit: 100,
      });
      const installation = status.installations.find(
        (i) => i.installationId === input.installationId,
      );
      if (installation?.state !== "enabled")
        throw new Error(
          "Installation must be ready/enabled centrally before host activation",
        );
    }
    const old = await readHostDefinition(journal.taskId);
    if (old.kind !== "cron" || old.execution_environment !== "local")
      throw new Error("Unsupported host task");
    await call(names.automation, {
      mode: "update",
      id: journal.taskId,
      kind: "cron",
      destination: "local",
      executionEnvironment: "local",
      name: old.name,
      prompt: old.prompt,
      rrule: old.rrule,
      model: old.model,
      reasoningEffort: old.reasoning_effort,
      projectId: old.target?.type === "projectless" ? null : input.projectId,
      notificationPolicy: "failed_runs_only",
      status: state === "enabled" ? "ACTIVE" : "PAUSED",
    });
    const actual = await readHostDefinition(journal.taskId);
    if (
      actual.status !== (state === "enabled" ? "ACTIVE" : "PAUSED") ||
      actual.rrule !== old.rrule ||
      actual.model !== old.model ||
      actual.reasoning_effort !== old.reasoning_effort ||
      actual.notification_policy !== "failed_runs_only"
    )
      throw new Error("Host state/schedule readback differs");
    journal.hostSnapshot = {
      ...journal.hostSnapshot,
      cron: actual.rrule,
      model: actual.model,
      reasoningEffort: actual.reasoning_effort ?? actual.reasoningEffort,
      state,
      verifiedAt: now(),
    };
    await save(journal);
    await mcp("manage_workflow_installation", {
      workflowId: input.workflowId,
      operation: {
        kind: "record_host",
        installationId: input.installationId,
        hostSnapshot: journal.hostSnapshot,
      },
    });
    return journal.hostSnapshot;
  }
  async function activate(input, journal, save) {
    requireHandoff(input, journal);
    const current = await getWorkflow({
      enterpriseKey: input.enterpriseKey,
      workflowType: input.workflowType,
    });
    if (
      current.workflowId !== input.workflowId ||
      current.controlState !== "active" ||
      current.assignedInstallationId !== input.installationId
    )
      throw new Error(
        "Current assignment and control permission required before activation",
      );
    const actual = await readHostDefinition(journal.taskId);
    if (
      actual.status !== "PAUSED" ||
      actual.id !== journal.hostSnapshot.taskId ||
      actual.kind !== "cron" ||
      (actual.execution_environment ?? actual.executionEnvironment) !== "local"
    )
      throw new Error(
        "Actual PAUSED host readback required before any central activation",
      );
    journal.hostSnapshot = {
      ...journal.hostSnapshot,
      cron: actual.rrule,
      model: actual.model,
      reasoningEffort: actual.reasoning_effort ?? actual.reasoningEffort,
      state: "paused",
      verifiedAt: now(),
    };
    await mcp("manage_workflow_installation", {
      workflowId: input.workflowId,
      operation: {
        kind: "record_host",
        installationId: input.installationId,
        hostSnapshot: journal.hostSnapshot,
      },
    });
    await save(journal);
    const checked = await ensureReadiness(input, requiredChecks(input.workflowType), actual);
    await mcp("manage_workflow_installation", {
      workflowId: input.workflowId,
      operation: {
        kind: "set_state",
        installationId: input.installationId,
        expectedVersion: checked.version,
        state: "enabled",
        reason: "Explicit handoff confirmed after actual paused-host readback",
      },
    });
    journal.handoff = input.handoff;
    await save(journal);
    return setHostState(input, journal, "enabled", save);
  }
  function compatible(data) {
    const c = data.capability;
    if (
      c?.id !== "enterprise-workflows-v1" ||
      !versionAtLeast(c.version, "1.2.0") ||
      c.configurationSchemaVersion !== 1 ||
      !versionAtLeast(c.minimumLauncherVersion, "0.29.0")
    )
      throw new Error(
        "WORKFLOW_VERSION_INCOMPATIBLE: 升级企业智脑 launcher 和工作流包，并核对服务能力版本",
      );
    return data;
  }
  async function getWorkflow(selector) {
    return compatible(
      await mcp("query_enterprise_workflows", {
        query: { ...selector, mode: "detail" },
      }),
    );
  }
  function requiredChecks(workflowType) {
    const required = [
      "configuration", "permissions", "workspace", "dependencies",
      "host_schedule", "host_timezone", "host_model",
    ];
    if (workflowType === "meituan-review-operations") required.push("meituan_reviews");
    else if (workflowType === "meituan-daily-ingestion") required.push("download", "meituan_erp");
    else if (workflowType === "weekly-business-report") required.push("download");
    else throw new Error("Unknown workflow type");
    return required;
  }
  async function ensureRunReadiness(input) {
    if (!input.packageVersion) throw new Error("Readiness package binding required");
    await ensureReadiness(input, requiredChecks(input.workflowType));
  }
  // Browser checks can outlive the assignment or the local task they measured.
  async function verifyActivationBinding(status, installation, host) {
    const latest = await mcp("get_workflow_status", { workflowId: status.workflowId, limit: 1 });
    const row = latest.installations?.find((item) => item.installationId === installation.installationId);
    const actual = await readHostDefinition(host.id);
    if (
      latest.workflowId !== status.workflowId || latest.workflowType !== status.workflowType ||
      latest.assignedInstallationId !== status.assignedInstallationId || latest.controlState !== "active" ||
      latest.assignmentEpoch !== status.assignmentEpoch || latest.controlVersion !== status.controlVersion ||
      latest.version !== status.version || latest.integration?.version !== status.integration?.version ||
      !row || row.version !== installation.version || row.state !== installation.state ||
      actual.status !== "PAUSED" || actual.id !== host.id || actual.updated_at !== host.updated_at ||
      actual.rrule !== host.rrule || actual.prompt !== host.prompt
    ) throw new Error("Activation binding changed during readiness checks");
  }
  function currentChecks(checks = []) {
    return checks.filter(({ capability }) => !["email_identity", "sent_mail_lookup"].includes(capability));
  }
  async function ensureReadiness(input, required, pausedHost) {
    const { workflowId, installationId, workflowType, refreshChecks } = input;
    const status = await mcp("get_workflow_status", { workflowId, limit: 1 });
    if (
      status.workflowId !== workflowId ||
      status.workflowType !== workflowType ||
      status.assignedInstallationId !== installationId ||
      status.controlState !== "active"
    )
      throw new Error("Readiness workflow binding mismatch");
    const installation = status.installations?.find(
      (item) => item.installationId === installationId,
    );
    if (pausedHost) {
      if (
        !["pending", "paused", "enabled"].includes(installation?.state) ||
        installation.hostSnapshot?.state !== "paused" ||
        installation.hostSnapshot.taskId !== pausedHost.id
      ) throw new Error("Activation requires the registered paused host");
    } else if (installation?.state !== "enabled" || !installation.hostSnapshot) {
      throw new Error("Enabled installation with recorded host required");
    }
    const packageVersion = input.packageVersion ?? (pausedHost && installation.workflowPackageVersion);
    const minimumLauncher =
      versionAtLeast(packageVersion, attendancePackageVersion) ? attendanceLauncherVersion :
      versionAtLeast(packageVersion, notificationPackageVersion) ? notificationLauncherVersion :
      versionAtLeast(packageVersion, serverWecomPackageVersion) ? serverWecomLauncherVersion :
      versionAtLeast(packageVersion, menuPackageVersion) ? menuLauncherVersion : null;
    if (minimumLauncher && input.minimumLauncherVersion && !versionAtLeast(installation.launcherVersion, input.minimumLauncherVersion))
      throw new Error("WORKFLOW_VERSION_INCOMPATIBLE: launcher below advertised service minimum");
    if (minimumLauncher && !versionAtLeast(installation.launcherVersion, minimumLauncher))
      throw new Error(
        "WORKFLOW_VERSION_INCOMPATIBLE: launcher " + minimumLauncher + " or later required",
      );
    if (packageVersion && installation.workflowPackageVersion !== packageVersion)
      throw new Error("Readiness package binding mismatch");

    const observedAt = Date.parse(status.observedAt);
    if (!Number.isFinite(observedAt)) throw new Error("Central readiness clock unavailable");
    const prior = new Map(
      currentChecks(installation.readinessChecks).map((check) => [check.capability, check]),
    );
    const recent = (check, at) => {
      const checkedAt = Date.parse(check?.checkedAt);
      return checkedAt > at - 86400000 && checkedAt <= at + 60000;
    };
    function isReplacement(check) {
      const previous = Date.parse(prior.get(check?.capability)?.checkedAt);
      // A bad future timestamp must not prevent a correctly dated replacement.
      return requiredRefresh.includes(check?.capability) &&
        recent(check, Date.now()) &&
        (!Number.isFinite(previous) || previous > observedAt + 60000 || Date.parse(check.checkedAt) > previous);
    }
    const requiredRefresh = required.filter((name) => {
      const check = prior.get(name);
      return check?.status !== "ready" || !recent(check, observedAt);
    });
    if (!requiredRefresh.length && !pausedHost) return false;

    function needsRefresh(capabilities) {
      const error = new Error("WORKFLOW_READINESS_REFRESH_REQUIRED: " + capabilities.join(", "));
      error.code = "WORKFLOW_READINESS_REFRESH_REQUIRED";
      error.capabilities = capabilities;
      return error;
    }
    if (requiredRefresh.length) {
      if (typeof refreshChecks !== "function") throw needsRefresh(requiredRefresh);
      const refreshed = await refreshChecks([...requiredRefresh]);
      if (
        !Array.isArray(refreshed) ||
        refreshed.length !== requiredRefresh.length ||
        !refreshed.every(isReplacement) ||
        new Set(refreshed.map((check) => check.capability)).size !== refreshed.length
      )
        throw new Error("Expected fresh results for each requested readiness check");

      for (const check of refreshed) prior.set(check.capability, check);
      if (pausedHost) await verifyActivationBinding(status, installation, pausedHost);
    }
    if (pausedHost) {
      prior.set("assignment", {
        capability: "assignment", status: "ready", nextStep: "", checkedAt: now(),
      });
    }
    const checks = [...prior.values()];
    const recordChecks = (firstRunVerification) =>
      mcp("manage_workflow_installation", {
        workflowId,
        operation: {
          kind: "record_checks",
          installationId,
          ...(lecaiAware() && workflowType === "meituan-daily-ingestion"
            ? { expectedVersion: installation.version } : {}),
          checks,
          firstRunVerification,
        },
      });
    let saved;
    try {
      saved = await recordChecks(pausedHost ? "not_run" : installation.firstRunVerification);
    } catch (error) {
      if (
        pausedHost || installation.firstRunVerification !== "verified" ||
        (error.code !== "WORKFLOW_SOURCE_UNAVAILABLE" &&
          error.code !== "WORKFLOW_VERSION_CONFLICT")
      )
        throw error;
      if (!(await canResetVerification(status, installation, error.code))) throw error;
      saved = await recordChecks("not_run");
    }
    if (saved.installationId !== installationId || (pausedHost && !Number.isInteger(saved.version)))
      throw new Error("Readiness record acknowledgement mismatch");
    const savedChecks = new Map(
      (saved.readinessChecks ?? []).map((check) => [check.capability, check]),
    );
    const expected = pausedHost ? [...required, "assignment"] : required;
    const unavailable = expected.filter((name) => {
      const check = savedChecks.get(name);
      return check?.status !== "ready" || !recent(check, Date.now());
    });
    if (unavailable.length) throw needsRefresh(unavailable);
    return saved;
  }
  // Legacy services return SOURCE_UNAVAILABLE for a verified flag left over from
  // an earlier version. Never infer missing evidence from just the latest run.
  async function canResetVerification(status, installation, code) {
    const { workflowId, version, controlVersion, assignmentEpoch, integration } = status;
    const { installationId, workflowPackageVersion } = installation;
    if (![version, integration?.version, controlVersion, assignmentEpoch, installation.version]
      .every(Number.isInteger)) return false;

    let cursor;
    const seen = new Set();
    for (;;) {
      const page = await mcp("get_workflow_status", {
        workflowId, limit: 100, ...(cursor ? { cursor } : {}),
      });
      const current = page.installations?.find((row) => row.installationId === installationId);
      if (
        page.workflowId !== workflowId || page.workflowType !== status.workflowType ||
        page.version !== version || page.integration?.version !== integration.version ||
        page.controlVersion !== controlVersion || page.assignmentEpoch !== assignmentEpoch ||
        page.controlState !== "active" || page.assignedInstallationId !== installationId ||
        current?.state !== "enabled" || current.version !== installation.version ||
        !current.hostSnapshot || current.launcherVersion !== installation.launcherVersion ||
        current.workflowPackageVersion !== workflowPackageVersion ||
        !["verified", "not_run"].includes(current.firstRunVerification) ||
        (code === "WORKFLOW_VERSION_CONFLICT" && current.firstRunVerification !== "not_run") ||
        !Array.isArray(page.runs)
      ) return false;
      for (const run of page.runs) {
        if (
          run.status === "succeeded" && run.finishedAt && run.installationId === installationId &&
          (run.configurationVersion ?? run.snapshot?.configurationVersion) === version &&
          (run.integrationVersion ?? run.snapshot?.integrationVersion) === integration.version &&
          (run.workflowPackageVersion ?? run.snapshot?.workflowPackageVersion) === workflowPackageVersion
        ) return false;
      }
      cursor = page.nextCursor;
      if (cursor === null) return true;
      if (typeof cursor !== "string" || !cursor || seen.has(cursor)) return false;
      seen.add(cursor);
    }
  }
  async function openRun(input) {
    const current = await getWorkflow({
      enterpriseKey: input.enterpriseKey,
      workflowType: input.workflowType,
    });
    if (
      current.controlState !== "active" ||
      current.assignedInstallationId !== input.installationId
    )
      throw new Error("Workflow paused or assigned elsewhere");
    if (input.dailyBinding && canonical(input.dailyBinding) !== canonical(dailyBinding(current)))
      throw new Error("Daily workflow changed before start");
    if (
      input.resume?.workflowId &&
      input.resume.workflowId !== current.workflowId
    )
      throw new Error("Resume workflow binding mismatch");
    if (input.attendanceSource && (!sameAttendanceBinding(input.attendanceSource, current) ||
        !versionAtLeast(current.capability.version, "1.3.1")))
      throw new Error("Attendance retry scope changed before start");
    if (input.workflowType === "meituan-daily-ingestion" && !input.backfill &&
        versionAtLeast(input.packageVersion, "1.4.2") &&
        (current.configuration?.lecai?.stores?.length || input.resume?.lecaiWindow) &&
        (!current.capability.lecai || !versionAtLeast(current.capability.version, "1.3.2")))
      throw new Error("WORKFLOW_VERSION_INCOMPATIBLE: Lecai service 1.3.2 or later required");
    if (!input.resume && input.workflowType === "meituan-daily-ingestion" &&
        !input.backfill && current.configuration?.lecai?.stores?.length &&
        versionAtLeast(input.packageVersion, "1.4.1") &&
        (!current.capability.lecai || !versionAtLeast(current.capability.version, "1.3.1")))
      throw new Error("WORKFLOW_VERSION_INCOMPATIBLE: Lecai service 1.3.1 or later required");
    if (!input.resume) await ensureRunReadiness({
      ...input, workflowId: current.workflowId, minimumLauncherVersion: current.capability.minimumLauncherVersion,
    });
    const operation = input.resume
      ? {
          kind: "resume",
          runId: input.resume.runId,
          installationId: input.installationId,
          assignmentEpoch: current.assignmentEpoch,
          controlVersion: current.controlVersion,
        }
      : {
          kind: "start",
          installationId: input.installationId,
          assignmentEpoch: current.assignmentEpoch,
          expectedConfigurationVersion: current.version,
          expectedIntegrationVersion: current.integration.version,
          expectedControlVersion: current.controlVersion,
          workflowPackageVersion: input.packageVersion,
          window: input.window,
          mode: input.backfill ? "backfill" : "scheduled",
          ...(input.backfill
            ? { backfillConfirmationDigest: input.backfill.confirmationDigest }
            : {}),
        };
    const run = await completeSummary(await mcp("manage_workflow_run", {
      workflowId: current.workflowId,
      operation,
    }));
    if (
      !run.snapshot ||
      run.snapshot.workflowType !== input.workflowType ||
      !run.runId ||
      (input.dailyBinding && (run.workflowId !== current.workflowId ||
          run.installationId !== input.installationId || run.assignmentEpoch !== current.assignmentEpoch ||
          run.controlVersion !== current.controlVersion || run.finishedAt)) ||
      (input.resume && run.runId !== input.resume.runId)
    )
      throw new Error("Run snapshot unavailable");
    return {
      ...run,
      workflowId: current.workflowId,
      enterpriseKey: input.enterpriseKey,
      ...(run.snapshot.lecaiWindow ? {
        lecaiAvailable: lecaiAware() && current.capability.lecai === true && versionAtLeast(current.capability.version, "1.3.0")
          && versionAtLeast(input.packageVersion, attendancePackageVersion) &&
          typeof tools.mcp__smedc__manage_workforce === "function",
      } : {}),
      installationId: input.installationId,
      ...(input.packageVersion ? { installedPackageVersion: input.packageVersion } : {}),
      assignmentEpoch: current.assignmentEpoch,
      controlVersion: current.controlVersion,
    };
  }
  function attendancePartial(summary) {
    const issue = summary?.unresolved?.[0];
    return summary?.status === "partial" && summary.phase === "finished" &&
      summary.cleanup === "retained" && summary.unresolved?.length === 1 &&
      summary.observations?.every((item) => ["confirmed", "observed_zero"].includes(item.status)) &&
      issue?.code === "WORKFLOW_SOURCE_UNAVAILABLE" && !issue.actionId &&
      (issue.nextStep?.startsWith("[attendance:not_closed] ") ||
        issue.nextStep?.startsWith("[attendance:review] ") ||
        issue.nextStep?.startsWith("[attendance:file] "));
  }
  async function verifyClosureActions(session) {
    const actions = await recoverActions(session, async () => {});
    if (actions.unresolved || actions.failed)
      throw new Error("Reconcile outstanding actions before deferring attendance");
  }
  function sameAttendanceBinding(source, current) {
    return source.workflowId === current.workflowId && source.installationId === current.assignedInstallationId &&
      source.assignmentEpoch === current.assignmentEpoch && source.snapshot.configurationVersion === current.version &&
      source.snapshot.integrationVersion === current.integration?.version &&
      canonical(source.snapshot.configuration.lecai) === canonical(current.configuration?.lecai);
  }
  async function retryAttendance(input, current, source, running, expectedWindow) {
    if (input.workflowType !== "meituan-daily-ingestion" || input.backfill || !lecaiAware() ||
        !versionAtLeast(input.packageVersion, "1.4.1") || !versionAtLeast(current.capability.version, "1.3.1") ||
        current.capability.lecai !== true || typeof tools.mcp__smedc__manage_workforce !== "function" ||
        !source?.finishedAt || source.id !== input.retryAttendanceRunId || source.mode !== "scheduled" ||
        source.status !== "partial" || !source.snapshot.lecaiWindow || !source.snapshot.configuration?.lecai?.stores?.length ||
        !sameAttendanceBinding(source, current) || canonical(input.window) !== canonical(source.snapshot.window) ||
        (!running && canonical(input.window) !== canonical(expectedWindow)) ||
        (input.resume && input.resume.runId !== running?.id) ||
        (running && (input.resume?.runId !== running.id || running.mode !== "scheduled" || !sameAttendanceBinding(running, current) ||
          canonical(running.snapshot.window) !== canonical(input.window) ||
          running.workflowPackageVersion !== input.packageVersion || running.userAccountId !== source.userAccountId)))
      throw new Error("Attendance retry requires the same assigned daily window and latest closed partial");
    const summary = await attendanceEvidence(input, current, source, running, true);
    const session = await openRun({...input, attendanceSource: source,
      ...(running ? {resume: {workflowId: input.workflowId, runId: running.id}} : {})});
    return withAttendanceEvidence(session, source, summary);
  }
  async function attendanceEvidence(input, current, source, running, required) {
    const original = await readSummary(source);
    if (!required && !attendancePartial(original.summary)) return;
    if (original.id !== source.id || original.userAccountId !== source.userAccountId ||
        original.finishedAt !== source.finishedAt || !sameAttendanceBinding(original, current))
      throw new Error("Attendance source changed while reading the original run");
    const {summary} = original;
    const fileRetry = versionAtLeast(input.packageVersion, "1.4.2") &&
      versionAtLeast(current.capability.version, "1.3.2") &&
      summary?.unresolved?.[0]?.nextStep?.startsWith("[attendance:file] ");
    if (!attendancePartial(summary) || !(fileRetry || summary.unresolved[0].nextStep.startsWith("[attendance:not_closed] ")) ||
        !summary.observations.length)
      throw new Error("Only a finished attendance deferral can be retried");
    const inventory = await recoverActions({workflowId: input.workflowId, runId: source.id}, async page => {
      if (page.actions.some(a => !a.identity?.kind || a.identity.kind === "attendance"))
        throw new Error("Reconcile prior attendance before retrying");
    });
    if (inventory.failed || inventory.unresolved)
      throw new Error("Reconcile outstanding actions before retrying attendance");
    if (running) await recoverActions({workflowId: input.workflowId, runId: running.id ?? running.runId}, async page => {
      if (page.actions.some(a => a.identity?.kind !== "attendance"))
        throw new Error("Cannot repurpose an unfinished daily run");
    });
    return summary;
  }
  function withAttendanceEvidence(session, source, summary) {
    if ((!session.lecaiAvailable && !session.yieldDaily) ||
        (session.snapshot.attendanceRetrySourceRunId !== undefined &&
          session.snapshot.attendanceRetrySourceRunId !== source.id) ||
        session.runId === source.id || session.userAccountId !== source.userAccountId ||
        canonical(session.snapshot.lecaiWindow) !== canonical(source.snapshot.lecaiWindow) ||
        canonical(session.snapshot.configuration) !== canonical(source.snapshot.configuration) ||
        canonical(session.snapshot.window) !== canonical(source.snapshot.window))
      throw new Error("Reconcile the new lease: attendance retry binding changed");
    return {...session, attendanceRetry: {sourceRunId: source.id, observations: summary.observations,
      observationsHash: summaryDigest(summary.observations)}};
  }
  async function restoreAttendance(session, input, current, source) {
    const marker = session.snapshot.attendanceRetrySourceRunId;
    // Before the marker was persisted, only a matching attendance deferral
    // followed by a run with no business actions can be a retry.
    if (marker && session.yieldDaily === true) return session;
    if (!source?.finishedAt || source.status !== "partial" || source.mode !== "scheduled" ||
        !source.snapshot?.lecaiWindow || !source.snapshot.configuration?.lecai?.stores?.length ||
        !sameAttendanceBinding(source, current) || !sameAttendanceBinding(session, current) ||
        source.userAccountId !== session.userAccountId ||
        canonical(source.snapshot.window) !== canonical(session.snapshot.window)) {
      if (marker !== undefined) throw new Error("Missing original attendance retry evidence");
      return session;
    }
    const summary = await attendanceEvidence(input, current, source, session, marker !== undefined);
    return summary ? withAttendanceEvidence(session, source, summary) : session;
  }
  function dailyBinding(status) {
    return { workflowId: status.workflowId, workflowType: status.workflowType,
      installationId: status.assignedInstallationId, assignmentEpoch: status.assignmentEpoch,
      controlVersion: status.controlVersion, controlState: status.controlState,
      version: status.version, integrationVersion: status.integration?.version };
  }
  function validDay(day) {
    return /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day)) &&
      new Date(day).toISOString().slice(0, 10) === day;
  }
  // The checkpoint may exclude dates. Only a fresh first page can authorize a new date.
  function selectDailyWindow(input, current, page, batch) {
    const binding = dailyBinding(current);
    const target = page.expectedWindow?.endDate;
    if (canonical(binding) !== canonical(dailyBinding(page)) ||
        current.workflowType !== input.workflowType ||
        !validDay(target) || page.expectedWindow.startDate !== target ||
        (batch.binding && canonical(batch.binding) !== canonical(binding)))
      throw new Error("Daily workflow or expected window changed");
    batch.binding = binding;
    batch.targetDate ??= target;
    if (!validDay(batch.targetDate) || !Array.isArray(batch.attempted))
      throw new Error("Invalid daily invocation checkpoint");
    if (batch.targetDate !== target) {
      batch.windowChanged = true;
      return; // Finish an open lease, never chase midnight.
    }
    const plan = versionAtLeast(current.capability.version, "1.4.0") ? page.dailyCatchUp : undefined;
    if (plan !== undefined && (plan?.targetDate !== target ||
        !Array.isArray(plan.dates) || !Array.isArray(plan.deferredDates) ||
        [...plan.dates, ...plan.deferredDates].some(day => !validDay(day) || day >= target) ||
        (plan.prioritizeTarget !== undefined && typeof plan.prioritizeTarget !== "boolean") ||
        (plan.targetRunId !== undefined && (typeof plan.targetRunId !== "string" || !plan.targetRunId)) ||
        plan.dates.some((day, i) => i && day <= plan.dates[i - 1])))
      throw new Error("Invalid central daily catch-up plan");
    batch.deferredDates = plan?.deferredDates ?? [];
    const dates = plan?.dates ?? [];
    batch.remainingDates = (plan?.prioritizeTarget ? [target, ...dates] : [...dates, target])
      .filter(d => !batch.attempted.includes(d));
    const day = batch.remainingDates[0];
    if (day) return { startDate: day, endDate: day };
  }
  // One lease at a time. Persist batch before any source work. Re-enter only after
  // releasing the previous local lock, or to resume its exact unfinished run.
  async function nextDailyRun(input, previous) {
    if (input.workflowType !== "meituan-daily-ingestion" || input.backfill ||
        input.retryAttendanceRunId || !lecaiAware() ||
        !/^1\./.test(input.packageVersion) || !versionAtLeast(input.packageVersion, "1.5.0"))
      throw new Error("Scheduled daily invocation with a verified compatible launcher required");
    const batch = previous ? { ...previous } : { attempted: [] };
    const session = await recoverSelectedRun(input, batch);
    if (!session) return { batch, done: true, deferredDates: batch.deferredDates,
      ...(batch.windowChanged ? { windowChanged: true, remainingDates: batch.remainingDates ??
        (batch.attempted.includes(batch.targetDate) ? [] : [batch.targetDate]) } : {}) };
    const day = session.snapshot.window.endDate;
    batch.attempted = [...new Set([...batch.attempted, day])];
    batch.remainingDates = batch.remainingDates?.filter(d => d !== day);
    batch.previousRunId = session.runId;
    return { batch, session, done: false, deferredDates: batch.deferredDates };
  }
  // History is paged by random run ID, not time. Match the service's
  // startedAt / id ordering for attendance retry source selection.
  function newerDailyRun(run, previous) {
    if (!previous) return true;
    const time = Date.parse(run.startedAt);
    const prior = Date.parse(previous.startedAt);
    return time > prior || (time === prior && run.id > previous.id);
  }
  // A missing local checkpoint is not evidence that the central run is new.
  async function recoverRun(input) {
    return recoverSelectedRun(input);
  }
  async function recoverSelectedRun(input, batch) {
    const current = await getWorkflow({
      enterpriseKey: input.enterpriseKey,
      workflowType: input.workflowType,
    });
    if (current.workflowId !== input.workflowId)
      throw new Error("Workflow binding mismatch");
    if (
      current.controlState !== "active" ||
      current.assignedInstallationId !== input.installationId
    )
      throw new Error("Workflow paused or assigned elsewhere");
    const unfinished = [],
      seen = new Set();
    let cursor, latestForWindow, expectedWindow, previousRun, targetRunId, targetRun;
    const daily = input.workflowType === "meituan-daily-ingestion" && !input.backfill;
    const closedWindows = new Map();
    do {
      const page = await mcp("get_workflow_status", {
        workflowId: input.workflowId,
        limit: 100,
        ...(cursor ? { cursor } : {}),
      });
      if (page.workflowId !== input.workflowId)
        throw new Error("Status workflow binding mismatch");
      expectedWindow ??= page.expectedWindow;
      if (!cursor && daily && versionAtLeast(current.capability.version, "1.4.0"))
        targetRunId = page.dailyCatchUp?.targetRunId;
      if (batch && !cursor)
        input = { ...input, window: selectDailyWindow(input, current, page, batch),
          dailyBinding: batch.binding };
      if (batch && (!Array.isArray(page.runs) || (page.nextCursor !== null &&
          (typeof page.nextCursor !== "string" || !page.nextCursor))))
        throw new Error("Incomplete daily history");
      for (const run of page.runs ?? []) {
        if (batch?.previousRunId && run.id === batch.previousRunId) previousRun = run;
        if (daily && run.finishedAt && run.mode === "scheduled") {
          if (run.id === targetRunId) targetRun = run;
          const key = canonical(run.snapshot?.window);
          if (newerDailyRun(run, closedWindows.get(key))) closedWindows.set(key, run);
        }
        if (!run.finishedAt) unfinished.push(run);
        if (
          (!latestForWindow || (daily && newerDailyRun(run, latestForWindow))) &&
          input.window &&
          run.mode !== "backfill" && !run.snapshot?.refreshId &&
          run.snapshot?.workflowType === input.workflowType &&
          run.snapshot.window.startDate === input.window.startDate &&
          run.snapshot.window.endDate === input.window.endDate &&
          // A new configuration cannot transfer an already handed-off week back to the host.
          ((input.workflowType === weeklyType && ownsWeeklyDelivery(run.wecomHandoff)) ||
            (Number.isInteger(current.version) &&
              Number.isInteger(current.integration?.version) &&
              run.snapshot.configurationVersion === current.version &&
              run.snapshot.integrationVersion === current.integration.version))
        )
          latestForWindow = run;
      }
      cursor = page.nextCursor;
      if (cursor && seen.has(cursor))
        throw new Error("Run pagination did not advance");
      if (cursor) seen.add(cursor);
    } while (cursor);
    if (unfinished.length > 1)
      throw new Error("Multiple unfinished runs require reconciliation");
    const run = unfinished[0];
    if (batch) {
      if (batch.previousRunId && (!previousRun ||
          (!previousRun.finishedAt && previousRun.id !== run?.id)))
        throw new Error("Reconcile the previous daily run before advancing");
      if (run && (run.mode !== "scheduled" || run.installationId !== input.installationId ||
          run.assignmentEpoch !== current.assignmentEpoch || run.snapshot?.workflowType !== input.workflowType ||
          !validDay(run.snapshot.window?.endDate) || run.snapshot.window.startDate !== run.snapshot.window.endDate))
        throw new Error("Reconcile the unfinished daily run binding");
      if (!run && !input.window) return;
    }
    if (input.retryAttendanceRunId !== undefined)
      return retryAttendance(input, current, closedWindows.get(canonical(input.window)), run, expectedWindow);
    // A prior success can still have holes. Only the server chooses the
    // remaining scopes of historical dates, including formerly successful ones.
    if (!run && daily && !expectedWindow && latestForWindow?.finishedAt &&
        latestForWindow.status === "partial" && latestForWindow.snapshot.lecaiWindow) {
      const { summary } = await completeSummary(latestForWindow);
      if (attendancePartial(summary)) {
        await verifyClosureActions({ workflowId: input.workflowId, runId: latestForWindow.id });
        return { alreadyCompleted: true, workflowId: input.workflowId, runId: latestForWindow.id,
          snapshot: latestForWindow.snapshot, status: latestForWindow.status, summary, finishedAt: latestForWindow.finishedAt };
      }
    }
    if (!run && daily && input.window && canonical(input.window) === canonical(expectedWindow)) {
      const row = targetRunId !== undefined ? targetRun : latestForWindow;
      if (targetRunId !== undefined && (!row || canonical(row.snapshot?.window) !== canonical(expectedWindow) ||
          row.snapshot.workflowType !== input.workflowType || row.workflowId !== input.workflowId))
        throw new Error("Reconcile the central target run before reopening yesterday");
      if (row?.finishedAt) {
        const { summary } = await completeSummary(row);
        return { alreadyCompleted: true, workflowId: input.workflowId, runId: row.id,
          snapshot: row.snapshot, status: row.status, summary, finishedAt: row.finishedAt };
      }
    }
    if (
      !run &&
      !input.backfill &&
      (input.workflowType === weeklyType || (daily && !batch)) &&
      latestForWindow?.status === "succeeded" &&
      latestForWindow.finishedAt
    )
      return {
        alreadyCompleted: true,
        workflowId: input.workflowId,
        runId: latestForWindow.id,
        snapshot: latestForWindow.snapshot,
        summary: (await completeSummary(latestForWindow)).summary,
        finishedAt: latestForWindow.finishedAt,
        ...(latestForWindow.wecomHandoff
          ? { wecomHandoff: latestForWindow.wecomHandoff }
          : {}),
      };
    // A finished server-WeCom run still owns delivery after the host has
    // released the lease. Reuse it instead of opening the same window again.
    if (
      !run &&
      !input.backfill &&
      input.workflowType === "weekly-business-report" &&
      latestForWindow?.finishedAt &&
      ownsWeeklyDelivery(latestForWindow.wecomHandoff)
    )
      return {
        alreadyCompleted: true,
        serverDeliveryPending: latestForWindow.wecomHandoff.state !== "confirmed",
        workflowId: input.workflowId,
        runId: latestForWindow.id,
        snapshot: latestForWindow.snapshot,
        summary: latestForWindow.summary,
        finishedAt: latestForWindow.finishedAt,
        wecomHandoff: latestForWindow.wecomHandoff,
      };
    if (input.resume?.runId && run?.id !== input.resume.runId)
      throw new Error("Local run differs from current central unfinished run");
    const pinnedVersion =
      run?.workflowPackageVersion ?? run?.snapshot?.workflowPackageVersion;
    // A pre-cutover snapshot can resume after the compatible installation is upgraded.
    const upgradingLegacyRun =
      versionAtLeast(input.packageVersion, menuPackageVersion) &&
      versionAtLeast(pinnedVersion, "1.0.0") &&
      versionAtLeast(input.packageVersion, pinnedVersion) &&
      !versionAtLeast(pinnedVersion, attendancePackageVersion);
    const resumeLecai = pinnedVersion === "1.4.1" && input.packageVersion === "1.4.2" &&
      run.snapshot?.workflowPackageVersion === pinnedVersion && run.mode === "scheduled" &&
      run.installationId === input.installationId && run.snapshot.lecaiWindow &&
      input.workflowType === "meituan-daily-ingestion" && !input.backfill &&
      current.capability?.lecai && versionAtLeast(current.capability.version, "1.3.2");
    const resumeDaily = versionAtLeast(pinnedVersion, "1.4.2") &&
      /^1\./.test(input.packageVersion) && versionAtLeast(input.packageVersion, "1.5.0") &&
      versionAtLeast(input.packageVersion, pinnedVersion) &&
      versionAtLeast(current.capability.version, "1.4.0") && lecaiAware() &&
      input.workflowType === "meituan-daily-ingestion" && !input.backfill &&
      run.mode === "scheduled" && run.installationId === input.installationId &&
      run.assignmentEpoch === current.assignmentEpoch && run.snapshot?.workflowPackageVersion === pinnedVersion;
    if (run && pinnedVersion && input.packageVersion !== pinnedVersion &&
        !upgradingLegacyRun && !resumeLecai && !resumeDaily)
      throw new Error(
        "Resume requires original package version " + pinnedVersion,
      );
    // The service revalidates readiness on a cross-version resume too.
    // The original checks can be stale after a multi-day interruption.
    if (resumeDaily && pinnedVersion !== input.packageVersion)
      await ensureRunReadiness({ ...input, minimumLauncherVersion: current.capability.minimumLauncherVersion });
    const session = await openRun({
      ...input,
      ...(run
        ? { resume: { workflowId: input.workflowId, runId: run.id } }
        : {}),
    });
    if ((resumeDaily || (batch && run)) && canonical(run.snapshot) !== canonical(session.snapshot))
      throw new Error("Reconcile the original daily snapshot before continuing");
    if (batch && !run && (session.mode !== "scheduled" ||
        canonical(session.snapshot.window) !== canonical(input.window) ||
        (input.window.endDate === batch.targetDate ? session.snapshot.catchUp !== undefined :
          (session.snapshot.catchUp?.targetDate !== batch.targetDate ||
            !session.snapshot.catchUp.remaining?.length || session.snapshot.weekStart ||
            session.snapshot.refreshId || session.snapshot.lecaiWindow))))
      throw new Error("Reconcile the new daily snapshot before continuing");
    if (resumeLecai && canonical(run.snapshot) !== canonical(session.snapshot))
      throw new Error("Reconcile the original LeCai snapshot before continuing");
    if (daily && session.mode === "scheduled" && (session.snapshot.attendanceRetrySourceRunId !== undefined ||
        (run && session.snapshot.lecaiWindow && versionAtLeast(pinnedVersion, "1.4.1")))) {
      const source = closedWindows.get(canonical(session.snapshot.window));
      const restored = await restoreAttendance(session, input, current, source);
      if (!session.yieldDaily && input.resume?.attendanceRetry && restored.attendanceRetry?.sourceRunId !== input.resume.attendanceRetry.sourceRunId)
        throw new Error("Local attendance source differs from the original run");
      return restored;
    }
    // The resume response contains the immutable snapshot but not the delivery plan.
    // A missing local checkpoint must not turn an accepted report into new work.
    if (input.workflowType === weeklyType && ownsWeeklyDelivery(run?.wecomHandoff))
      return {
        ...session,
        wecomHandoff: run.wecomHandoff,
        weeklyArtifactHash: run.wecomHandoff.artifactHash,
        serverDeliveryPending: run.wecomHandoff.state !== "confirmed",
      };
    return session;
  }
  function goalMarker(input) {
    // A scheduled prompt or the user must explicitly authorize the Goal lifecycle.
    if (input.goalRequested !== true)
      throw new Error("Explicit Goal authorization required");
    if (typeof input.workflowId !== "string" ||
        !/^[A-Za-z0-9_-]{1,64}$/.test(input.workflowId))
      throw new Error("Stable workflow ID required");
    return "SMEDC workflow " + input.workflowId + ":";
  }
  function goalTool(name) {
    return ["goals__" + name, name].find((candidate) =>
      typeof tools[candidate] === "function");
  }
  async function callGoal(tool, input) {
    if (!tool) throw new Error("Incomplete native Goal tool capability");
    const result = await call(tool, input);
    if (!Object.hasOwn(result, "goal") ||
        (result.goal !== null &&
          (typeof result.goal?.objective !== "string" ||
            typeof result.goal?.status !== "string")))
      throw new Error("Invalid native Goal response");
    return result;
  }
  function requireGoalOwner(goal, marker) {
    if (!goal?.objective.startsWith(marker))
      throw new Error("A different Goal owns this chat or the original Goal is missing");
  }
  async function beginGoal(input) {
    const marker = goalMarker(input);
    const get = goalTool("get_goal");
    const create = goalTool("create_goal");
    const update = goalTool("update_goal");
    if (!get && !create && !update) return { mode: "current_chat" };
    const current = await callGoal(get, {});
    if (current.goal && current.goal.status !== "complete") {
      requireGoalOwner(current.goal, marker);
      if (current.goal.status !== "active")
        throw new Error("Existing Goal requires user resumption");
      return { ...current, mode: "goal" };
    }
    if (!update) throw new Error("Incomplete native Goal tool capability");
    const created = await callGoal(create, {
      objective:
        marker +
        " execute the installed workflow for this invocation. Resume any central unfinished " +
        "run before new work and verify all authorized windows. For daily ingestion, " +
        "include any catch-up dates authorized by the daily workflow policy. " +
        "Complete the required source scopes, " +
        "verify SMEDC uploads/synchronization and authorized publication, verify any enabled " +
        "WeCom handoff or delivery. Workflow email is disabled. Read back the actual outcome " +
        "of each central run and save the local end-of-run evidence. Use the execution plan and original provider " +
        "receipts to choose remaining work. Follow current workflow settings and reconcile unknown actions.",
    });
    requireGoalOwner(created.goal, marker);
    if (created.goal.status !== "active") throw new Error("New native Goal is not active");
    return { ...created, mode: "goal" };
  }
  async function completeGoal(input) {
    const marker = goalMarker(input);
    const current = await callGoal(goalTool("get_goal"), {});
    requireGoalOwner(current.goal, marker);
    if (current.goal.status === "complete") return current;
    if (current.goal.status !== "active")
      throw new Error("Existing Goal requires user resumption");
    const completed = await callGoal(goalTool("update_goal"), { status: "complete" });
    requireGoalOwner(completed.goal, marker);
    if (completed.goal.status !== "complete")
      throw new Error("Native Goal completion unverified");
    return completed;
  }
  async function recoverActions(session, savePage) {
    if (!session.workflowId || !session.runId || typeof savePage !== "function")
      throw new Error("Frozen run and durable recovery-page writer required");
    const summary = {
      pageCount: 0,
      actionCount: 0,
      confirmed: 0,
      unresolved: 0,
      failed: 0,
    };
    const seenCursors = new Set(),
      seenActions = new Set();
    let cursor;
    do {
      const page = await mcp("get_workflow_status", {
        workflowId: session.workflowId,
        runId: session.runId,
        limit: 100,
        ...(cursor ? { actionCursor: cursor } : {}),
      });
      if (
        page.workflowId !== session.workflowId ||
        !Array.isArray(page.runActionRefs) ||
        !Object.hasOwn(page, "nextRunActionCursor")
      )
        throw new Error(
          "Run action inventory unavailable; compatible service rollout required",
        );
      const refs = page.runActionRefs;
      if (
        refs.length > 100 ||
        refs.some(
          (ref) =>
            ref.runId !== session.runId ||
            typeof ref.actionId !== "string" ||
            seenActions.has(ref.actionId),
        )
      )
        throw new Error("Invalid or cross-run recovery index");
      for (const ref of refs) {
        if (seenActions.has(ref.actionId))
          throw new Error("Duplicate recovery action");
        seenActions.add(ref.actionId);
      }
      const result = refs.length
        ? await mcp("record_workflow_action", {
            workflowId: session.workflowId,
            operation: {
              kind: "get",
              actionIds: refs.map((ref) => ref.actionId),
            },
          })
        : { actions: [] };
      const actions = result.actions;
      if (
        !Array.isArray(actions) ||
        actions.length !== refs.length ||
        new Set(actions.map((a) => a.actionId)).size !== refs.length ||
        actions.some(
          (a) =>
            a.runId !== session.runId ||
            !refs.some((ref) => ref.actionId === a.actionId) ||
            !["intent", "confirmed", "unknown", "failed"].includes(a.state) ||
            (a.state === "confirmed" && a.receipt?.state !== "confirmed"),
        )
      )
        throw new Error("Incomplete or cross-run recovery receipts");
      const next = page.nextRunActionCursor;
      if (
        next !== null &&
        (typeof next !== "string" ||
          seenCursors.has(next) ||
          refs.at(-1)?.actionId !== next)
      )
        throw new Error("Recovery pagination did not advance");
      await savePage({
        workflowId: session.workflowId,
        runId: session.runId,
        sequence: summary.pageCount,
        observedAt: page.observedAt ?? now(),
        actions,
        nextCursor: next,
      });
      summary.pageCount++;
      summary.actionCount += actions.length;
      summary.confirmed += actions.filter(
        (a) => a.state === "confirmed",
      ).length;
      summary.unresolved += actions.filter((a) =>
        ["intent", "unknown"].includes(a.state),
      ).length;
      summary.failed += actions.filter((a) => a.state === "failed").length;
      if (next) seenCursors.add(next);
      cursor = next;
    } while (cursor);
    return summary;
  }
  async function withLease(session, meta, invoke, save = options.saveOutcome, didDispatch) {
    const factual =
      meta.factualReceipt === true &&
      meta.effect === "local" &&
      ["review-sync-proof", "download-proof"].includes(meta.stage);
    if (session.leaseLost && !factual)
      throw new Error(
        "Run lease was lost; resume and reconcile before new operations",
      );
    if (typeof save !== "function")
      throw new Error("Durable operation journal required before dispatch");
    const startedAt = now(),
      operationId =
        "op-" +
        Date.now().toString(36) +
        "-" +
        Math.random().toString(36).slice(2, 10);
    await save({
      operationId,
      runId: session.runId,
      meta,
      state: "started",
      startedAt,
    });
    const timers = options.timers ?? { setTimeout, clearTimeout };
    let timer,
      renewing,
      stopped = false,
      loss,
      result,
      thrown;
    const schedule = () => {
      timer = timers.setTimeout(
        () => {
          renewing = (async () => {
            try {
              await mcp("manage_workflow_run", {
                workflowId: session.workflowId,
                operation: { kind: "renew", ...bind(session) },
              });
            } catch (error) {
              loss = error;
              session.leaseLost = true;
            }
            if (!stopped && !loss) schedule();
          })();
        },
        Math.min(session.renewAfterSeconds ?? 30, 30) * 1000,
      );
    };
    if (!session.leaseLost) schedule();
    try {
      result = await invoke();
    } catch (error) {
      thrown = error;
    } finally {
      stopped = true;
      timers.clearTimeout(timer);
      if (renewing) await renewing;
    }
    const returnedError =
      result?.isError === true ||
      (result?.exit_code !== undefined && result.exit_code !== 0);
    const unfinished = Boolean(result?.session_id);
    const dispatchSkipped = meta.effect === "external_write" && didDispatch?.() === false;
    const uncertainLease = loss && !factual && !dispatchSkipped;
    const state =
      unfinished ||
      uncertainLease ||
      ((thrown || returnedError) && meta.effect === "external_write" && !dispatchSkipped)
        ? "unknown"
        : thrown || returnedError
          ? "failed"
          : "succeeded";
    await save({
      operationId,
      runId: session.runId,
      meta,
      state,
      startedAt,
      endedAt: now(),
      result: redactJournal(result),
      ...(thrown
        ? {
            error: redactJournal({
              name: thrown.name,
              message: thrown.message,
              ...(thrown.sessionId ? { sessionId: thrown.sessionId } : {}),
              ...(thrown.toolResult ? { toolResult: thrown.toolResult } : {}),
            }),
          }
        : {}),
      ...(loss ? { leaseError: String(loss.message ?? loss) } : {}),
    });
    if (uncertainLease) {
      const error = new Error(
        "Run lease lost during operation; retained result requires reconciliation",
      );
      error.operationResult = result;
      throw error;
    }
    if (thrown) throw thrown;
    return result;
  }
  function emailDisabled() {
    return Object.assign(new Error("自动任务暂不支持邮件通知，请使用企业微信"), {
      code: "WORKFLOW_EMAIL_DISABLED",
    });
  }
  function checkCatchUpScope(session, { identity }) {
    if (session.yieldDaily) throw new Error("No new actions on a stalled daily run");
    const { catchUp, window, reusedCouponStores } = session.snapshot ?? {};
    if (reusedCouponStores && identity?.dataset === "coupon_redemptions" &&
        identity.window?.startDate < window.startDate && identity.storeNames?.some(store => reusedCouponStores.includes(store)))
      throw new Error("Previous-day coupon scope already accounted for");
    if (!catchUp) return;
    const stores = catchUp.remaining.find(s => s.dataset === identity?.dataset)?.storeNames;
    if (identity?.kind !== "upload" || !stores || !Array.isArray(identity.storeNames) ||
        !identity.storeNames.length || identity.storeNames.some(store => !stores.includes(store)) ||
        canonical(identity.window) !== canonical(window) || identity.weekStart || identity.refreshId)
      throw new Error("Upload outside the frozen daily catch-up scope");
  }
  async function check(session, intent) {
    checkCatchUpScope(session, intent);
    if ((session.attendanceRetry || session.snapshot?.attendanceRetrySourceRunId) && intent.identity?.kind !== "attendance")
      throw new Error("Attendance-only recovery cannot claim another action");
    if (intent.identity?.kind === "email") throw emailDisabled();
    if (session.leaseLost)
      throw new Error("Run lease lost; reconcile before new actions");
    await mcp("manage_workflow_run", {
      workflowId: session.workflowId,
      operation: { kind: "renew", ...bind(session) },
    });
    return mcp("manage_workflow_run", {
      workflowId: session.workflowId,
      operation: { kind: "check_actions", ...bind(session), actions: [intent] },
    });
  }
  async function claim(session, intent) {
    await check(session, intent);
    const r = await mcp("record_workflow_action", {
      workflowId: session.workflowId,
      operation: { kind: "intent", ...bind(session), actions: [intent] },
    });
    return firstAction(r, intent.actionId);
  }
  async function record(session, receipt, resolving = false) {
    return mcp("record_workflow_action", {
      workflowId: session.workflowId,
      operation: resolving
        ? { kind: "resolve_unknown", ...bind(session), receipt }
        : { kind: "record_receipts", ...bind(session), receipts: [receipt] },
    });
  }
  async function queryJobHistory(query) {
    const response = await mcp("query_jobs", { query });
    if (!Array.isArray(response.jobs) ||
      !(response.nextCursor === null || (typeof response.nextCursor === "string" && response.nextCursor)))
      throw new Error("Invalid central job history response");
    return response;
  }
  async function queryImportReceipt(jobRef) {
    const { kind, id } = jobRef ?? {};
    if (!["row_import", "partition_import"].includes(kind) || typeof id !== "string" || !id)
      throw new Error("Typed import job reference required");
    const response = await mcp("query_jobs", { query: { mode: "import_receipt", jobRef: { kind, id } } });
    const status = kind === "row_import" ? response?.importBatch?.status : response?.status;
    if (response?.jobRef?.kind !== kind || response.jobRef.id !== id || typeof status !== "string")
      throw new Error("Import receipt did not match the job reference");
    return response;
  }
  function linkedUploadArgs(session, intent, input) {
    checkCatchUpScope(session, intent);
    if (session.attendanceRetry || session.snapshot?.attendanceRetrySourceRunId) throw new Error("Attendance-only recovery cannot upload business data");
    const catalog = intent.identity?.dataset === "dish_catalog";
    if (intent.identity?.kind !== "upload" || !intent.actionId ||
        (catalog ? !input.workbookPath || input.dataset !== undefined : intent.identity.dataset !== input.dataset))
      throw new Error("Claimed upload identity required");
    return {
      ...input,
      workflowAction: { workflowId: session.workflowId, ...bind(session), actionId: intent.actionId },
    };
  }
  // The host reads the organization tree locally; only the validated directory
  // and existing readiness checks from workflow.py lecai-discovery cross MCP.
  async function refreshLecai({ workflowId, installationId, prepared }) {
    const status = await mcp("get_workflow_status", { workflowId, limit: 1 });
    const installation = status.installations?.find((item) => item.installationId === installationId);
    const op = prepared.operation;
    const oldChecks = (checks) => checks.filter((item) => item.capability !== "lecai");
    if (status.workflowId !== workflowId || status.workflowType !== "meituan-daily-ingestion" ||
        status.assignedInstallationId !== installationId || !installation ||
        !versionAtLeast(installation.workflowPackageVersion, attendancePackageVersion) ||
        !versionAtLeast(installation.launcherVersion, attendanceLauncherVersion) ||
        !lecaiAware() || !Number.isSafeInteger(op.expectedVersion) || op.expectedVersion !== installation.version ||
        prepared.workflowId !== workflowId || op.kind !== "record_checks" ||
        op.installationId !== installationId || op.firstRunVerification !== installation.firstRunVerification ||
        canonical(oldChecks(installation.readinessChecks)) !== canonical(oldChecks(op.checks)))
      throw new Error("Refresh the assigned daily installation and preserve all existing checks");
    const results = op.checks.filter((item) => item.capability === "lecai");
    const directory = op.lecaiDiscovery;
    const ready = results[0]?.status === "ready";
    const only = (item, keys) => Object.keys(item).every((key) => keys.includes(key));
    const previous = installation.readinessChecks.find((c) => c.capability === "lecai");
    if (results.length !== 1 || ready !== Boolean(directory) ||
        !Number.isFinite(Date.parse(results[0].checkedAt)) ||
        Date.parse(results[0].checkedAt) <= Date.parse(previous?.checkedAt) ||
        !only(results[0], ["capability", "status", "checkedAt", "nextStep"]) ||
        (ready && (!only(directory, ["companyName", "discoveredAt", "operatorName", "stores"]) ||
          results[0].checkedAt !== directory.discoveredAt ||
          !directory.stores.every((row) => only(row, ["code", "path", "departments"])))))
      throw new Error("Expected a checked Lecai organization directory");
    const saved = await mcp("manage_workflow_installation", {
      workflowId,
      operation: { kind: "record_checks", installationId, expectedVersion: op.expectedVersion, checks: op.checks,
        firstRunVerification: op.firstRunVerification, ...(ready ? { lecaiDiscovery: directory } : {}) },
    });
    if (saved.installationId !== installationId ||
        !saved.readinessChecks?.some((item) => item.capability === "lecai" && item.status === results[0].status &&
          Date.parse(item.checkedAt) === Date.parse(results[0].checkedAt)))
      throw new Error("Lecai check acknowledgement differs");
    if (!ready) return { lecaiReady: false };
    const current = await getWorkflow({ enterpriseKey: status.enterpriseKey, workflowType: status.workflowType });
    const observed = current.lecaiDiscovery;
    if (current.workflowId !== workflowId || current.assignedInstallationId !== installationId ||
        observed?.installationId !== installationId || !observed.companyRef ||
        observed.companyName !== directory.companyName ||
        Date.parse(observed.discoveredAt) !== Date.parse(directory.discoveredAt) ||
        canonical(observed.stores) !== canonical(directory.stores))
      throw new Error("Read the original Lecai discovery receipt before retrying");
    return { lecaiReady: true, lecaiDiscovery: observed };
  }

  function attendanceBinding(session, intent) {
    const { identity, actionId } = intent;
    const { workflowType, lecaiWindow, configuration, workflowPackageVersion } = session.snapshot;
    const day = identity.window?.startDate;
    const stores = configuration.lecai?.stores ?? [];
    const discovery = session.lecaiDiscovery;
    const age = Date.now() - Date.parse(discovery?.discoveredAt);
    if (session.lecaiReady !== true || discovery?.installationId !== session.installationId ||
        !Number.isFinite(age) || age < -60000 || age >= 86400000 ||
        discovery.companyRef !== identity.companyRef ||
        (configuration.lecai?.companyName && configuration.lecai.companyName !== discovery.companyName))
      throw new Error("Refresh Lecai on the assigned computer");
    const directory = new Map(discovery.stores.map((s) => [s.path, s.code]));
    if (!session.lecaiAvailable || !session.enterpriseKey || !lecaiWindow ||
        !versionAtLeast(workflowPackageVersion, attendancePackageVersion) ||
        workflowType !== "meituan-daily-ingestion" || identity.kind !== "attendance" ||
        identity.companyRef !== configuration.lecai?.companyRef ||
        !day || day !== identity.window.endDate || day < lecaiWindow.startDate || day > lecaiWindow.endDate ||
        !identity.storeNames?.length || !identity.storeNames.every((name) =>
          stores.some((s) => s.storeName === name && s.fromDay <= day && (!s.untilDay || day <= s.untilDay) &&
            s.paths.every((path, i) => path.startsWith(discovery.companyName + "/") && directory.has(path) &&
              (!s.orgCodes || s.orgCodes[i] === directory.get(path))))) ||
        actionId !== "attendance_" + sha256(utf8(canonical([session.runId, identity]))).slice(0, 48))
      throw new Error("Check frozen attendance scope and installed Lecai capability");
    return { workflowId: session.workflowId, ...bind(session), actionId };
  }
  async function reconcileAttendance(session, intent) {
    const { actionId, identity } = intent;
    const result = await mcp("record_workflow_action", {
      workflowId: session.workflowId, operation: { kind: "get", actionIds: [actionId] },
    });
    const original = firstAction(result, actionId);
    if (original.actionId !== actionId || original.runId !== session.runId ||
        identity.kind !== "attendance" || canonical(original.identity) !== canonical(identity))
      throw new Error("Unbound attendance action");
    if (original.state !== "confirmed")
      return { state: original.state, actionId, reconcile: true };
    const receipt = original.receipt?.attendance;
    const names = session.snapshot.configuration.lecai.stores;
    if (original.receipt?.state !== "confirmed" || receipt?.action !== "import_external_attendance" ||
        !receipt.receiptId || receipt.days.length !== identity.storeNames.length ||
        new Set(receipt.days.map(d => d.storeId)).size !== receipt.days.length ||
        !receipt.days.every(d => d.day === identity.window.startDate &&
          names.some(s => s.storeId === d.storeId && identity.storeNames.includes(s.storeName))))
      throw new Error("Attendance receipt does not cover the submitted scope");
    return { state: "confirmed", actionId, receipt };
  }
  async function submitAttendance(session, { intent, args }) {
    const workflowAction = attendanceBinding(session, intent);
    const { actionId, identity } = intent;
    const path = args.file?.path;
    if (args.file?.encoding !== "path" || typeof path !== "string" ||
        path.split(/[\\/]/).pop() !== identity.sourceHash + ".json")
      throw new Error("Verified attendance file required");
    // A lost claim reply may already have reserved the action. On a later
    // invocation only an explicit service grant for this exact identity can resume it.
    let action;
    try {
      action = await claim(session, intent);
    } catch {
      return reconcileAttendance(session, intent);
    }
    if (action.permitted !== true || action.state !== "intent") {
      if (action.actionId === actionId) return reconcileAttendance(session, intent);
      return { state: "unknown", actionId, reconcile: true };
    }
    if (action.actionId !== actionId || action.identityHash !== sha256(utf8(canonical(identity))))
      throw new Error("Attendance action changed");
    let dispatched = false;
    try {
      await withLease(session, { stage: "import_attendance", effect: "external_write", actionId }, async () => {
        if ((await check(session, intent)).allowed !== true || session.leaseLost)
          throw new Error("Attendance permission changed");
        dispatched = true;
        const result = await mcp("manage_workforce", { request: {
          action: "import_external_attendance", enterpriseKey: session.enterpriseKey,
          workflowAction, file: { encoding: "path", path },
        } });
        return { receiptId: result.receiptId };
      }, options.saveOutcome, () => dispatched);
    } catch {
      // Even a lost transport response may already have committed. Never re-dispatch here.
      return reconcileAttendance(session, intent);
    }
    return reconcileAttendance(session, intent);
  }

  const menuSources = new Set(["item_sales", "coupon_redemptions", "coupon_redemptions_partial",
    "dish_catalog", "store_dish_catalog", "store_cost_cards", "cost_cards"]);
  async function submitMenu(session, enterpriseName, prepared) {
    const { intent, args } = prepared;
    const { actionId, identity } = intent;
    const catalog = identity.dataset === "dish_catalog";
    if (!menuSources.has(identity.dataset) || !enterpriseName || identity.kind !== "upload" ||
        (catalog && Object.keys(args).join() !== "workbookPath"))
      throw new Error("Expected a checked menu original");
    if (!catalog && args.dataset !== identity.dataset)
      throw new Error("Menu dataset differs from intent");
    const action = await claim(session, intent);
    if (!action.permitted) return { state: action.state, reconcile: true, actionId: action.actionId };
    if (action.actionId !== actionId || action.identityHash !== sha256(utf8(canonical(identity))))
      throw new Error("Menu action changed; reconcile before continuing");
    return dispatchMenu(session, enterpriseName, prepared);
  }

  async function dispatchMenu(session, enterpriseName, { intent, args }) {
    const { actionId, identity } = intent;
    const catalog = identity.dataset === "dish_catalog";
    const input = linkedUploadArgs(session, intent, { ...args, enterpriseName });
    const result = await withLease(session, { stage: "menu_upload", effect: "external_write", actionId },
      async () => {
        await check(session, intent);
        return mcp(catalog ? "upsert_dish_catalog" : "upload_structured_dataset", input);
      });
    return { actionId, state: "pending", jobRef: result.jobRef, reconcile: true };
  }

  // Only the catalog launcher supports resuming batches of an interrupted original.
  async function resumeCatalog(session, enterpriseName, prepared) {
    if (!enterpriseName || prepared.intent.identity.dataset !== "dish_catalog" ||
        Object.keys(prepared.args).join() !== "workbookPath")
      throw new Error("Expected the same catalog workbook");
    const prior = await reconcileMenu(session, prepared.intent);
    if (!prior.resumable) return prior;
    return dispatchMenu(session, enterpriseName, prepared);
  }

  // Read before any retry, including after a lost response or a machine change.
  async function reconcileMenu(session, intent) {
    const { actionId, identity } = intent;
    const result = await mcp("record_workflow_action", {
      workflowId: session.workflowId, operation: { kind: "get", actionIds: [actionId] },
    });
    const original = firstAction(result, actionId);
    if (original.actionId !== actionId || !menuSources.has(identity.dataset) ||
        identity.kind !== "upload" || canonical(original.identity) !== canonical(identity))
      throw new Error("Unbound menu action");
    if (["confirmed", "failed"].includes(original.state))
      return { state: original.state, actionId, receipt: original.receipt };
    if (identity.dataset === "dish_catalog" || original.runId !== session.runId)
      return { state: original.state, actionId, reconcile: true,
        resumable: original.runId === session.runId && ["intent", "unknown"].includes(original.state) };
    const link = await findUploadJob(session, actionId);
    if (link?.result !== "accepted" || !link.job)
      return { state: "unknown", actionId, reconcile: true };
    const row = identity.dataset === "cost_cards";
    if (link.job.kind !== (row ? "row_import" : "partition_import"))
      throw new Error("Unexpected menu job type");
    // The action lookup can carry a durable publication proof after the job
    // details have expired. The server checks this proof again when recording.
    if (typeof link.job.id !== "string" || !link.job.id) throw new Error("Missing menu job ID");
    let status = link.job.status;
    if (status !== (row ? "applied" : "published")) {
      const proof = await queryImportReceipt(link.job);
      status = row ? proof.importBatch.status : proof.status;
    }
    const success = status === (row ? "applied" : "published");
    if (!success && !["failed", "rejected", "cancelled", "expired"].includes(status))
      return { state: "pending", actionId, reconcile: true };
    const receipt = { actionId, evidence: "service_status", state: success ? "confirmed" : "failed",
      jobId: link.job.id, verifiedAt: now() };
    await record(session, receipt, original.state === "unknown");
    return { state: receipt.state, actionId, receipt };
  }
  async function findUploadJob(session, actionId) {
    const { jobs, nextCursor } = await queryJobHistory({
      mode: "action", workflowId: session.workflowId, runId: session.runId, actionId,
    });
    if (jobs.length > 1 || nextCursor || (jobs[0] && jobs[0].actionId !== actionId))
      throw new Error("Unbound central upload job");
    return jobs[0] ?? null;
  }
  async function syncJobHistory(enterpriseKey, savePage) {
    if (!enterpriseKey || typeof savePage !== "function")
      throw new Error("Enterprise and durable job history writer required");
    const counts = {};
    for (const kind of ["row_import", "partition_import", "workflow_run"]) {
      counts[kind] = 0;
      const used = new Set();
      let page = 0, cursor;
      do {
        const result = await queryJobHistory({ mode: "list", enterpriseKey, kind, limit: 100,
          ...(cursor ? { cursor } : {}) });
        if (result.jobs.some((job) => job.kind !== kind || job.enterpriseKey !== enterpriseKey) ||
          (result.nextCursor && used.has(result.nextCursor)))
          throw new Error("Job history page did not match its scope or advance");
        if (result.nextCursor) used.add(result.nextCursor);
        await savePage({ kind, page, jobs: result.jobs, nextCursor: result.nextCursor });
        counts[kind] += result.jobs.length;
        page++;
        cursor = result.nextCursor;
      } while (cursor);
    }
    return counts;
  }
  function utf8(text) {
    return Array.from(
      encodeURIComponent(text).replace(/%([0-9A-F]{2})/g, (_, h) =>
        String.fromCharCode(parseInt(h, 16)),
      ),
      (c) => c.charCodeAt(0),
    );
  }
  function sha256(bytes) {
    const k = [],
      initial = [];
    let candidate = 2;
    while (k.length < 64) {
      let prime = true;
      for (let i = 2; i * i <= candidate; i++)
        if (candidate % i === 0) {
          prime = false;
          break;
        }
      if (prime) {
        if (initial.length < 8)
          initial.push(((Math.sqrt(candidate) % 1) * 4294967296) | 0);
        k.push(((Math.cbrt(candidate) % 1) * 4294967296) | 0);
      }
      candidate++;
    }
    const a = [...bytes],
      bits = a.length * 8;
    a.push(128);
    while (a.length % 64 !== 56) a.push(0);
    for (let i = 7; i >= 0; i--) a.push(Math.floor(bits / 2 ** (i * 8)) & 255);
    const h = [...initial],
      rotate = (x, n) => (x >>> n) | (x << (32 - n));
    for (let offset = 0; offset < a.length; offset += 64) {
      const w = [];
      for (let i = 0; i < 16; i++) {
        const j = offset + i * 4;
        w.push((a[j] << 24) | (a[j + 1] << 16) | (a[j + 2] << 8) | a[j + 3]);
      }
      for (let i = 16; i < 64; i++) {
        const x = w[i - 15],
          y = w[i - 2];
        w[i] =
          ((rotate(x, 7) ^ rotate(x, 18) ^ (x >>> 3)) +
            w[i - 16] +
            (rotate(y, 17) ^ rotate(y, 19) ^ (y >>> 10)) +
            w[i - 7]) |
          0;
      }
      let [a0, b, c, d, e, f, g, h0] = h;
      for (let i = 0; i < 64; i++) {
        const t1 =
          (h0 +
            (rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25)) +
            ((e & f) ^ (~e & g)) +
            k[i] +
            w[i]) |
          0;
        const t2 =
          ((rotate(a0, 2) ^ rotate(a0, 13) ^ rotate(a0, 22)) +
            ((a0 & b) ^ (a0 & c) ^ (b & c))) |
          0;
        h0 = g;
        g = f;
        f = e;
        e = (d + t1) | 0;
        d = c;
        c = b;
        b = a0;
        a0 = (t1 + t2) | 0;
      }
      [a0, b, c, d, e, f, g, h0].forEach((v, i) => (h[i] = (h[i] + v) | 0));
    }
    return h.map((v) => (v >>> 0).toString(16).padStart(8, "0")).join("");
  }
  async function handoffReview(session, item) {
    const config = session.snapshot?.configuration;
    const items = Array.isArray(item) ? item : [item];
    if (session.leaseLost || config?.type !== "meituan-review-operations" ||
        !config.publication?.enabled || !config.wecomNotification?.enabled ||
        !items.length || items.length > 20)
      throw new Error("WORKFLOW_PERMISSION_DENIED: expected 1–20 eligible review drafts");
    const ids = new Set();
    const drafts = items.map((entry) => {
      const { storeName, feedbackId, syncActionId, recordId, draft } = entry ?? {};
      if (!config.publication.storeNames.includes(storeName) ||
          !config.wecomNotification.rules.some((rule) => rule.storeNames.includes(storeName)) ||
          ![syncActionId, recordId].every((id) => typeof id === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(id)) ||
          typeof feedbackId !== "string" || !feedbackId.trim() || feedbackId.length > 255 ||
          typeof draft !== "string" || !draft.trim() || draft.length > 4000 || ids.has(recordId))
        throw new Error("WORKFLOW_PERMISSION_DENIED: verified new review and destination required");
      ids.add(recordId);
      return { syncActionId, recordId, feedbackId, draft };
    });
    const [first, ...additionalDrafts] = drafts;
    const binding = bind(session);
    const operation = { kind: "handoff_review", ...binding, ...first,
      ...(additionalDrafts.length ? { additionalDrafts } : {}) };
    const request = { workflowId: session.workflowId, operation };
    if (utf8(JSON.stringify(request)).length > 262144)
      throw new Error("Split review handoff at a complete draft before 256 KiB");
    await mcp("manage_workflow_run", {
      workflowId: session.workflowId, operation: { kind: "renew", ...binding },
    });
    const result = await mcp("manage_workflow_run", request);
    if (result.runId !== session.runId || result.workflowId !== session.workflowId)
      throw new Error("WORKFLOW_ACTION_UNKNOWN: mismatched review handoff");
    // A server handoff is not proof that the provider delivered the message.
    return { runId: session.runId, recordId: first.recordId, syncActionId: first.syncActionId,
      recordIds: [...ids], accepted: true };
  }
  const wecomCapabilities = ["wecom_cli", "wecom_identity", "wecom_targets"];
  const weeklyType = "weekly-business-report";

  async function localWecom(input, operation) {
    if (!options.localScript || typeof tools.exec_command !== "function")
      throw new Error("Local WeCom helper unavailable");
    const result = await runLocalCommand({
      cmd: quote(pythonExecutable) + " " + quote(options.localScript) +
        " wecom --json " + quote(JSON.stringify({ ...input, operation })),
      max_output_tokens: 30000,
    });
    if (result.exit_code !== 0)
      throw new Error("Local WeCom operation failed: " + operation);
    return JSON.parse(result.output);
  }

  function requireWecomLauncher(installation) {
    const version = /^([0-9]+)\.([0-9]+)\.([0-9]+)$/.exec(installation?.launcherVersion ?? "");
    if (!version || (Number(version[1]) === 0 && Number(version[2]) < 29))
      throw new Error("WORKFLOW_VERSION_INCOMPATIBLE: 企业微信需升级 launcher 至 0.29.0 或更新版本");
  }

  async function refreshWecom(input) {
    const { workflowId, installationId, botId, targets, workspaceRoot } = input;
    const status = await mcp("get_workflow_status", { workflowId, limit: 1 });
    const registration = status.installations?.find((item) => item.installationId === installationId);
    if (status.workflowId !== workflowId || status.workflowType !== weeklyType || !registration)
      throw new Error("WeCom requires the registered local weekly installation");
    requireWecomLauncher(registration);
    const observed = await localWecom({ workflowId, installationId, workspaceRoot, botId, targets }, "probe");
    if (status.assignedInstallationId !== installationId)
      throw new Error("Assign this installation before publishing WeCom candidates");
    const checks = [
      ...currentChecks(registration.readinessChecks).filter((check) => !wecomCapabilities.includes(check.capability)),
      ...observed.checks,
    ];
    const save = (firstRunVerification) => mcp("manage_workflow_installation", {
      workflowId,
      operation: {
        kind: "record_checks", installationId, checks, firstRunVerification,
        wecomDiscovery: observed.discovery,
      },
    });
    let saved;
    try {
      saved = await save(registration.firstRunVerification);
    } catch (error) {
      // A newer configuration can invalidate the version previously verified.
      if (registration.firstRunVerification !== "verified" || error.code !== "WORKFLOW_SOURCE_UNAVAILABLE")
        throw error;
      saved = await save("not_run");
    }
    const current = await getWorkflow({ enterpriseKey: status.enterpriseKey, workflowType: weeklyType });
    if (saved.installationId !== installationId || current.workflowId !== workflowId ||
        current.wecomDiscovery?.installationId !== installationId ||
        current.wecomDiscovery.discoveredAt !== observed.discovery.discoveredAt ||
        canonical(current.wecomDiscovery.bots) !== canonical(observed.discovery.bots))
      throw new Error("WeCom installation discovery readback differs");
    return observed;
  }

  function weeklyIntent(session, identity, artifactHash) {
    const suffix = sha256(utf8(canonical({ runId: session.runId, identity }))).slice(0, 40);
    const marker = `weekly-${identity.kind}-${suffix}`;
    return { actionId: marker, correlationMarker: marker, identity, artifactHash };
  }

  async function wecomAction(session, actionId) {
    const result = await mcp("record_workflow_action", {
      workflowId: session.workflowId,
      operation: { kind: "get", actionIds: [actionId] },
    });
    if (!Array.isArray(result.actions) || result.actions.length > 1 ||
        result.actions.some((action) => action.actionId !== actionId))
      throw new Error("Invalid WeCom action readback");
    return result.actions[0];
  }

  async function recordWecomOutcome(session, intent, identityHash, outcome) {
    const { actionId, artifactHash, correlationMarker } = intent;
    const { state, verifiedAt } = outcome;
    if (!["confirmed", "failed", "unknown"].includes(state) || !Number.isFinite(Date.parse(verifiedAt)))
      throw new Error("Unverifiable WeCom outcome");
    const receipt = state === "confirmed"
      ? { actionId, state, verifiedAt, evidence: "wecom_send_ack",
          wecomSendAck: { identityHash, artifactHash, correlationMarker, acceptedAt: verifiedAt } }
      : { actionId, state, verifiedAt, evidence: state === "failed" ? "request_rejected" : "transport_unknown",
          reason: outcome.reason ?? (state === "failed" ? "WeCom declined the exact send" :
            "WeCom send acknowledgment unavailable. Verify the original conversation before resolving.") };
    await record(session, receipt);
    return { state, receipt, reconcile: state === "unknown", code: outcome.code };
  }

  async function deliverWecomPart(session, intent, local, reachable) {
    const { identity, actionId, artifactHash, correlationMarker } = intent;
    const bound = {
      ...local, runId: session.runId, actionId, artifactHash, correlationMarker,
      ...identity,
    };
    const prior = await wecomAction(session, actionId);
    if (prior?.state === "confirmed")
      return { state: "confirmed", alreadyDelivered: true, receipt: prior.receipt };
    if (prior?.state === "intent" || prior?.state === "unknown") {
      const { outcome } = await localWecom({ ...bound, identityHash: prior.identityHash }, "outcome");
      if (outcome?.state === "confirmed" || (outcome?.state === "failed" && prior.state === "intent"))
        return recordWecomOutcome(session, intent, prior.identityHash, outcome);
      if (prior.state === "intent")
        return recordWecomOutcome(session, intent, prior.identityHash, {
          state: "unknown", verifiedAt: now(),
        });
      return { state: "unknown", reconcile: true, receipt: prior.receipt };
    }
    if (!reachable)
      return { state: "failed", reason: "已选会话当前不可达，请恢复会话后刷新" };
    const claimed = await claim(session, intent);
    if (!claimed.permitted) {
      return {
        state: claimed.state === "confirmed" ? "confirmed" : "unknown",
        reconcile: claimed.state !== "confirmed",
        alreadyDelivered: claimed.state === "confirmed",
        receipt: claimed.receipt,
      };
    }
    const proof = { ...bound, identityHash: claimed.identityHash };
    let dispatched = false;
    let outcome;
    try {
      let mediaId;
      if (identity.part === "attachment") {
        const upload = await withLease(session, {
          stage: "wecom_media_upload", effect: "external_write", actionId,
        }, async () => {
          if ((await check(session, intent)).allowed !== true)
            throw new Error("Live WeCom upload authorization unavailable");
          return localWecom(proof, "upload");
        });
        if (!upload.mediaId) throw new Error("WeCom target unavailable before upload");
        mediaId = upload.mediaId;
      }
      outcome = await withLease(session, {
        stage: "wecom_send", effect: "external_write", actionId,
      }, async () => {
        const { target } = await localWecom(proof, "target");
        if (!target?.liveChatId || target.chatId !== identity.target.chatId ||
            target.chatType !== identity.target.chatType)
          throw new Error("WeCom target unavailable before send");
        if ((await check(session, intent)).allowed !== true)
          throw new Error("Live WeCom send authorization unavailable");
        dispatched = true;
        return localWecom({
          ...proof, mediaId, liveChatId: target.liveChatId,
          resolvedNotSent: prior?.receipt?.evidence === "manual_resolution",
        }, "send");
      });
    } catch (error) {
      // Only a send attempt can leave delivery uncertain. Upload never confirms delivery.
      if (dispatched) {
        try {
          ({ outcome } = await localWecom(proof, "outcome"));
        } catch {
          // A lost helper response leaves the original action reserved for reconciliation.
        }
      }
      outcome ??= {
        state: dispatched ? "unknown" : "failed", verifiedAt: now(),
        code: dispatched ? undefined : error.code,
        reason: dispatched ? undefined : "External send was not started (" + (error.code ?? "preparation") + ")",
      };
    }
    return recordWecomOutcome(session, intent, claimed.identityHash, outcome);
  }

  const weeklySummaryCodes = new Set([
    "WORKFLOW_CONFIGURATION_REQUIRED",
    "WORKFLOW_VERSION_INCOMPATIBLE",
    "WORKFLOW_SOURCE_MAPPING_CONFLICT",
    "WORKFLOW_ADMIN_REQUIRED",
    "WORKFLOW_PERMISSION_DENIED",
    "WORKFLOW_INSTALLATION_MISMATCH",
    "WORKFLOW_BUSY",
    "WORKFLOW_CONTROL_REVOKED",
    "WORKFLOW_ACTION_UNKNOWN",
    "WORKFLOW_VERSION_CONFLICT",
    "ORDER_SCOPE_CONFLICT",
    "ORDER_SCOPE_REQUIRED",
    "WORKFLOW_SOURCE_UNAVAILABLE",
  ]);
  const serverHandoffIssue = "服务端企微接管未确认：";
  const weeklyHandoffStates = new Set([
    "pending", "accepted", "confirmed", "partial", "unknown", "blocked",
  ]);

  function weeklyFailure(code, message) {
    const error = new Error(code + ": " + message);
    error.code = code;
    return error;
  }

  function weeklySummaryCode(error) {
    const match = String(error?.code ?? error?.message ?? "").match(
      /\b(?:WORKFLOW|ORDER_SCOPE)_[A-Z_]+\b/,
    );
    return match && weeklySummaryCodes.has(match[0])
      ? match[0]
      : "WORKFLOW_SOURCE_UNAVAILABLE";
  }

  function ownsWeeklyDelivery(handoff) {
    return weeklyHandoffStates.has(handoff?.state) && handoff.state !== "pending" &&
      /^[a-f0-9]{64}$/.test(handoff.artifactHash) && Array.isArray(handoff.parts);
  }

  function weeklyStatusRun(session, page) {
    const run = page?.runs?.find((item) => (item.id ?? item.runId) === session.runId);
    if (page?.workflowId !== session.workflowId || !run ||
        (run.workflowId && run.workflowId !== session.workflowId) ||
        (run.installationId && run.installationId !== session.installationId))
      throw weeklyFailure("WORKFLOW_ACTION_UNKNOWN", "Weekly run status binding mismatch");
    return run;
  }

  async function weeklyRunStatus(session) {
    const page = await mcp("get_workflow_status", {
      workflowId: session.workflowId, runId: session.runId, limit: 1,
    });
    return { page, run: weeklyStatusRun(session, page) };
  }

  function verifiedHandoff(handoff, artifactHash) {
    if (artifactHash && handoff?.artifactHash && handoff.artifactHash !== artifactHash)
      throw weeklyFailure("WORKFLOW_VERSION_CONFLICT",
        "This run already handed off another report hash");
    if (!ownsWeeklyDelivery(handoff))
      throw weeklyFailure("WORKFLOW_ACTION_UNKNOWN",
        "尚未查回同一摘要的服务端接管记录，请核对原轮");
    return handoff;
  }

  // Server mode: after verify_final the host only hands off the exact verified
  // HTML and reads the server-owned delivery state. No local WeCom CLI or action.
  async function handoffServerWeekly(session, input, artifactHash) {
    const snapshot = session.snapshot;
    const wecomDelivery = snapshot.configuration.wecomDelivery;
    const { page, run } = await weeklyRunStatus(session);
    const existing = run.wecomHandoff;
    if (existing?.state !== "pending" || existing.artifactHash)
      return verifiedHandoff(existing, artifactHash);
    if (!Array.isArray(existing.parts) || run.finishedAt || session.leaseLost ||
        page.controlState !== "active" || page.assignedInstallationId !== session.installationId)
      throw weeklyFailure("WORKFLOW_CONTROL_REVOKED", "交接前请核对指定安装与运行租约");
    if (!versionAtLeast(snapshot.workflowPackageVersion, serverWecomPackageVersion))
      throw weeklyFailure("WORKFLOW_VERSION_INCOMPATIBLE",
        "服务端企微需要工作流包 1.2.0 或更新版本");
    if (!wecomDelivery.effectiveFrom)
      throw weeklyFailure("WORKFLOW_VERSION_CONFLICT",
        "服务端企微配置缺少生效报告期");
    if (snapshot.window.startDate < wecomDelivery.effectiveFrom)
      throw weeklyFailure("WORKFLOW_VERSION_CONFLICT",
        "本轮报告期早于服务端企微生效报告期");
    if (new Date(wecomDelivery.effectiveFrom + "T00:00:00Z").getUTCDay() !== 1 ||
        new Date(snapshot.window.startDate + "T00:00:00Z").getUTCDay() !== 1 ||
        Date.parse(snapshot.window.endDate) - Date.parse(snapshot.window.startDate) !== 6 * 86400000)
      throw weeklyFailure("WORKFLOW_VERSION_CONFLICT",
        "服务端企微仅适用于周一起始的完整自然周");
    const installation = page.installations?.find(
      (item) => item.installationId === session.installationId,
    );
    if (installation?.state !== "enabled")
      throw weeklyFailure("WORKFLOW_INSTALLATION_MISMATCH",
        "本轮指定安装未启用或不存在");
    if (!versionAtLeast(installation.workflowPackageVersion, serverWecomPackageVersion) ||
        !versionAtLeast(installation.launcherVersion, serverWecomLauncherVersion))
      throw weeklyFailure("WORKFLOW_VERSION_INCOMPATIBLE",
        "服务端企微需要工作流包 1.2.0 与 launcher 0.34.0 或更新版本");
    const current = await getWorkflow({
      enterpriseKey: session.enterpriseKey, workflowType: weeklyType,
    });
    if (current.workflowId !== session.workflowId)
      throw weeklyFailure("WORKFLOW_INSTALLATION_MISMATCH",
        "工作流详情与冻结轮不一致");
    if (current.capability?.serverWecom !== true)
      throw weeklyFailure("WORKFLOW_VERSION_INCOMPATIBLE",
        "当前服务未启用 serverWecom 能力");

    let response;
    try {
      response = await withLease(session, {
        stage: "weekly_handoff", effect: "external_write",
      }, () => mcp("manage_workflow_run", {
        workflowId: session.workflowId,
        operation: {
          kind: "handoff_weekly", ...bind(session), artifactHash,
          filePath: input.reportPath,
        },
      }));
    } catch (error) {
      // A transport failure can follow a commit. Read the original run once, never replay here.
      const recovered = await weeklyRunStatus(session).then(
        ({ run }) => run.wecomHandoff,
        () => undefined,
      );
      if (recovered?.state === "pending" && !recovered.artifactHash &&
          weeklySummaryCodes.has(error?.code)) throw error;
      return verifiedHandoff(recovered, artifactHash);
    }
    // The official launcher may return a status page after a lost response.
    if (Array.isArray(response?.runs))
      return verifiedHandoff(weeklyStatusRun(session, response).wecomHandoff, artifactHash);
    if (response?.runId !== session.runId)
      throw weeklyFailure("WORKFLOW_ACTION_UNKNOWN", "Handoff response run binding mismatch");
    return verifiedHandoff(response.wecomHandoff, artifactHash);
  }

  function serverWecomResult(handoff, targets) {
    return targets.map((target) => {
      const part = (name) => {
        const found = handoff.parts.find(
          (item) => item.chatId === target.chatId &&
            item.chatType === target.chatType && item.part === name,
        );
        return found
          ? {
              state: found.state,
              ...(found.reason ? { reason: found.reason } : {}),
              ...(found.actionId ? { actionId: found.actionId } : {}),
            }
          : { state: "blocked", reason: "MISSING_ACTION" };
      };
      return { target, message: part("message"), attachment: part("attachment") };
    });
  }

  // This is the delivery entry point after the existing report verifier has
  // completed verify_final. Freeze the HTML even if WeCom is disabled.
  async function deliverWeeklyReport(session, input) {
    const snapshot = session.snapshot;
    if (snapshot?.workflowType !== weeklyType || snapshot.configuration?.type !== weeklyType)
      throw new Error("Frozen weekly configuration is required");
    const { configurationVersion, configuration, window } = snapshot;
    const { wecomDelivery } = configuration;
    const wecomMode = wecomDelivery?.mode ?? "host";
    if (wecomMode !== "host" && wecomMode !== "server")
      throw new Error("Unsupported WeCom delivery mode");
    const serverWecom = Boolean(wecomDelivery?.enabled) && wecomMode === "server";
    if (session.wecomHandoff && !serverWecom)
      throw weeklyFailure("WORKFLOW_VERSION_CONFLICT", "本轮企微接管记录与冻结模式不符");
    if (serverWecom && session.weeklyArtifactHash &&
        session.weeklyArtifactHash !== input.verifiedArtifactHash)
      throw weeklyFailure("WORKFLOW_VERSION_CONFLICT", "本轮已有另一份核验报告，须恢复原件");
    if (wecomDelivery?.enabled && typeof options.saveOutcome !== "function")
      throw new Error("Durable weekly delivery evidence writer required");
    const local = {
      workflowId: session.workflowId, installationId: session.installationId,
      workspaceRoot: input.workspaceRoot, reportPath: input.reportPath,
    };
    const { artifactHash } = await localWecom({
      ...local, runId: session.runId, configurationVersion,
      verifiedArtifactHash: input.verifiedArtifactHash,
    }, "freeze");
    if (artifactHash !== input.verifiedArtifactHash)
      throw new Error("Final HTML differs from the verified artifact");
    if (serverWecom) session.weeklyArtifactHash = artifactHash;
    const result = {
      artifactHash, email: { state: "not_applicable", reason: "WORKFLOW_EMAIL_DISABLED" },
      wecom: [], unresolved: [],
    };
    const deliveryActionIds = new Set();
    const addIssue = (actionId, issue, label) => {
      deliveryActionIds.add(actionId);
      if (issue.state === "confirmed" || result.unresolved.some((item) => item.actionId === actionId))
        return;
      const code = issue.state === "unknown" || issue.reconcile
        ? "WORKFLOW_ACTION_UNKNOWN"
        : (String(issue.code ?? issue.reason).match(/^WORKFLOW_(?:CONTROL_REVOKED|PERMISSION_DENIED|VERSION_INCOMPATIBLE|INSTALLATION_MISMATCH)$/)?.[0]
          ?? "WORKFLOW_SOURCE_UNAVAILABLE");
      const next = code === "WORKFLOW_ACTION_UNKNOWN" ? "核对原投递及回执，确认结果后再恢复"
        : code === "WORKFLOW_SOURCE_UNAVAILABLE" ? "检查该渠道身份和目标是否可达，再恢复原轮"
        : "核对该渠道的当前版本、指定安装和投递设置";
      result.unresolved.push({ actionId, code, nextStep: label + "：" + (issue.nextStep ?? next) });
    };
    const base = { window, storeNames: configuration.storeNames, deliveryVersion: configurationVersion };
    if (serverWecom) {
      try {
        const handoff = await handoffServerWeekly(session, input, artifactHash);
        result.wecomHandoff = handoff;
        result.serverDeliveryPending = handoff.state !== "confirmed";
        result.wecom = serverWecomResult(handoff, wecomDelivery.targets);
      } catch (error) {
        result.unresolved.push({
          code: weeklySummaryCode(error),
          nextStep: serverHandoffIssue +
            String(error.message ?? error).slice(0, 1800),
        });
      }
    } else if (wecomDelivery?.enabled) {
      const { botId, targets } = wecomDelivery;
      let discovery, discoveryError;
      try {
        discovery = await withLease(session, { stage: "wecom_discovery", effect: "read" },
          () => refreshWecom({ ...local, botId, targets }));
      } catch (error) {
        discoveryError = error.code ?? error.message;
      }
      const candidates = discovery?.discovery.bots.find((bot) => bot.botId === botId)?.targets ?? [];
      const failedSetup = discovery?.checks.find((entry) =>
        ["wecom_cli", "wecom_identity"].includes(entry.capability) && entry.status !== "ready");
      for (const [index, target] of targets.entries()) {
        const candidate = candidates.find((candidate) =>
          candidate.chatId === target.chatId && candidate.chatType === target.chatType);
        const parts = {};
        for (const part of ["message", "attachment"]) {
          const intent = weeklyIntent(session, { ...base, kind: "wecom", botId, target, part }, artifactHash);
          try {
            parts[part] = await deliverWecomPart(session, intent, local, Boolean(candidate));
            if (!candidate && parts[part].state === "failed") {
              if (discoveryError) parts[part].reason = discoveryError;
              if (failedSetup) parts[part].nextStep = failedSetup.nextStep;
            }
          } catch (error) {
            parts[part] = { state: "incomplete", actionId: intent.actionId,
              reason: error.code ?? "WeCom action or verification unavailable" };
          }
          parts[part].actionId = intent.actionId;
          const type = target.chatType === "group" ? "群聊" : "单聊";
          const destination = candidate?.displayName ?? `第 ${index + 1} 个已选${type}`;
          addIssue(intent.actionId, parts[part],
            `企业微信 ${destination} · ${part === "message" ? "报告期消息" : "HTML 附件"}`);
        }
        result.wecom.push({ target, ...parts });
      }
    }
    if (wecomDelivery?.enabled) {
      await options.saveOutcome({
        runId: session.runId,
        meta: { stage: "weekly_delivery", effect: "local" },
        state: result.unresolved.length ? "partial" : "succeeded",
        endedAt: now(),
        result,
      });
      // Preserve current non-delivery observations and issues before replacing the summary.
      try {
        const status = await mcp("get_workflow_status", {
          workflowId: session.workflowId, runId: session.runId, limit: 1,
        });
        const run = status.runs?.find((item) => item.id === session.runId);
        if (status.workflowId !== session.workflowId || run?.workflowId !== session.workflowId ||
            run.installationId !== session.installationId || run.finishedAt ||
            !Object.hasOwn(run, "summary"))
          throw new Error("Cannot verify the latest summary of this open run");
        const prior = run.summary;
        const kept = (prior?.unresolved ?? []).filter((item) =>
          !deliveryActionIds.has(item.actionId) &&
          !(serverWecom && typeof item.nextStep === "string" &&
            item.nextStep.startsWith(serverHandoffIssue)));
        if (result.unresolved.length || kept.length < (prior?.unresolved?.length ?? 0)) {
          const summary = {
            phase: "delivering",
            status: kept.length ? prior.status : result.unresolved.length ? "partial" : "running",
            observations: prior?.observations ?? [],
            unresolved: [...kept, ...result.unresolved],
            cleanup: prior?.cleanup ?? "retained",
          };
          if (summary.observations.length + summary.unresolved.length > 100 ||
              utf8(JSON.stringify(summary)).length > 262144)
            throw new Error("Central summary limit reached. Prior summary retained; see local delivery evidence.");
          await mcp("manage_workflow_run", {
            workflowId: session.workflowId,
            operation: { kind: "record_summary", ...bind(session), summary },
          });
          result.summaryRecorded = true;
        }
      } catch (error) {
        result.summaryRecorded = false;
        result.summaryError = error.code ?? error.message;
        await options.saveOutcome({
          runId: session.runId,
          meta: { stage: "weekly_delivery_summary", effect: "local" },
          state: "failed",
          endedAt: now(),
          result: { reason: result.summaryError },
        });
      }
    }
    return result;
  }

  async function verifyLocalReceipt(
    session,
    intent,
    action,
    operation,
    input,
    path,
  ) {
    const metadata = await mcp("record_workflow_action", {
      workflowId: session.workflowId,
      operation: { kind: "get", actionIds: [intent.actionId] },
    });
    const persisted = metadata.actions.find(
      (item) => item.actionId === intent.actionId,
    );
    if (
      !persisted ||
      persisted.identityHash !== action.identityHash ||
      canonical(persisted.identity) !== canonical(intent.identity)
    )
      throw new Error("Original receipt intent differs");
    if (persisted.state === "confirmed") return persisted.receipt;
    action = persisted;
    await saveLocal(path, {
      ...input,
      intent,
      identityHash: action.identityHash,
    });
    const receipt = await withLease(
      session,
      {
        stage: operation,
        effect: "local",
        factualReceipt: true,
        actionId: intent.actionId,
      },
      async () => {
        const result = await runLocalCommand({
          cmd:
            quote(pythonExecutable) +
            " " +
            quote(options.localScript) +
            " " +
            operation +
            " --input " +
            quote(path),
          max_output_tokens: 30000,
        });
        if (result.exit_code !== 0)
          throw Object.assign(
            new Error("Local readback/transfer verification failed"),
            { toolResult: redactJournal(result) },
          );
        return JSON.parse(result.output);
      },
    );
    if (receipt.actionId !== intent.actionId)
      throw new Error("Local receipt action differs");
    await record(session, receipt, action.state === "unknown");
    return receipt;
  }
  async function cleanupProof(session, actionIds) {
    await mcp("manage_workflow_run", {
      workflowId: session.workflowId,
      operation: { kind: "renew", ...bind(session) },
    });
    let cursor;
    do {
      const status = await mcp("get_workflow_status", {
        workflowId: session.workflowId,
        runId: session.runId,
        limit: 100,
        ...(cursor ? { actionCursor: cursor } : {}),
      });
      if ((status.pendingActions ?? []).some((a) => a.runId === session.runId))
        throw new Error("Unknown/pending action blocks cleanup");
      cursor = status.nextActionCursor;
    } while (cursor);
    const actions = [];
    for (let i = 0; i < actionIds.length; i += 100) {
      const page = await mcp("record_workflow_action", {
        workflowId: session.workflowId,
        operation: { kind: "get", actionIds: actionIds.slice(i, i + 100) },
      });
      actions.push(...page.actions);
    }
    if (
      !actionIds.length ||
      new Set(actionIds).size !== actionIds.length ||
      actions.length !== actionIds.length ||
      actions.some(
        (a) =>
          a.runId !== session.runId ||
          a.state !== "confirmed" ||
          a.receipt?.state !== "confirmed",
      )
    )
      throw new Error("Central confirmed receipts required");
    return {
      schemaVersion: 1,
      workflowId: session.workflowId,
      runId: session.runId,
      checkedAt: now(),
      expiresAt: new Date(Date.now() + 30000).toISOString(),
      actions,
    };
  }
  async function finishedCleanupProof(session) {
    const page = await mcp("get_workflow_status", {
      workflowId: session.workflowId,
      runId: session.runId,
      limit: 100,
    });
    const run = page.runs?.find((item) => item.id === session.runId);
    if (
      page.workflowId !== session.workflowId ||
      !run ||
      run.workflowId !== session.workflowId ||
      run.installationId !== session.installationId ||
      run.status !== "succeeded" ||
      !run.finishedAt ||
      !Array.isArray(run.summary?.unresolved) ||
      (await completeSummary(run)).summary.unresolved.length
    )
      throw new Error("Completed successful central run required for temporary cleanup");

    // A finished run cannot renew. The run-specific inventory covers all pages,
    // including unresolved actions beyond the first workflow-wide pending page.
    const actions = await recoverActions(session, async () => {});
    if (actions.unresolved)
      throw new Error("Unresolved central action blocks temporary cleanup");
    return {
      workflowId: session.workflowId,
      workflowType: page.workflowType,
      runId: session.runId,
      status: run.status,
      finishedAt: run.finishedAt,
      expiresAt: new Date(Date.now() + 30000).toISOString(),
    };
  }
  const summaryPageBytes = 262144;
  const summaryFields = ["observations", "unresolved"];
  const summarySize = (summary) => summary.observations.length + summary.unresolved.length;
  function summaryDigest(summary) {
    const bytes = utf8(canonical(summary));
    if (bytes.length > 32 * 1024 * 1024) throw new Error("Daily summary exceeds 32 MiB");
    return sha256(bytes);
  }
  function splitDailySummary(summary) {
    const empty = { ...summary, observations: [], unresolved: [] };
    const headerBytes = utf8(JSON.stringify(empty)).length;
    const pages = [];
    let page, size;
    for (const field of summaryFields) {
      for (const item of summary[field]) {
        const bytes = utf8(JSON.stringify(item)).length;
        if (bytes + headerBytes > summaryPageBytes)
          throw new Error("Single summary item exceeds page capacity");
        // Count a comma only when extending a nonempty array.
        if (!page || summarySize(page) === 100 ||
            size + bytes + Number(page[field].length > 0) > summaryPageBytes) {
          if (pages.length === 2048) throw new Error("Daily summary exceeds page limit");
          page = { ...empty, observations: [], unresolved: [] };
          pages.push(page);
          size = headerBytes;
        }
        size += bytes + Number(page[field].length > 0);
        page[field].push(item);
      }
    }
    return pages;
  }
  async function readSummaryRun(workflowId, runId, summaryPage) {
    const status = await mcp("get_workflow_status", {
      workflowId, runId, ...(summaryPage ? { summaryPage } : {}),
    });
    const run = status.runs?.[0];
    if (status.workflowId !== workflowId || status.runs?.length !== 1 ||
        run?.workflowId !== workflowId || run.id !== runId || run.runId !== runId)
      throw new Error("Summary readback belongs to a different run");
    return run;
  }
  async function completeSummary(first) {
    if (!first.summaryPage) return first;
    const { workflowId, runId, summaryPage, ...rest } = first;
    const { summaryHash, totalItems } = summaryPage;
    if (!workflowId || !runId || first.id !== runId || !/^[0-9a-f]{64}$/.test(summaryHash) ||
        !Number.isInteger(totalItems) || totalItems < 1 || totalItems > 204800)
      throw new Error("Invalid summary page inventory");
    const summary = { ...first.summary, observations: [], unresolved: [] };
    let row = first;
    for (;;) {
      const meta = row.summaryPage;
      const part = row.summary;
      if (!meta || meta.summaryHash !== summaryHash || meta.totalItems !== totalItems ||
          meta.offset !== summarySize(summary) || row.finishedAt !== first.finishedAt ||
          row.installationId !== first.installationId || row.status !== first.status ||
          !part || summaryFields.some((key) => !Array.isArray(part[key])) ||
          part.phase !== summary.phase || part.status !== summary.status || part.cleanup !== summary.cleanup ||
          !summarySize(part) || summarySize(part) > 100 ||
          (summary.unresolved.length && part.observations.length))
        throw new Error("Inconsistent daily summary page");
      for (const key of summaryFields) summary[key].push(...part[key]);
      const offset = summarySize(summary);
      if (offset > totalItems || meta.nextOffset !== (offset === totalItems ? null : offset))
        throw new Error("Missing or out-of-order daily summary page");
      if (meta.nextOffset === null) break;
      row = await readSummaryRun(workflowId, runId, { summaryHash, offset });
    }
    if (summaryDigest(summary) !== summaryHash)
      throw new Error("Daily summary readback hash mismatch");
    return { ...rest, workflowId, runId, summary };
  }
  async function readSummary({ workflowId, runId }) {
    return completeSummary(await readSummaryRun(workflowId, runId));
  }
  async function writeSummary(session, summary, target) {
    const { workflowId, runId } = session;
    const deferral = session.yieldDaily === true && target === "finish" &&
      summary.status === "needs_attention" && summary.cleanup === "retained" && summary.unresolved?.length;
    if (session.yieldDaily && !deferral) throw new Error("Defer this stalled daily run");
    if (session.snapshot?.attendanceRetrySourceRunId &&
        session.attendanceRetry?.sourceRunId !== session.snapshot.attendanceRetrySourceRunId &&
        !(deferral && !summary.observations.length))
      throw new Error("Missing attendance retry source");
    if (session.attendanceRetry &&
        session.attendanceRetry.observationsHash !== summaryDigest(summary.observations))
      throw new Error("Attendance retry must retain the original business observations");
    const binding = bind(session);
    const send = (kind, body, summaryBatch) => mcp("manage_workflow_run", {
      workflowId, operation: { kind, ...binding, summary: body, ...(summaryBatch ? { summaryBatch } : {}) },
    });
    if (session.snapshot?.workflowType !== "meituan-daily-ingestion" ||
        (summarySize(summary) <= 100 && utf8(JSON.stringify(summary)).length <= summaryPageBytes))
      return send(target, summary);

    const totalItems = summarySize(summary);
    const pages = splitDailySummary(summary);
    const summaryHash = summaryDigest(summary);
    let renewed = Date.now();
    for (const [index, page] of pages.entries()) {
      if (session.leaseLost) throw new Error("Lost lease during summary submission");
      if (Date.now() - renewed >= 30000) {
        await mcp("manage_workflow_run", { workflowId, operation: { kind: "renew", ...binding } });
        renewed = Date.now();
      }
      const batch = { target, summaryHash, totalItems, index, pageCount: pages.length };
      if (index + 1 < pages.length) {
        const ack = await send("record_summary", page, batch);
        if (ack.runId !== runId || canonical(ack.summaryBatch) !== canonical(batch))
          throw new Error("Daily summary page was not acknowledged");
        continue;
      }
      let result;
      try {
        result = await send(target, page, batch);
      } catch (error) {
        // A lost terminal response is not permission to replay finish.
        if (error.code) throw error;
        result = await readSummaryRun(workflowId, runId);
      }
      if (result.workflowId !== workflowId || result.runId !== runId || result.id !== runId)
        throw new Error("Unbound daily summary result");
      const saved = await completeSummary(result);
      if (saved.zeroConflicts?.length && saved.status === "needs_attention" && !saved.finishedAt)
        return saved;
      if (!saved.summary || Boolean(saved.finishedAt) !== (target === "finish") ||
          summaryDigest(saved.summary) !== summaryHash)
        throw new Error("Daily summary was not fully committed");
      return saved;
    }
  }
  async function closeRun(session, summary) {
    if (summary.unresolved?.some(issue => issue.nextStep?.startsWith("[attendance:file] ")) &&
        (!session.snapshot?.lecaiWindow || !attendancePartial(summary) || !summary.observations.length))
      throw new Error("Reconcile the daily evidence before deferring a LeCai export");
    if (session.snapshot?.lecaiWindow && attendancePartial(summary)) {
      if (session.leaseLost) throw new Error("Resume the original run before finish");
      await verifyClosureActions(session);
      try {
        await writeSummary(session, summary, "finish");
      } catch (error) {
        if (error.code) throw error;
        // A timeout can follow a committed finish. Read the same run, never resend.
      }
      const saved = await readSummary(session);
      if (!saved.finishedAt || saved.installationId !== session.installationId ||
          saved.status !== "partial" || summaryDigest(saved.summary) !== summaryDigest(summary))
        throw new Error("Reconcile attendance finish before releasing the local lock");
      return saved;
    }
    const delivery = session.snapshot?.configuration?.wecomDelivery;
    if (summary.status === "succeeded" && delivery?.enabled && delivery.mode === "server") {
      const { run } = await weeklyRunStatus(session);
      verifiedHandoff(run.wecomHandoff, session.weeklyArtifactHash);
      if (run.finishedAt) return run;
    }
    return writeSummary(session, summary, "finish");
  }
  // A failed business date may finish with retained evidence. An uncertain
  // finish, lost lease or permission error must never advance to another run.
  function finishDailyRun(session, summary) {
    return settleDaily(session, summary, false);
  }
  function deferStalledDaily(session) {
    return settleDaily(session, { phase: "finished", status: "needs_attention", cleanup: "retained",
      observations: session.attendanceRetry?.observations ?? [], unresolved: [
        { code: "WORKFLOW_SOURCE_UNAVAILABLE", nextStep: "跨日恢复未取得新进展，保留原件和中央回执，按未完成范围继续核对。" },
      ] }, true);
  }
  function zeroConflictSummary(saved, conflicts) {
    const summary = saved.summary;
    if (saved.status !== "needs_attention" || summary?.status !== "needs_attention" ||
        !conflicts.every(c => summary.observations.some(o => o.status === "incomplete" && !o.zeroSource &&
          o.dataset === c.dataset && o.storeName === c.storeName && o.date === c.date)))
      throw new Error("Reconcile zero conflict evidence before finishing");
    return attentionSummary(summary, "WORKFLOW_SOURCE_MAPPING_CONFLICT",
      "零条观测未通过校验，保留原结果，请核对本机来源、映射与冲突证据。");
  }
  function attentionSummary(summary, code, nextStep) {
    return { ...summary, phase: "finished", status: "needs_attention", cleanup: "retained",
      unresolved: [...summary.unresolved.map(issue => issue.nextStep.startsWith("[attendance:file] ")
        ? { ...issue, nextStep: "请核对乐才文件及本轮其他未决范围。" } : issue), { code, nextStep }] };
  }
  async function settleDaily(session, summary, stalled) {
    if (session.snapshot?.workflowType !== "meituan-daily-ingestion" || session.mode !== "scheduled" ||
        (session.yieldDaily === true) !== stalled || session.leaseLost || session.alreadyCompleted)
      throw new Error("Reconcile daily outcome, lease and authority before finishing");
    bind(session);
    const read = async () => {
      const row = await readSummary(session);
      if (row.installationId !== session.installationId ||
          row.assignmentEpoch !== session.assignmentEpoch ||
          canonical(row.snapshot) !== canonical(session.snapshot))
        throw new Error("Daily finish binding changed");
      return row;
    };
    const prior = await read();
    if (prior.finishedAt) return prior;
    let conflicts = prior.zeroConflicts;
    let outcome = conflicts?.length ? zeroConflictSummary(prior, conflicts) : summary;
    if (stalled && !conflicts?.length && prior.summary && !session.snapshot.attendanceRetrySourceRunId &&
        !session.attendanceRetry)
      outcome = attentionSummary(prior.summary, summary.unresolved[0].code, summary.unresolved[0].nextStep);
    if ((prior.yieldDaily === true) !== stalled)
      throw new Error("Reconcile stalled daily recovery before finishing");
    if (outcome.phase !== "finished" || !Array.isArray(outcome.observations) ||
        !Array.isArray(outcome.unresolved) ||
        !["succeeded", "failed", "partial", "needs_attention", "unknown"].includes(outcome.status) ||
        (outcome.status !== "succeeded" && (!outcome.unresolved.length || outcome.cleanup !== "retained")) ||
        (!stalled && outcome.unresolved.some(issue => !["WORKFLOW_ACTION_UNKNOWN", "WORKFLOW_SOURCE_UNAVAILABLE",
          "WORKFLOW_SOURCE_MAPPING_CONFLICT", "ORDER_SCOPE_CONFLICT", "ORDER_SCOPE_REQUIRED"].includes(issue.code))) ||
        (!stalled && outcome.observations.some(item => item.zeroSource?.confirmConflictHash)))
      throw new Error("Reconcile daily outcome, lease and authority before finishing");
    const { catchUp, window } = session.snapshot;
    if (catchUp && outcome.observations.some(o => o.date !== window.endDate ||
        !catchUp.remaining.some(s => s.dataset === o.dataset && s.storeNames.includes(o.storeName))))
      throw new Error("Observation outside the frozen daily catch-up scope");
    const issues = new Set(outcome.unresolved.map(i => i.actionId));
    await recoverActions(session, async ({ actions }) => {
      for (const action of actions) {
        if (!["intent", "unknown"].includes(action.state)) continue;
        const { actionId, identity } = action;
        if (!stalled && (!issues.has(actionId) || !["unknown", "partial", "needs_attention"].includes(outcome.status)))
          throw new Error("Reconcile and retain the original unknown daily action");
        if (identity?.kind === "upload" && identity.dataset !== "dish_catalog") {
          const link = await findUploadJob(session, actionId);
          const job = link?.job;
          // A receipt conflict refers to a different, previously applied ledger
          // import. Never attest it as this upload and never hold later days.
          if (link?.result !== "receipt_conflict" &&
              ["published", "applied", "failed", "rejected", "cancelled", "expired"].includes(job?.status)) {
            if (!stalled || link.result !== "accepted" || !job.id ||
                !["partition_import", "row_import"].includes(job.kind))
              throw new Error("Record the original terminal upload receipt before finishing");
            const state = ["published", "applied"].includes(job.status) ? "confirmed" : "failed";
            try {
              await record(session, { actionId, state, jobId: job.id, evidence: "service_status",
                verifiedAt: now() }, action.state === "unknown");
              continue;
            } catch (error) {
              // An unverifiable terminal job does not authorize another upload.
              if (error.code !== "WORKFLOW_ACTION_UNKNOWN") throw error;
            }
          }
        }
        if (stalled && !issues.has(actionId)) outcome.unresolved.push({
          code: "WORKFLOW_ACTION_UNKNOWN", actionId, nextStep: "保留原动作和本机文件，核对原回执，禁止重发。",
        });
      }
    });
    for (let attempt = 0; attempt < 2; attempt++) {
      let response, rejection;
      try {
        response = await closeRun(session, outcome);
      } catch (error) {
        rejection = error.code;
        if (rejection && !["WORKFLOW_ACTION_UNKNOWN", "WORKFLOW_SOURCE_MAPPING_CONFLICT"].includes(rejection))
          throw error;
      }
      const saved = await read();
      if (saved.finishedAt && saved.status === outcome.status &&
          summaryDigest(saved.summary) === summaryDigest(outcome))
        return conflicts?.length ? { ...saved, zeroConflicts: conflicts } : saved;
      if (saved.finishedAt || attempt || conflicts?.length)
        throw new Error("Reconcile daily finish before releasing the local lock");
      conflicts = saved.zeroConflicts ?? (response?.runId === session.runId ? response.zeroConflicts : undefined);
      if (conflicts?.length) {
        outcome = zeroConflictSummary(saved, conflicts);
      } else if (rejection === "WORKFLOW_SOURCE_MAPPING_CONFLICT" &&
          outcome.observations.some(o => o.status === "observed_zero") && !session.attendanceRetry) {
        // The rejected transaction did not identify a row. Do not retry its zeroes.
        outcome = attentionSummary(outcome, rejection, "零条观测未提交，请核对本机来源、映射与冲突证据。");
        outcome.observations = outcome.observations.map(o => {
          if (o.status !== "observed_zero") return o;
          const { zeroSource, ...rest } = o;
          return { ...rest, status: "incomplete" };
        });
      } else if (rejection === "WORKFLOW_ACTION_UNKNOWN" &&
          (outcome.status === "succeeded" || attendancePartial(outcome))) {
        outcome = attentionSummary(outcome, rejection, "中央未确认全部范围，请核对门店、日期和原动作回执。");
      } else {
        throw new Error("Reconcile daily finish before releasing the local lock");
      }
    }
  }
  function checkMigrationPolicy(manifest) {
    for (const { configuration } of manifest.workflows) {
      if (configuration.draftNotification?.enabled || configuration.delivery?.enabled)
        throw emailDisabled();
    }
  }
  async function migrate(workflowId, bundle, saved, save) {
    checkMigrationPolicy(bundle.manifest);
    const operate = (operation) =>
      mcp("manage_workflow_installation", { workflowId, operation });
    let state = saved.migration;
    if (!state) {
      // A locally stored legacy preview may predate the configuration-only contract.
      const { workflows, ...manifest } = bundle.manifest;
      state = await operate({
        kind: "migration_preview",
        manifest: {
          ...manifest,
          workflows: workflows.map(({ authorizations, ...workflow }) => workflow),
        },
      });
    }
    saved.migration = state;
    await save(saved);
    if (state.sealedAt) return state;
    for (const page of bundle.pages) {
      state = await operate({
        kind: "migration_append",
        migrationId: state.migrationId,
        expectedVersion: state.version,
        sequence: page.sequence,
        chunk: page.chunk,
        chunkHash: page.chunkHash,
      });
      saved.migration = state;
      await save(saved);
    }
    state = await operate({
      kind: "migration_seal",
      migrationId: state.migrationId,
      expectedVersion: state.version,
      chunkCount: bundle.chunkCount,
      recordCount: bundle.recordCount,
      chunksDigest: bundle.chunksDigest,
    });
    saved.migration = state;
    await save(saved);
    return state; // User reviews returned sealed digest BEFORE validated/imported stages.
  }
  async function advanceMigration(
    workflowId,
    bundle,
    saved,
    stage,
    confirmationDigest,
    save,
  ) {
    let state = saved.migration;
    checkMigrationPolicy(bundle.manifest);
    if (!state || state.confirmationDigest !== confirmationDigest)
      throw new Error("Sealed migration confirmation required");
    do {
      state = await mcp("manage_workflow_installation", {
        workflowId,
        operation: {
          kind: "migration_advance",
          migrationId: state.migrationId,
          sourceSnapshotHash: bundle.manifest.sourceSnapshotHash,
          expectedVersion: state.version,
          stage,
          confirmationDigest,
        },
      });
      saved.migration = state;
      await save(saved);
    } while (state.complete === false);
    return state;
  }
  function canonical(value) {
    if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
    if (value !== null && typeof value === "object")
      return (
        "{" +
        Object.keys(value)
          .filter((k) => value[k] !== undefined)
          .sort()
          .map((k) => JSON.stringify(k) + ":" + canonical(value[k]))
          .join(",") +
        "}"
      );
    return JSON.stringify(value);
  }
  async function verifyMigrationReadback(
    workflowId,
    bundle,
    migrationId,
    savePage,
    onMetadata,
  ) {
    let cursor,
      sequence = 0,
      count = 0,
      chain = "0".repeat(64),
      metadata;
    do {
      const page = await readMigration(workflowId, migrationId, cursor);
      metadata = page;
      if (sequence === 0 && onMetadata) await onMetadata(page);
      if (
        page.sourceSnapshotHash !== bundle.manifest.sourceSnapshotHash ||
        page.chunkCount !== bundle.chunkCount ||
        page.recordCount !== bundle.recordCount ||
        page.chunksDigest !== bundle.chunksDigest
      )
        throw new Error("Migration metadata differs from sealed source");
      for (const part of page.chunks) {
        if (part.sequence !== sequence++)
          throw new Error("Migration readback page missing or repeated");
        const hash = sha256(utf8(canonical(part.chunk)));
        const records = part.chunk.reduce(
          (n, w) =>
            n +
            w.completedActions.length +
            w.unresolved.length +
            (w.recoveryItems?.length ?? 0),
          0,
        );
        if (hash !== part.chunkHash || records > 100)
          throw new Error("Migration readback hash or bound mismatch");
        chain = sha256(utf8(canonical([chain, part.sequence, hash, records])));
        count += records;
        await savePage(part);
      }
      cursor = page.nextCursor;
    } while (cursor !== null && cursor !== undefined);
    if (
      sequence !== bundle.chunkCount ||
      count !== bundle.recordCount ||
      chain !== bundle.chunksDigest
    )
      throw new Error("Migration readback incomplete");
    return {
      verified: true,
      stage: metadata.stage,
      chunkCount: sequence,
      recordCount: count,
      chunksDigest: chain,
    };
  }
  async function restoreMachine(selector, saveState, savePage) {
    if (typeof saveState !== "function" || typeof savePage !== "function")
      throw new Error("Durable restoration callbacks required");
    const current = await getWorkflow(selector);
    const state = {
      schemaVersion: 1,
      workflowId: current.workflowId,
      enterpriseKey: current.enterpriseKey,
      workflowType: current.workflowType,
      configurationVersion: current.version,
      integrationVersion: current.integration.version,
      controlVersion: current.controlVersion,
      assignmentEpoch: current.assignmentEpoch,
      assignedInstallationId: current.assignedInstallationId,
      pendingActionCount: 0,
      pendingMetadataIncomplete: 0,
      actionPages: [],
      migrations: [],
      migrationArchives: [],
      recoveryItemCounts: { open: 0, waived: 0, resolved: 0 },
      completedActionCount: 0,
      restorationComplete: false,
      readyForActivation: false,
    };
    state.configurationRef = await savePage({
      kind: "current_configuration",
      workflowId: current.workflowId,
      data: current,
    });
    await saveState(state);
    let status = compatible(
      await mcp("get_workflow_status", {
        workflowId: current.workflowId,
        limit: 100,
      }),
    );
    if (
      !Array.isArray(status.migrations) ||
      !Array.isArray(status.pendingActions)
    )
      throw new Error("Recovery discovery capability unavailable");
    const installations = status.installations ?? [];
    const assigned = installations.find(
      (i) =>
        i.installationId === current.assignedInstallationId && i.hostSnapshot,
    );
    const latest = installations
      .filter((i) => i.hostSnapshot && i.state !== "revoked")
      .sort(
        (a, b) =>
          Date.parse(b.hostSnapshot.verifiedAt ?? 0) -
          Date.parse(a.hostSnapshot.verifiedAt ?? 0),
      )[0];
    const host = assigned ?? latest;
    if (host) {
      state.hostSnapshot = host.hostSnapshot;
      state.hostSnapshotSource = "current_installation";
    }
    const firstStatus = status,
      seenActions = new Set();
    do {
      const ids = status.pendingActions.map((a) => a.actionId);
      for (const id of ids) {
        if (seenActions.has(id))
          throw new Error("Pending action page repeated");
        seenActions.add(id);
      }
      if (ids.length) {
        const page = await mcp("record_workflow_action", {
          workflowId: current.workflowId,
          operation: { kind: "get", actionIds: ids },
        });
        if (page.actions.length !== ids.length)
          throw new Error("Original action metadata unavailable");
        const actions = page.actions.map((action) => ({
          ...action,
          originalIntent: {
            actionId: action.actionId,
            identity: action.identity,
            ...(action.artifactHash
              ? { artifactHash: action.artifactHash }
              : {}),
            ...(action.correlationMarker
              ? { correlationMarker: action.correlationMarker }
              : {}),
          },
        }));
        state.pendingActionCount += actions.filter(
          (a) => a.state === "intent" || a.state === "unknown",
        ).length;
        state.pendingMetadataIncomplete += actions.filter(
          (a) =>
            ["email", "review_publish", "wecom"].includes(a.identity.kind) &&
            (!a.artifactHash || !a.correlationMarker),
        ).length;
        state.actionPages.push(
          await savePage({
            kind: "pending_actions",
            workflowId: current.workflowId,
            index: state.actionPages.length,
            actions,
          }),
        );
        await saveState(state);
      }
      if (!status.nextActionCursor) break;
      status = compatible(
        await mcp("get_workflow_status", {
          workflowId: current.workflowId,
          limit: 100,
          actionCursor: status.nextActionCursor,
        }),
      );
    } while (true);
    status = firstStatus;
    const seenMigrations = new Set();
    do {
      for (const migration of status.migrations) {
        if (
          seenMigrations.has(migration.migrationId) ||
          !migration.workflowIds.includes(current.workflowId)
        )
          throw new Error("Invalid migration discovery membership/page");
        seenMigrations.add(migration.migrationId);
        state.migrations.push(migration);
      }
      if (!status.nextMigrationCursor) break;
      status = compatible(
        await mcp("get_workflow_status", {
          workflowId: current.workflowId,
          limit: 100,
          migrationCursor: status.nextMigrationCursor,
        }),
      );
    } while (true);
    state.migrations.sort(
      (a, b) =>
        b.targetVersion - a.targetVersion ||
        Date.parse(b.createdAt) - Date.parse(a.createdAt),
    );
    const recoveredIds = new Set(),
      completedIds = new Set();
    for (const migration of state.migrations.filter((m) =>
      ["imported", "host_switched", "verified"].includes(m.stage),
    )) {
      const archive = {
        migrationId: migration.migrationId,
        pageCount: 0,
        recordCount: migration.recordCount,
        chunksDigest: migration.chunksDigest,
      };
      const verified = await verifyMigrationReadback(
        current.workflowId,
        {
          manifest: { sourceSnapshotHash: migration.sourceSnapshotHash },
          chunkCount: migration.chunkCount,
          recordCount: migration.recordCount,
          chunksDigest: migration.chunksDigest,
        },
        migration.migrationId,
        async (part) => {
          const ref = await savePage({
            kind: "migration_chunk",
            workflowId: current.workflowId,
            migrationId: migration.migrationId,
            ...part,
          });
          archive.firstPageRef ??= ref;
          archive.pageCount++;
          for (const item of part.chunk.filter(
            (w) => w.workflowId === current.workflowId,
          )) {
            for (const complete of item.completedActions) {
              if (!completedIds.has(complete.intent.actionId)) {
                completedIds.add(complete.intent.actionId);
                state.completedActionCount++;
              }
            }
            for (const recovery of item.recoveryItems ?? []) {
              if (!recoveredIds.has(recovery.itemId)) {
                recoveredIds.add(recovery.itemId);
                state.recoveryItemCounts[recovery.disposition]++;
              }
            }
          }
          await saveState(state);
        },
        async (metadata) => {
          const snapshot = metadata.manifest.workflows.find(
            (w) => w.workflowId === current.workflowId,
          );
          if (!snapshot) throw new Error("Migration omitted selected workflow");
          if (!state.hostSnapshot) {
            state.hostSnapshot = snapshot.hostSnapshot;
            state.hostSnapshotSource = "historical_migration";
          }
        },
      );
      archive.verified = verified.verified;
      state.migrationArchives.push(archive);
      await saveState(state);
    }
    state.restorationComplete = true;
    await saveState(state);
    return state; // Configuration/migration recovery never enables a host or replays an action.
  }
  async function readMigration(workflowId, migrationId, cursor) {
    return mcp("manage_workflow_installation", {
      workflowId,
      operation: {
        kind: "migration_get",
        migrationId,
        limit: 1,
        ...(cursor ? { cursor } : {}),
      },
    });
  }
  return {
    unwrap,
    saveLocal,
    prepareWorkspace,
    readHost: readHostDefinition,
    install,
    setHostState,
    activate,
    ensureRunReadiness,
    openRun,
    recoverRun,
    nextDailyRun,
    beginGoal,
    completeGoal,
    recoverActions,
    withLease,
    check,
    claim,
    record,
    queryJobHistory,
    queryImportReceipt,
    linkedUploadArgs,
    submitAttendance,
    reconcileAttendance,
    submitMenu,
    resumeCatalog,
    reconcileMenu,
    findUploadJob,
    syncJobHistory,
    handoffReview,
    deliverWeeklyReport,
    refreshWecom,
    refreshLecai,
    probeWecom: (input) => localWecom(input, "probe"),
    prepareWecomBot: (input) => localWecom(input, "add_bot"),
    closeRun,
    finishDailyRun,
    deferStalledDaily,
    recordSummary: (session, summary) => writeSummary(session, summary, "record_summary"),
    readSummary,
    cleanupProof,
    finishedCleanupProof,
    migrate,
    advanceMigration,
    readMigration,
    verifyMigrationReadback,
    restoreMachine,
    confirmReviewSync: (session, intent, action, paths) =>
      verifyLocalReceipt(
        session,
        intent,
        action,
        "review-sync-proof",
        { planPath: paths.planPath, readbackPaths: paths.readbackPaths },
        paths.proofInputPath,
      ),
    confirmDownload: (session, intent, action, input) =>
      verifyLocalReceipt(
        session,
        intent,
        action,
        "download-proof",
        {
          response: input.response,
          launcherVersion: input.launcherVersion,
          ...(input.requestId ? { requestId: input.requestId } : {}),
        },
        input.proofInputPath,
      ),
    getWorkflow,
    discover: async (input) =>
      compatible(
        await mcp("query_enterprise_workflows", {
          query: { ...input, mode: "list" },
        }),
      ),
    installation: (workflowId, operation) =>
      mcp("manage_workflow_installation", { workflowId, operation }),
    status: (input) => mcp("get_workflow_status", input),
    archive: (input) => call(names.archive, { ...input, archived: true }),
  };
});
