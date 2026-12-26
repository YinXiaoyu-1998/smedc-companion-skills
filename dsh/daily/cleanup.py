"""File ownership, stray-capture adoption and bounded cleanup.

Download copies are never guessed from age, name prefix or "newest file".
Every cleanable file has a ledger entry tied to this run, this scope, a hash
and an inode stamp.  A file already owned by another run is rejected rather
than adopted, overwritten or deleted.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from dsh.download import accept_file

from .util import (DailyError, private_dir, physical, atomic_write_json, digest, file_sha256,
                   file_stamp, read_json, stamp_matches, within)

LEDGER = Path("cleanup") / "ledger.json"


def _new_ledger():
    return {"schemaVersion": 1, "files": []}


def load_ledger(run_dir) -> dict:
    path = Path(run_dir) / LEDGER
    if not path.exists():
        return _new_ledger()
    ledger = read_json(path)
    if not isinstance(ledger, dict) or ledger.get("schemaVersion") != 1 or not isinstance(ledger.get("files"), list):
        raise DailyError("ledger_invalid")
    return ledger


def _save_ledger(run_dir, ledger):
    atomic_write_json(Path(run_dir) / LEDGER, ledger)


def _entry_id(run_doc, path, scope_id):
    return digest({"runId": run_doc["runId"], "path": str(path), "scopeId": scope_id})[:24]


def _add(ledger, entry):
    for existing in ledger["files"]:
        if existing.get("id") == entry.get("id"):
            raise DailyError("ledger_entry_exists")
    ledger["files"].append(entry)


def _owned_elsewhere(run_dir, path) -> bool:
    """Scan sibling run ledgers for an existing, still-owned claim on a path."""
    run_dir = Path(run_dir)
    try:
        run_doc = read_json(run_dir / "run.json")
        private_root = Path(run_doc["privateRoot"])
    except (DailyError, KeyError):
        return False
    namespace = private_root / "smedc-dsh-daily"
    if not namespace.is_dir():
        return False
    for candidate in namespace.iterdir():
        if candidate == run_dir or candidate.is_symlink() or not candidate.is_dir():
            continue
        ledger_path = candidate / LEDGER
        if not ledger_path.is_file() or ledger_path.is_symlink():
            continue
        try:
            ledger = read_json(ledger_path)
        except DailyError:
            continue
        for entry in ledger.get("files", []):
            if entry.get("path") == str(path) and entry.get("state") == "owned":
                return True
    return False


def destination(run_dir, scope_id, filename):
    from .journal import load_item
    if Path(filename).name != filename or not filename or filename in {".", ".."}:
        raise DailyError("unsafe_filename")
    record = load_item(run_dir, scope_id)
    if record["planState"] != "ready":
        raise DailyError("capture_not_due")
    folder = private_dir(run_dir / "verified") / record["dataset"]
    if folder.parent != run_dir / "verified" or folder.name in {".", ".."}:
        raise DailyError("invalid_dataset")
    folder.mkdir(mode=0o700, exist_ok=True)
    return private_dir(folder) / filename


def require_capture(run_dir, scope_id, path):
    path = physical(path)
    entries = [e for e in load_ledger(run_dir)["files"]
               if e.get("scopeId") == scope_id and e.get("kind") == "verified"
               and e.get("state") == "owned" and e.get("path") == str(path)]
    if (len(entries) != 1 or not within(path, run_dir / "verified")
            or not stamp_matches(path, entries[0]) or file_sha256(path) != entries[0]["sha256"]):
        raise DailyError("file_not_bound_to_capture")
    return entries[0]


def accept_capture(run_dir, scope_id, source, filename, *, expected_sha256=None,
                   cleanup_source=True) -> dict:
    """Publish a completed capture into ``verified/<dataset>/`` and record it.

    This is the only normal path from ``incoming`` to a verified original.
    ``accept_file`` copies bytes, never replaces a destination and verifies the
    archive envelope.  Business validation happens separately.
    """
    run_dir = Path(run_dir)
    run_doc = read_json(run_dir / "run.json")
    source = Path(source)
    if not within(source, run_dir):
        raise DailyError("capture_outside_run")
    if not within(source, run_dir / "incoming"):
        raise DailyError("capture_not_in_incoming")
    dest = destination(run_dir, scope_id, filename)
    receipt = accept_file(source, dest, expected_sha256)
    ledger = load_ledger(run_dir)
    stamp = file_stamp(dest)
    _add(ledger, {
        "id": _entry_id(run_doc, dest, scope_id), "path": str(dest), "scopeId": scope_id,
        "kind": "verified", "state": "owned", "cleanup": False,
        "sha256": receipt["sha256"], "bytes": receipt["bytes"], **stamp,
        "addedAt": time.time(),
    })
    if cleanup_source:
        _add(ledger, {
            "id": _entry_id(run_doc, source, scope_id), "path": str(source), "scopeId": scope_id,
            "kind": "incoming", "state": "owned", "cleanup": True,
            "sha256": receipt["sha256"], "bytes": receipt["bytes"], **file_stamp(source),
            "addedAt": time.time(),
        })
    _save_ledger(run_dir, ledger)
    return receipt


def directory_listing(directory) -> list[dict]:
    """A complete listing of a directory's direct entries (no following links)."""
    directory = Path(directory)
    rows = []
    for entry in os.scandir(directory):
        info = entry.stat(follow_symlinks=False)
        rows.append({"name": entry.name, "size": info.st_size,
                     "inode": info.st_ino, "directory": entry.is_dir(follow_symlinks=False)})
    rows.sort(key=lambda row: row["name"])
    return rows


def adopt_stray(run_dir, scope_id, source, filename, *, expected_sha256: str,
                proof: dict) -> dict:
    """Adopt one newly captured file outside the run directory, with proof.

    ``proof`` must show: the directory listing before and after (exactly one
    new entry: this file), the capturing browser/window/scope, the capture
    time window inside this run, and no existing owner from another run.
    Without every item the file stays where it is and is not counted.
    """
    run_dir = Path(run_dir).resolve()
    run_doc = read_json(run_dir / "run.json")
    source = physical(source)
    if not isinstance(proof, dict):
        raise DailyError("stray_proof_required")
    root = Path(str(proof.get("directory", ""))).resolve()
    if source.parent != root or not root.is_dir():
        raise DailyError("stray_directory_mismatch")
    before, after = proof.get("before"), proof.get("after")
    if not isinstance(before, list) or not isinstance(after, list):
        raise DailyError("stray_listing_required")
    before_names = sorted(row.get("name") for row in before if isinstance(row, dict))
    after_names = sorted(row.get("name") for row in after if isinstance(row, dict))
    if source.name in before_names:
        raise DailyError("stray_preexisting_file")
    if sorted(set(after_names) - set(before_names)) != [source.name]:
        raise DailyError("stray_not_single_new_file")
    if any(name not in after_names for name in before_names):
        raise DailyError("stray_listing_not_complete")

    window = proof.get("window") or {}
    started, finished = window.get("startedAt"), window.get("finishedAt")
    if not all(isinstance(v, (int, float)) for v in (started, finished)) or started > finished:
        raise DailyError("stray_window_invalid")
    if started < run_doc.get("createdAt", 0) or finished > float(run_doc.get("deadlineEpoch", 0)):
        raise DailyError("stray_outside_run_window")
    target = proof.get("target") or {}
    if not all(isinstance(target.get(k), str) and target[k] for k in ("browser", "window", "scope")):
        raise DailyError("stray_target_missing")
    from .journal import load_item
    if target["scope"] != load_item(run_dir, scope_id)["scopeHash"]:
        raise DailyError("stray_scope_mismatch")
    if after != directory_listing(root) or not started <= source.stat().st_mtime <= finished:
        raise DailyError("stray_listing_or_time_changed")
    if proof.get("exclusive") is not True:
        raise DailyError("stray_exclusivity_unproven")
    if _owned_elsewhere(run_dir, source):
        raise DailyError("file_owned_by_another_run")
    # The file may not be inside any other run directory (same private root).
    private_root = Path(run_doc["privateRoot"])
    namespace = private_root / "smedc-dsh-daily"
    if any(source != candidate and within(source, candidate) for candidate in
           namespace.iterdir() if candidate.is_dir()):
        raise DailyError("foreign_run_directory")
    actual = file_sha256(source)
    if actual != expected_sha256:
        raise DailyError("stray_checksum_mismatch")

    # Copy (never move) the exact bytes into the run through the verifier.
    dest = destination(run_dir, scope_id, filename)
    receipt = accept_file(source, dest, expected_sha256)
    ledger = load_ledger(run_dir)
    now = time.time()
    _add(ledger, {"id": _entry_id(run_doc, dest, scope_id), "path": str(dest),
                  "scopeId": scope_id, "kind": "verified", "state": "owned",
                  "cleanup": False, "sha256": receipt["sha256"], "bytes": receipt["bytes"],
                  **file_stamp(dest), "addedAt": now})
    _add(ledger, {"id": _entry_id(run_doc, source, scope_id), "path": str(source),
                  "scopeId": scope_id, "kind": "stray", "state": "owned",
                  "cleanup": True, "sha256": receipt["sha256"], "bytes": receipt["bytes"],
                  **file_stamp(source), "addedAt": now,
                  "target": target, "window": window})
    _save_ledger(run_dir, ledger)
    return receipt


def cleanup(run_dir, *, now=None, confirmed=False, scope_ids=None) -> dict:
    """Delete only ledger-owned inputs of verified/zero scopes, one by one."""
    from .journal import load_item

    if confirmed is not True:
        raise DailyError("cleanup_confirmation_required")
    run_dir = Path(run_dir)
    ledger = load_ledger(run_dir)
    allowed = set(scope_ids) if scope_ids else None
    before = disk_report(run_dir)
    removed = []
    kept = []
    for entry in ledger["files"]:
        if entry.get("state") != "owned" or entry.get("cleanup") is not True:
            continue
        if allowed is not None and entry.get("scopeId") not in allowed:
            continue
        path = Path(entry["path"])
        try:
            record = load_item(run_dir, entry.get("scopeId", ""))
        except DailyError:
            kept.append({"scopeId": entry.get("scopeId"), "reason": "checkpoint_missing"})
            continue
        if record["state"] != "verified":
            kept.append({"scopeId": entry.get("scopeId"), "reason": "not_verified"})
            continue
        if not (parent_is_run_input(run_dir, path, entry) or entry.get("kind") == "stray"):
            kept.append({"scopeId": entry.get("scopeId"), "reason": "unsafe_location"})
            continue
        try:
            copies = [row for row in ledger["files"] if row["kind"] == "verified"
                      and row["scopeId"] == entry["scopeId"] and row["sha256"] == entry["sha256"]]
            if len(copies) != 1 or physical(path) != path or _owned_elsewhere(run_dir, path):
                raise DailyError("ambiguous")
            captured = require_capture(run_dir, entry["scopeId"], copies[0]["path"])
            evidence = record["evidence"]
            if "captureIds" in evidence:
                if captured["id"] not in evidence["captureIds"]:
                    raise DailyError("different_capture")
            elif captured["sha256"] != evidence["sha256"]:
                raise DailyError("different_capture")
        except (DailyError, OSError):
            kept.append({"scopeId": entry["scopeId"], "reason": "retained_copy_or_ownership_unverified"})
            continue
        if not path.exists() or path.is_symlink() or not stamp_matches(path, entry):
            kept.append({"scopeId": entry.get("scopeId"), "reason": "file_changed"})
            continue
        if file_sha256(path) != entry.get("sha256"):
            kept.append({"scopeId": entry.get("scopeId"), "reason": "file_changed"})
            continue
        os.unlink(path)
        entry["state"] = "cleaned"
        removed.append({"scopeId": entry.get("scopeId"), "bytes": entry.get("bytes", 0),
                        "kind": entry.get("kind")})
    _save_ledger(run_dir, ledger)
    after = disk_report(run_dir)
    return {"confirmed": True, "removed": removed, "kept": kept,
            "removedCount": len(removed), "removedBytes": sum(item["bytes"] for item in removed),
            "before": before, "after": after}


def parent_is_run_input(run_dir, path: Path, entry: dict) -> bool:
    """Incoming files must live in this run's own incoming tree."""
    if not within(path, Path(run_dir) / "incoming"):
        return False
    return Path(run_dir).resolve() in path.resolve().parents


def disk_report(run_dir) -> dict:
    """Count every remaining file and byte, classified by top-level area."""
    run_dir = Path(run_dir)
    groups = {}
    total_count = 0
    total_bytes = 0
    for root, dirs, files in os.walk(run_dir, followlinks=False):
        dirs[:] = [name for name in dirs if not (Path(root) / name).is_symlink()]
        for name in files:
            path = Path(root) / name
            if path.is_symlink():
                continue
            try:
                size = path.lstat().st_size
            except OSError:
                continue
            rel = path.relative_to(run_dir).parts
            group = rel[0] if len(rel) > 1 else "(root)"
            bucket = groups.setdefault(group, {"count": 0, "bytes": 0})
            bucket["count"] += 1
            bucket["bytes"] += size
            total_count += 1
            total_bytes += size
    return {"count": total_count, "bytes": total_bytes, "groups": groups}
