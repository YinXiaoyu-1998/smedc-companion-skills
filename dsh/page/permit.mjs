// This is a local fence for cooperating adapters, not a host-wide permission.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { performance } from "node:perf_hooks";
import { createHash } from "node:crypto";

export function runPermit(directory, expectedRunId, stopAtMs, scopeId) {
  const read = (path) => JSON.parse(readFileSync(join(directory, path), "utf8"));
  const initial = read("run.json");
  const deadline = Math.min(initial.deadlineEpoch * 1000, stopAtMs);
  const until = performance.now() + deadline - Date.now();
  const key = createHash("sha256").update(JSON.stringify({scopeId})).digest("hex").slice(0, 24);
  const scope = read("plan.json").items.find(item => item.scopeId === scopeId);
  return (control) => {
    try {
      const run = read("run.json");
      const item = read(join("items", key + ".json"));
      if (!scopeId || !scope?.local || scope.planState !== "ready" ||
          item.scopeId !== scopeId || !scope.scopeHash || scope.scopeHash !== item.scopeHash ||
          !["in_progress", "awaiting_download"].includes(item.state)) return false;
      const name = control?.name?.trim() ?? "";
      const download = /^(导出|download 导出|批量导出单据明细|下载|保存|Save|存储)$/.test(name);
      if (download && !(item.state === "awaiting_download" && item.exportId)) return false;
      return Boolean(expectedRunId) && run.runId === expectedRunId &&
        run.bindingDigest === initial.bindingDigest && run.revision === initial.revision &&
        run.state === "open" && run.localOnly === true && run.uploaded === false &&
        run.mode === "readonly_local_drill" && !existsSync(join(directory, "CANCEL")) &&
        Date.now() < deadline && performance.now() < until;
    } catch {
      return false;
    }
  };
}
