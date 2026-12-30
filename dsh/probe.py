"""Isolated DSH acceptance. Never starts a business run or modifies a schedule."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
import time

from dsh.business import verify
from dsh.download import Download, Observation, Target, accept_file
from dsh.guard import Guard


def lease_trial(seconds):
    """An actual blocking wait with a local renewal simulator; no network calls."""
    if not 1 <= seconds <= 300:
        raise ValueError("duration_out_of_range")
    start = time.monotonic()
    ticks = []

    def renew():
        ticks.append(round(time.monotonic() - start, 3))
        return True

    guard = Guard(time.time() + seconds + 15, renew)
    with guard:
        guard.stop.wait(seconds)
        live = guard.allowed()
    return {"ok": live and len(ticks) >= (seconds - 1) // guard.interval,
            "mode": "local_simulation", "seconds": round(time.monotonic() - start, 3),
            "renewalsAt": ticks, "closed": not guard.allowed()}


def verify_download(source, destination, expected):
    """One private copy, one independent readback. Only the combined result can pass."""
    try:
        baseline = json.loads(expected.read_text(encoding="utf-8"))
        receipt = accept_file(source, destination)
    except (ValueError, OSError, RecursionError):
        return {"ok": False, "mode": "readback", "codes": ["STAGING_FAILED"]}
    check = verify(destination, baseline)
    if check["sha256"] != receipt["sha256"]:
        check.update(ok=False, status="rejected")
        check["codes"].append("CHECKSUM_MISMATCH")
    return {**check, "mode": "readback", "bytes": receipt["bytes"]}


def replay():
    from dsh.tests.business_fixture import generate

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        expected = generate(root / "samples")
        samples = {}
        for path in sorted((root / "samples").glob("*.xlsx")):
            report = verify(path, expected)
            samples[path.stem] = report
        now = [0]
        clock = lambda: now[0]
        ticks = []
        actions = []
        target = Target("probe", "isolated", "synthetic-business")
        guard = Guard(180, lambda: ticks.append(clock()) is None, wall=clock, monotonic=clock)

        class ReplayPort:
            event = Observation(target, "export")

            def observe(self):
                return self.event

            def capture(self, event, path, wait_seconds):
                self.incoming = path
                return wait_seconds == 45

            def dispatch(self, event, method, deadline, permit):
                if self.observe() != event or not permit():
                    raise RuntimeError("stale_input")
                actions.append(event.kind)
                return "dispatched"

        def resume():
            return Download(root, target, "export.xlsx", 180, clock=clock)

        host = ReplayPort()
        port = guard.wrap(host)
        resume().step(port)
        for instant in (30, 60, 90, 120, 150):
            now[0] = instant
            guard.tick()
        # An identical observation after restart must not cause another click.
        restart = resume().step(port)
        host.event = Observation(target, "save", panel="native")
        now[0] = 180
        stopped = resume().step(port)
        # A late file can be checked without a fresh dispatch.
        host.event = Observation(target, "complete")
        host.incoming.write_bytes((root / "samples/complete.xlsx").read_bytes())
        receipt = resume().step(port)
        check = verify(resume().dest, expected)
        expected_codes = {"missing-stores": "STORE_SET_MISMATCH", "missing-column": "MISSING_COLUMN",
                          "empty": "EMPTY_REPORT", "duplicate": "DUPLICATE_ROW"}
        ok = (all(code in samples[name]["codes"] for name, code in expected_codes.items())
              and check["ok"] and receipt["sha256"] == check["sha256"]
              and restart == "unknown" and stopped == "expired" and not guard.allowed()
              and ticks == [30, 60, 90, 120, 150] and actions == ["export"])
        return {"mode": "synthetic", "ok": ok, "samples": samples, "clicks": dict(Counter(actions)),
                "renewalsAt": ticks, "onRestart": restart, "atCutoff": stopped,
                "lateFileVerified": check["ok"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait-seconds", type=int, help="Exercise the heartbeat in real time (1–300 s)")
    parser.add_argument("--source", type=Path, help="Completed original XLSX")
    parser.add_argument("--dest", type=Path, help="New file in an existing private directory")
    parser.add_argument("--expect", type=Path, help="Independently verified baseline JSON")
    args = parser.parse_args()
    files = (args.source, args.dest, args.expect)
    if any(files):
        if not all(files) or args.wait_seconds is not None:
            parser.error("supply --source, --dest and --expect together without a timer")
        outcome = verify_download(*files)
    else:
        outcome = replay() if args.wait_seconds is None else lease_trial(args.wait_seconds)
    print(json.dumps(outcome))
    raise SystemExit(0 if outcome["ok"] else 2)
