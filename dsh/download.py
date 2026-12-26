"""DSH download checkpoint and local container proof. No network or browser credentials.

A host provides observations of ONE confirmed report, not a stream of arbitrary
DOM commands. Scope is an opaque fingerprint of the verified query. IDs must be
stable for this browser session. Use a separate private folder for each export.
After a crash, call step again with the same binding. Never click on a timeout.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import tempfile
import time
from typing import Callable, Protocol
import unicodedata
import zipfile
import zlib

MAX_FILE = 128 * 1024**2
MAX_EXPANDED = 512 * 1024**2
MAX_MEMBERS = 4096


def _check(condition, code):
    if not condition:
        raise ValueError(code)


def _scan(stream, bundle, budget):
    """Check container structure and CRC without extracting any member paths."""
    with zipfile.ZipFile(stream) as archive:
        names = set()
        files = set()
        books = 0
        for item in archive.infolist():
            budget[0] -= 1
            budget[1] -= item.file_size
            _check(min(budget) >= 0, "archive_limit")
            name = item.filename.removesuffix("/")
            mode = stat.S_IFMT(item.external_attr >> 16)
            _check(
                item.orig_filename == item.filename
                and not {".", "..", ""}.intersection(name.split("/"))
                and "\\" not in name and ":" not in name
                and not name.lower().endswith("vbaproject.bin")
                and mode in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                and not item.flag_bits & 1,
                "unsafe_member",
            )
            key = unicodedata.normalize("NFC", name).casefold()
            _check(key not in names, "duplicate_member")
            names.add(key)
            if item.is_dir():
                _check(item.file_size == 0 and item.CRC == 0, "unsafe_member")
                continue
            if item.file_size:
                files.add(name)
            if bundle and not name.startswith("__MACOSX/") and Path(name).name != ".DS_Store":
                _check(name.lower().endswith(".xlsx"), "unexpected_member")
                _check(0 < item.file_size <= MAX_FILE, "archive_limit")
                # Bound RAM even for a large ledger. Charge both layers to one budget.
                with tempfile.TemporaryFile() as book, archive.open(item) as source:
                    while block := source.read(1024**2):
                        book.write(block)
                    book.seek(0)
                    _scan(book, False, budget)
                    books += 1
            else:
                with archive.open(item) as source:
                    while source.read(1024**2):
                        pass
        if bundle:
            _check(books, "empty_bundle")
            return books
        _check(
            {"[Content_Types].xml", "xl/workbook.xml"} <= files
            and any(n.startswith("xl/worksheets/sheet") and n.endswith(".xml") for n in files),
            "missing_workbook",
        )
        return 1


def inspect_archive(path):
    """Return workbook count. Business validation is separate and mandatory."""
    path = Path(path)
    kind = path.suffix.lower()
    _check(kind in (".xlsx", ".zip"), "unexpected_format")
    _check(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= MAX_FILE,
           "invalid_source")
    try:
        return _scan(path, kind == ".zip", [MAX_MEMBERS, MAX_EXPANDED])
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("corrupt_archive") from exc


def _physical(path):
    """Allow macOS system temp aliases, never follow arbitrary user symlinks."""
    _check(path.is_absolute() and ".." not in path.parts, "invalid_path")
    if path.parts[1:2] in (("var",), ("tmp",)):
        alias = Path("/") / path.parts[1]
        if alias.is_symlink() and alias.resolve() == Path("/private") / alias.name:
            path = Path("/private", *path.parts[1:])
    _check(path.resolve(strict=True) == path, "symlink_path")
    return path


def _folder(path):
    path = _physical(Path(path))
    _check(path.is_dir(), "invalid_folder")
    info = path.stat()
    _check(info.st_uid == os.getuid() and not info.st_mode & 0o077, "private_folder_required")
    return path


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def accept_file(source, dest, expected_sha256=None, *, on_verified=None):
    """Stage a stable file under a private parent and publish without replacement."""
    source, dest = Path(source), Path(dest)
    _check(source.is_absolute() and source.suffix.lower() == dest.suffix.lower()
           and dest.suffix.lower() in (".xlsx", ".zip"), "unexpected_format")
    dest = _folder(dest.parent) / dest.name
    _check(not os.path.lexists(dest), "destination_exists")
    source = _physical(source.parent) / source.name
    before = source.lstat()
    _check(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= MAX_FILE, "invalid_source")
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        temp = Path(stage) / dest.name
        digest = hashlib.sha256()
        with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src, \
                os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            _check(_stamp(os.fstat(src.fileno())) == _stamp(before), "source_changed")
            remaining = before.st_size
            while remaining:
                block = src.read(min(remaining, 1024**2))
                _check(block, "source_changed")
                digest.update(block)
                out.write(block)
                remaining -= len(block)
            out.flush()
            os.fsync(out.fileno())
        _check(_stamp(before) == _stamp(source.lstat()), "source_changed")
        checksum = digest.hexdigest()
        _check(expected_sha256 is None or checksum == expected_sha256, "checksum_mismatch")
        _check(checksum == _digest(temp), "copy_mismatch")
        receipt = {"ok": True, "sha256": checksum, "bytes": before.st_size,
                   "files": inspect_archive(temp)}
        if on_verified:
            on_verified(receipt)
        os.link(temp, dest)
    return receipt


@dataclass(frozen=True)
class Target:
    browser: str
    window: str
    scope: str


@dataclass(frozen=True)
class Observation:
    target: Target
    kind: str  # export, generating, ready, save, transferring or complete
    task: str = ""
    created: float = 0  # task creation in epoch seconds
    panel: str = ""  # host verifies parent window and owning application
    focused: bool = False
    system_authorized: bool = False
    # Complete ID sets for the exact report and scope, only when verifiable.
    task_ids: tuple[str, ...] | None = None


class Port(Protocol):
    """The host verifies target/scope/parent before reporting an observation.

    A complete event attests the exact armed path, after the transfer ends.
    The host must recheck the target and call permit() just before actual input,
    including after any focus changes, prompts or other blocking operations.
    Only a proven non-dispatch permits upgrading input, never an uncertain result.
    """
    def observe(self) -> Observation | None: ...
    def capture(self, event: Observation, path: Path, wait_seconds: int) -> bool: ...
    def dispatch(self, event: Observation, method: str, deadline: float, permit: Callable[[], bool]) -> str: ...


def _ids(event):
    if event.task_ids is None:
        return None
    ids = event.task_ids
    _check(len(ids) <= 2000 and all(isinstance(v, str) and v for v in ids)
           and len(set(ids)) == len(ids), "ambiguous_task_list")
    return sorted(hashlib.sha256(v.encode()).hexdigest() for v in ids)


class Download:
    """One export with a fixed destination and a wall-clock deadline across restarts."""

    def __init__(self, folder, target: Target, filename: str, deadline: float, *, clock=time.time):
        self.root = _folder(folder)
        _check(filename == Path(filename).name and Path(filename).suffix.lower() in (".xlsx", ".zip"),
               "unsafe_filename")
        _check(all(isinstance(v, str) and v.strip() for v in asdict(target).values())
               and math.isfinite(deadline), "invalid_binding")
        self.target, self.clock, self.deadline = target, clock, deadline
        self.dest = self.root / filename
        self.incoming = self.root / "incoming" / filename
        self.incoming.parent.mkdir(mode=0o700, exist_ok=True)
        _folder(self.incoming.parent)
        self.journal = self.root / "download.json"
        self.binding = dict(version=1, target=asdict(target), filename=filename, deadline=deadline)

    def _save(self, **updates):
        self.state.update(updates)
        with tempfile.NamedTemporaryFile(mode="w", dir=self.root, delete=False) as stream:
            json.dump(self.state, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stream.name, self.journal)

    def step(self, port: Port):
        """Consume one observation, yielding status or the local container receipt."""
        with os.fdopen(os.open(self.root / ".download.lock", os.O_CREAT | os.O_RDWR |
                              os.O_NOFOLLOW, 0o600), "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _check(not self.journal.is_symlink(), "invalid_journal")
            _folder(self.incoming.parent)
            self.state = (json.loads(self.journal.read_text()) if self.journal.exists()
                          else {"binding": self.binding, "last": "", "method": "window"})
            _check(self.state["binding"] == self.binding, "binding_changed")
            return self._advance(port)

    def _advance(self, port):
        state = self.state
        receipt = state.get("verified")
        if receipt:
            if not os.path.lexists(self.dest):
                accept_file(self.incoming, self.dest, receipt["sha256"])
            _check(not self.dest.is_symlink() and self.dest.is_file()
                   and self.dest.stat().st_size == receipt["bytes"]
                   and _digest(self.dest) == receipt["sha256"], "destination_changed")
            return receipt
        _check(not os.path.lexists(self.dest), "destination_exists")
        event = port.observe()
        _check(event and event.target == self.target, "window_closed_or_changed")
        last, retry = state["last"], state.get("retry")
        if not last:
            _check(event.kind == "export", "export_not_ready")
        if retry:
            _check(event.kind == last, "retry_target_changed")
        if state.get("task"):
            _check((event.task, event.created) == (state["task"], state["created"]), "task_changed")
        elif event.kind in ("generating", "ready"):
            # Second-resolution lists may truncate the start of the same second.
            # Require a unique new ID from a verified pre-click inventory in that case.
            prior, current = state.get("prior"), _ids(event)
            unique_new = False
            if prior is not None and current is not None:
                unique_new = set(current) - set(prior) == {
                    hashlib.sha256(event.task.encode()).hexdigest()
                }
                _check(unique_new, "unbound_task")
            earliest = math.floor(state["started"]) if unique_new else state["started"]
            _check(last == "export" and event.task and earliest <= event.created <= self.clock(),
                   "unbound_task")
            self._save(task=event.task, created=event.created)
        else:
            _check(not event.task, "unbound_task")

        if event.kind == "complete":
            # Reconciliation may finish after the cutoff, but cannot send any input.
            _check(not event.task or last in ("ready", "save"), "download_not_sent")
            return accept_file(self.incoming, self.dest, on_verified=lambda r: self._save(verified=r))
        if self.clock() >= self.deadline:
            return "expired"
        if event.kind in ("transferring", "generating"):
            return "waiting"
        _check(event.kind in ("export", "ready", "save"), "invalid_event")
        if event.kind == "save":
            _check(event.panel and (not state.get("panel") or event.panel == state["panel"]),
                   "panel_changed")
            _check(not event.task or last in ("ready", "save"), "download_not_sent")
        if not retry and last:
            # An already dispatched action can only advance, never replay.
            if last == "save" or event.kind == "export" or event.kind == last:
                return "unknown"

        method = state["method"]
        _check(method in ("window", "foreground", "system"), "unknown_method")
        if method != "window":
            _check(event.focused is True, "focus_required")
        if method == "system":
            _check(event.system_authorized is True, "permission_required")
        _check(not os.path.lexists(self.incoming), "incoming_exists")
        if event.kind != "save":
            _check(self.deadline - self.clock() >= 60, "capture_budget")
            _check(port.capture(event, self.incoming, 45) is True, "capture_failed")
        _check(port.observe() == event, "target_changed")
        _check(not os.path.lexists(self.incoming) and not os.path.lexists(self.dest), "path_changed")
        # Write ahead of dispatch. An exception, lost acknowledgement or crash
        # leaves an uncertain action which cannot be clicked again.
        self._save(last=event.kind, retry=False, panel=event.panel,
                   prior=_ids(event) if event.kind == "export" else state.get("prior"),
                   started=self.clock() if event.kind == "export" else state["started"],
                   method="window")
        if self.clock() >= self.deadline:
            return "expired"
        outcome = port.dispatch(event, method, self.deadline, lambda: self.clock() < self.deadline)
        if outcome == "not_dispatched" and method != "system":
            upgrade = "foreground" if method == "window" else "system"
            self._save(retry=True, method=upgrade)
            return "retry_" + upgrade
        return "waiting" if outcome == "dispatched" else "unknown"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify one completed XLSX or delivery ZIP into a private folder.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--dest", required=True)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    try:
        print(json.dumps(accept_file(args.source, args.dest, args.sha256)))
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error) if isinstance(error, ValueError) else "file_error"}))
        raise SystemExit(1)
