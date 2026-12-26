// Local input fence. This covers cooperating adapters only, never the whole host.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { performance } from "node:perf_hooks";

export function runPermit(directory, expectedRunId, stopAtMs) {
  const read = () => JSON.parse(readFileSync(join(directory, "run.json"), "utf8"));
  const initial = read();
  const deadline = Math.min(initial.deadlineEpoch * 1000, stopAtMs);
  const until = performance.now() + deadline - Date.now();
  return () => {
    try {
      const run = read();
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
