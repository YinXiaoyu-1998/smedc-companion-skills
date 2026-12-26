"""Worktree and private-run directory checks for the DSH daily exercise.

A run is a directory outside the checkout.  It has one owner, one frozen
binding, a unique name and an exclusive file lock.  No symlink is followed and
no existing file is replaced.
"""

from __future__ import annotations

from contextlib import contextmanager
import datetime as _dt
import fcntl
import math
import os
from pathlib import Path
import secrets
import subprocess

from .util import (DailyError, atomic_write_json, digest, ensure_private_dir,
                   physical, private_dir, read_json, within)

RUN_FILE = "run.json"
FROZEN_FILE = "frozen.json"
PLAN_FILE = "plan.json"
SUBDIRS = ("incoming", "verified", "evidence", "items", "cleanup", "retained")
LOCK_FILE = ".lock"
PRIVATE_NAMESPACE = "smedc-dsh-daily"


def git_output(workspace: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", "-C", str(workspace), *args], capture_output=True, text=True,
            timeout=20, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DailyError("git_unavailable") from error
    if completed.returncode != 0:
        raise DailyError("workspace_not_git")
    return completed.stdout.strip()


def verify_workspace(workspace, *, cwd=None) -> dict:
    """Fail unless the given directory is the real git top-level of this call."""
    given = physical(workspace)
    if not given.is_dir():
        raise DailyError("workspace_not_directory")
    if cwd is not None and physical(cwd) != given:
        raise DailyError("workspace_cwd_mismatch")
    top = Path(git_output(given, "rev-parse", "--show-toplevel")).resolve()
    if top != given:
        raise DailyError("workspace_not_toplevel")
    if git_output(given, "rev-parse", "--is-inside-work-tree") != "true":
        raise DailyError("workspace_not_worktree")
    head = git_output(given, "rev-parse", "HEAD")
    branch = git_output(given, "rev-parse", "--abbrev-ref", "HEAD")
    return {"workspace": str(given), "head": head, "branch": branch}


def check_private_root(private_root, workspace) -> Path:
    root = private_dir(private_root)
    workspace = physical(workspace)
    if root == workspace or within(root, workspace) or within(workspace, root):
        raise DailyError("private_root_not_outside_workspace")
    return root


def run_namespace(private_root: Path) -> Path:
    return ensure_private_dir(Path(private_root) / PRIVATE_NAMESPACE)


def _run_dirs(private_root: Path):
    namespace = run_namespace(private_root)
    for entry in sorted(namespace.iterdir(), key=lambda item: item.name):
        if entry.is_symlink() or not entry.is_dir():
            continue
        run_file = entry / RUN_FILE
        if run_file.is_file() and not run_file.is_symlink():
            yield entry


def binding_digest(workspace, frozen_digest: str) -> str:
    return digest({"workspace": str(workspace), "frozenDigest": frozen_digest})


@contextmanager
def run_lock(run_dir: Path):
    """The CLI holds this lock for every state-changing or reconciling call."""
    path = Path(run_dir) / LOCK_FILE
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError as error:
        raise DailyError("run_lock_unavailable") from error
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise DailyError("run_locked") from error
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def init_run(private_root, workspace, frozen, plan, *, budget_seconds=5400,
             now=None) -> dict:
    """Create one unique run, or resume the existing one with the same binding."""
    workspace_path = physical(workspace)
    private_root = check_private_root(private_root, workspace_path)
    run_namespace(private_root)  # creates under the caller's private root
    if not isinstance(budget_seconds, (int, float)) or not math.isfinite(budget_seconds) or budget_seconds <= 0:
        raise DailyError("budget_invalid")
    now = float(now if now is not None else _dt.datetime.now().timestamp())
    wanted = binding_digest(workspace_path, frozen["frozenDigest"])

    for candidate in _run_dirs(private_root):
        try:
            document = read_json(candidate / RUN_FILE)
        except DailyError:
            continue
        if (document.get("bindingDigest") == wanted
                and document.get("state") == "open"):
            with run_lock(candidate):
                _assert_run(candidate, document, workspace_path, frozen)
            return {"created": False, "resumed": True, "runDir": str(candidate),
                    "run": document}

    run_id = "daily-" + _dt.datetime.fromtimestamp(now, _dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") \
             + "-" + secrets.token_hex(4)
    path = run_namespace(private_root) / run_id
    try:
        path.mkdir(mode=0o700)
    except FileExistsError as error:
        raise DailyError("run_id_collision") from error
    path = private_dir(path)
    for name in SUBDIRS:
        ensure_private_dir(path / name)
    document = {
        "schemaVersion": 1,
        "runId": run_id,
        "createdAt": now,
        "createdAtIso": _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "workspace": str(workspace_path),
        "revision": git_output(workspace_path, "rev-parse", "HEAD"),
        "privateRoot": str(private_root),
        "bindingDigest": wanted,
        "frozenDigest": frozen["frozenDigest"],
        "workflowId": frozen["workflowId"],
        "workflowRunId": frozen["runId"],
        "budgetSeconds": float(budget_seconds),
        "deadlineEpoch": now + float(budget_seconds),
        "state": "open",
        "mode": "readonly_local_drill",
        "localOnly": True,
        "uploaded": False,
        "planDigest": plan["planDigest"],
    }
    atomic_write_json(path / FROZEN_FILE, frozen)
    atomic_write_json(path / PLAN_FILE, plan)
    atomic_write_json(path / RUN_FILE, document)
    return {"created": True, "resumed": False, "runDir": str(path), "run": document}


def _assert_run(run_dir: Path, document: dict, workspace: Path, frozen: dict) -> None:
    if document.get("schemaVersion") != 1:
        raise DailyError("run_document_invalid")
    if document.get("workspace") != str(workspace):
        raise DailyError("run_workspace_mismatch")
    if document.get("frozenDigest") != frozen["frozenDigest"]:
        raise DailyError("run_frozen_mismatch")
    stored = read_json(run_dir / FROZEN_FILE)
    if stored.get("frozenDigest") != frozen["frozenDigest"]:
        raise DailyError("run_frozen_mismatch")
    if document.get("bindingDigest") != binding_digest(workspace, frozen["frozenDigest"]):
        raise DailyError("run_binding_mismatch")
    if document.get("privateRoot") != str(Path(run_dir).parent.parent):
        raise DailyError("run_private_root_mismatch")
    for name in SUBDIRS:
        private_dir(run_dir / name)


def open_run(run_dir, *, workspace=None) -> tuple[Path, dict, dict, dict]:
    """Return run path, run document, frozen document and plan after checks."""
    run_dir = physical(run_dir)
    document = read_json(run_dir / RUN_FILE)
    frozen = read_json(run_dir / FROZEN_FILE)
    plan = read_json(run_dir / PLAN_FILE)
    if document.get("state") not in ("open", "closed"):
        raise DailyError("run_state_invalid")
    if document.get("mode") != "readonly_local_drill" or document.get("uploaded") is not False:
        raise DailyError("run_mode_invalid")
    workspace_path = Path(document["workspace"])
    from .inputs import check_frozen
    from .plan import build
    if verify_workspace(workspace_path, cwd=workspace)["head"] != document.get("revision"):
        raise DailyError("run_revision_changed")
    if run_dir.name != document["runId"] or run_dir.parent.name != PRIVATE_NAMESPACE:
        raise DailyError("run_directory_mismatch")
    if build(check_frozen(frozen)) != plan:
        raise DailyError("run_plan_mismatch")
    if document.get("bindingDigest") != binding_digest(workspace_path, frozen["frozenDigest"]):
        raise DailyError("run_binding_mismatch")
    if plan.get("frozenDigest") != frozen["frozenDigest"] or plan.get("planDigest") != document.get("planDigest"):
        raise DailyError("run_plan_mismatch")
    if document.get("privateRoot") != str(run_dir.parent.parent):
        raise DailyError("run_private_root_mismatch")
    for name in SUBDIRS:
        private_dir(run_dir / name)
    return run_dir, document, frozen, plan


def close_run(run_dir) -> dict:
    """Mark this local exercise closed.  It never touches a scheduler."""
    document = read_json(Path(run_dir) / RUN_FILE)
    if document.get("state") == "closed":
        return document
    document["state"] = "closed"
    document["closedAt"] = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    atomic_write_json(Path(run_dir) / RUN_FILE, document)
    return document
