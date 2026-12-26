"""Local CLI for the DSH daily collection exercise.

No command here calls a service, opens a browser window or schedules anything.
Read-only host observations are supplied by the caller as JSON (for example the
result of ``cua.getCapabilities()`` and ``cua.listApps()`` in ``cua_run_code``).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import sys
import time

from . import cleanup as cleanup_mod
from . import inputs, journal, plan as plan_mod, readback, workspace, reconcile
from .budget import Budget
from .util import DailyError, read_json, atomic_write_json, digest


def emit(value, code=0):
    print(json.dumps(value, ensure_ascii=False))
    return code


def host_capabilities(document) -> dict:
    """Interpret a read-only capability snapshot captured in cua_run_code."""
    if not isinstance(document, dict):
        raise DailyError("host_capabilities_invalid")
    caps = document.get("capabilities") if "capabilities" in document else document
    if not isinstance(caps, dict):
        raise DailyError("host_capabilities_invalid")
    problems = []
    warnings = []
    permissions = caps.get("permissions") or {}
    if caps.get("platform") != "macos":
        problems.append("host_platform_not_macos")
    if permissions.get("accessibility") is not True:
        problems.append("accessibility_permission_missing")
    if permissions.get("screenRecording") is not True:
        problems.append("screen_recording_permission_missing")
    if caps.get("sessionLocked") is True:
        problems.append("desktop_session_locked")
    if caps.get("sessionLocked") is not False:
        problems.append("desktop_lock_unknown")
    if caps.get("systemInput") is not True:
        warnings.append("system_input_unavailable_or_unverified")
    if caps.get("browser") is False:
        warnings.append("no_builtin_browser_api_use_cua_window")
    apps = document.get("apps") if isinstance(document, dict) else None
    candidates = []
    if isinstance(apps, list):
        candidates = [row for row in apps if isinstance(row, dict) and (
            row.get("id") == "com.google.Chrome" or
            str(row.get("displayName", "")).lower().find("chrome") >= 0 or
            str(row.get("displayName", "")).lower().find("safari") >= 0)]
        if not candidates:
            warnings.append("no_browser_app_in_snapshot")
    return {
        "ok": not problems, "problems": problems, "warnings": warnings,
        "platform": caps.get("platform"), "systemInput": caps.get("systemInput"),
        "sessionLocked": caps.get("sessionLocked"), "browser": caps.get("browser"),
        "keyboard": caps.get("keyboard"), "browserCandidates": candidates,
    }


def cmd_preflight(args):
    result = {"ok": True, "mode": "preflight", "problems": [], "warnings": []}
    py = platform.python_version()
    result["python"] = py
    if sys.version_info < (3, 11):
        result["problems"].append("python_3_11_required")
    try:
        import openpyxl
        result["openpyxl"] = openpyxl.__version__
        if not (3, 1) <= tuple(int(x) for x in openpyxl.__version__.split(".")[:2]) < (4, 0):
            result["problems"].append("openpyxl_3_1_required")
    except ImportError:
        result["problems"].append("openpyxl_missing")
    try:
        result["workspace"] = workspace.verify_workspace(args.workspace, cwd=os.getcwd())
    except DailyError as error:
        result["problems"].append("workspace:" + error.code)
    if args.private_root:
        try:
            workspace.check_private_root(args.private_root, args.workspace)
            result["privateRoot"] = "ok"
        except DailyError as error:
            result["problems"].append("private_root:" + error.code)
    if args.host_caps:
        try:
            host = host_capabilities(read_json(args.host_caps))
            result["host"] = host
            result["problems"].extend(host["problems"])
            result["warnings"].extend(host["warnings"])
        except DailyError as error:
            result["problems"].append("host:" + error.code)
    try:
        plan_mod.shared_modules()
    except DailyError as error:
        result["problems"].append("workflow_scripts:" + error.code)
    result["ok"] = not result["problems"]
    return emit(result, 0 if result["ok"] else 2)


def cmd_init(args):
    try:
        workspace.verify_workspace(args.workspace, cwd=os.getcwd())
        frozen = inputs.validate(read_json(args.input))
        frozen = inputs.check_frozen(frozen)
        plan = plan_mod.build(frozen)
    except DailyError as error:
        return emit(error.as_dict(), 2)
    try:
        created = workspace.init_run(
            args.private_root, args.workspace, frozen, plan,
            budget_seconds=args.budget_seconds, now=time.time())
    except DailyError as error:
        return emit(error.as_dict(), 2)
    run_dir = Path(created["runDir"])
    with workspace.run_lock(run_dir):
        init_result = journal.init_items(run_dir, plan, time.time())
    return emit({
        "ok": True, "mode": "readonly_local_drill", "runDir": str(run_dir),
        "runId": created["run"]["runId"], "created": created["created"],
        "resumed": created["resumed"], "counts": plan["counts"],
        "versions": plan["versions"], "planDigest": plan["planDigest"],
        "items": init_result, "deadlineEpoch": created["run"]["deadlineEpoch"],
        "outOfScopeStages": plan["outOfScopeStages"],
    })


def _open(args):
    run_dir, document, frozen, plan = workspace.open_run(args.run_dir, workspace=os.getcwd())
    return Path(run_dir), document, frozen, plan


def _summary(args):
    run_dir, document, frozen, plan = _open(args)
    return run_dir, document, plan, journal.summarize(run_dir, plan)


def cmd_status(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            run_dir, document, plan, summary = _summary(args)
            left = cleanup_mod.disk_report(run_dir)
            budget = Budget(document)
            is_open = document["state"] == "open"
            return emit({
                "ok": True, "mode": "readonly_local_drill", "runId": document["runId"],
                "state": document["state"], "counts": summary["counts"],
                "balanced": summary["balanced"], "total": summary["total"],
                "intermediate": summary["intermediate"], "leftovers": left,
                "remainingSeconds": round(budget.remaining(), 1) if is_open else 0,
                "planCounts": plan["counts"], "adapters": sorted({i["dataset"] for i in plan["items"]
                                    if i["adapterState"] == "available"}),
                "scopeIds": summary["scopeIds"],
            })
    except DailyError as error:
        return emit(error.as_dict(), 2)


def _budget_begin(args):
    run_dir, document, _frozen, _plan = _open(args)
    if document["state"] != "open" or (run_dir / "CANCEL").exists():
        raise DailyError("run_stopped")
    budget = Budget(document)
    with budget:
        budget.require_input()
        if args.command == "dispatch" and budget.remaining() < 60:
            raise DailyError("capture_budget")


def cmd_begin(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            _budget_begin(args)
            record = journal.begin(args.run_dir, args.scope, now=time.time(), note=args.note)
        return emit({"ok": True, "scopeId": record["scopeId"], "state": record["state"],
                     "attempts": record["attempts"], "startedAt": record["startedAt"]})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_dispatch(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            _budget_begin(args)
            if args.scope == "business":
                last = journal.load_item(args.run_dir, args.scope)["history"][-1]
                if last["action"] != "note:query_checked" or not last["ready"]:
                    raise DailyError("business_readback_required")
            record = journal.register_export(args.run_dir, args.scope,
                                             export_id=args.export_id, now=time.time())
        return emit({"ok": True, "scopeId": record["scopeId"], "state": record["state"],
                     "exportId": record["exportId"]})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_unknown(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            record = journal.unknown(args.run_dir, args.scope, now=time.time(), reason=args.reason)
        return emit({"ok": True, "scopeId": record["scopeId"], "state": record["state"]})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_block(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            record = journal.block(args.run_dir, args.scope, now=time.time(),
                                   code=args.code, reason=args.reason)
        return emit({"ok": True, "scopeId": record["scopeId"], "state": record["state"],
                     "blocked": record["blocked"]})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_capture(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            receipt = cleanup_mod.accept_capture(
                args.run_dir, args.scope, args.source, args.filename,
                expected_sha256=args.sha256)
        return emit({"ok": True, "receipt": receipt})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_verify(args):
    with workspace.run_lock(Path(args.run_dir)):
        run, _, frozen, plan = _open(args)
        result = reconcile.verify_scope(run, frozen, plan, args.scope, args.file,
                                        read_json(args.observation))
    return emit(result, 0 if result["ok"] else 2)


def cmd_adopt(args):
    try:
        proof = read_json(args.proof)
        with workspace.run_lock(Path(args.run_dir)):
            receipt = cleanup_mod.adopt_stray(
                args.run_dir, args.scope, args.source, args.filename,
                expected_sha256=args.sha256, proof=proof)
        return emit({"ok": True, "receipt": receipt})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_cleanup(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            result = cleanup_mod.cleanup(args.run_dir, confirmed=args.confirmed)
        return emit({"ok": True, **result})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_close(args):
    try:
        with workspace.run_lock(Path(args.run_dir)):
            _run_dir, _document, _frozen, plan = _open(args)
            summary = journal.summarize(args.run_dir, plan)
            document = workspace.close_run(args.run_dir)
        return emit({"ok": True, "state": document["state"], "counts": summary["counts"],
                     "balanced": summary["balanced"]})
    except DailyError as error:
        return emit(error.as_dict(), 2)


def cmd_readback(args):
    """Validate a semantic readback JSON; never dispatches an input."""
    try:
        _run_dir, _document, frozen, plan = _open(args)
        item = next((row for row in plan["items"] if row["scopeId"] == args.scope), None)
        if item is None or item["dataset"] != "business":
            raise DailyError("business_scope_not_found")
        baseline = read_json(args.expect)
        expected = readback.expectation(frozen, item, baseline)
        observed = read_json(args.input)
        outcome = readback.evaluate(expected, observed)
        with workspace.run_lock(_run_dir):
            if journal.load_item(_run_dir, args.scope)["state"] != "in_progress":
                raise DailyError("begin_required_before_readback")
            proof = {"baseline": baseline, "readback": observed, "scopeHash": item["scopeHash"]}
            key = digest(proof)
            atomic_write_json(_run_dir / "evidence" / (key + ".json"), proof)
            journal.note(_run_dir, args.scope, now=time.time(), kind="query_checked",
                         ready=outcome["readyToExport"], proof=key)
        return emit({"ok": outcome["ok"], **outcome}, 0 if outcome["ok"] else 2)
    except DailyError as error:
        return emit(error.as_dict(), 2)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("preflight")
    p.add_argument("--workspace", default=os.getcwd())
    p.add_argument("--private-root")
    p.add_argument("--host-caps", help="JSON captured read-only from cua.getCapabilities()")
    p.set_defaults(func=cmd_preflight)

    p = sub.add_parser("init")
    p.add_argument("--workspace", required=True)
    p.add_argument("--private-root", required=True)
    p.add_argument("--input", required=True)
    p.add_argument("--budget-seconds", type=float, default=5400)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("status")
    p.add_argument("--run-dir", required=True)
    p.set_defaults(func=cmd_status)

    for name, func in (("begin", cmd_begin),):
        p = sub.add_parser(name)
        p.add_argument("--run-dir", required=True)
        p.add_argument("--scope", required=True)
        p.add_argument("--note")
        p.set_defaults(func=func)
    p = sub.add_parser("dispatch")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--export-id", required=True)
    p.set_defaults(func=cmd_dispatch)
    p = sub.add_parser("unknown")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--reason", required=True)
    p.set_defaults(func=cmd_unknown)
    p = sub.add_parser("block")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--reason", required=True)
    p.set_defaults(func=cmd_block)
    p = sub.add_parser("capture")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--filename", required=True)
    p.add_argument("--sha256")
    p.set_defaults(func=cmd_capture)
    p = sub.add_parser("verify")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--observation", required=True)
    p.add_argument("--file", help="Captured original, omit only for a proven empty query")
    p.set_defaults(func=cmd_verify)
    p = sub.add_parser("adopt")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--filename", required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--proof", required=True)
    p.set_defaults(func=cmd_adopt)
    p = sub.add_parser("cleanup")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--confirmed", action="store_true")
    p.set_defaults(func=cmd_cleanup)
    p = sub.add_parser("close")
    p.add_argument("--run-dir", required=True)
    p.set_defaults(func=cmd_close)
    p = sub.add_parser("readback")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--input", required=True)
    p.add_argument("--expect", required=True)
    p.set_defaults(func=cmd_readback)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if hasattr(args, "run_dir"):
            _open(args)
            if args.command in {"capture", "adopt"}:
                record = journal.load_item(args.run_dir, args.scope)
                if not record["exportId"] or record["state"] not in {"unknown", "awaiting_download"}:
                    raise DailyError("export_required")
        return args.func(args)
    except DailyError as error:
        return emit(error.as_dict(), 2)
    except (OSError, ValueError, TypeError, KeyError):
        return emit({"ok": False, "code": "invalid_input_or_file"}, 2)
    except KeyboardInterrupt:
        return emit({"ok": False, "code": "cancelled"}, 130)


if __name__ == "__main__":
    raise SystemExit(main())
