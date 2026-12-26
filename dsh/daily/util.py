"""Local-only primitives for the DSH daily collection control plane.

Everything here is deliberately tiny and dependency-free.  No module in this
package opens a network connection, uploads a file or talks to a scheduler.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile


class DailyError(ValueError):
    """A stable, safe error code; never carries private file content."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        out = {"ok": False, "code": self.code}
        if self.detail:
            out["detail"] = self.detail
        return out


def canonical_bytes(value) -> bytes:
    """The one canonical encoding used for every digest in this package."""
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def file_sha256(path: Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def physical(path) -> Path:
    """Return an absolute, canonical non-symlink path.

    macOS exposes ``/var`` and ``/tmp`` as system managed aliases of
    ``/private/var`` and ``/private/tmp``.  Only those two documented aliases
    are forgiven; a user created symlink is rejected.
    """
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise DailyError("invalid_path")
    candidate = path
    if candidate.parts[1:2] in (("var",), ("tmp",)):
        alias = Path("/") / candidate.parts[1]
        if alias.is_symlink() and alias.resolve() == Path("/private") / alias.name:
            candidate = Path("/private", *candidate.parts[1:])
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise DailyError("path_missing") from error
    if resolved != candidate:
        raise DailyError("symlink_path")
    return candidate


def private_dir(path) -> Path:
    """An existing directory owned by this user with no group/other access."""
    path = physical(path)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise DailyError("invalid_folder")
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise DailyError("private_folder_required")
    return path


def ensure_private_dir(path, *, parents=False) -> Path:
    """Create a private directory without ever changing an existing one."""
    path = Path(path)
    if not path.is_absolute():
        raise DailyError("invalid_path")
    if path.exists():
        return private_dir(path)
    if not parents and not path.parent.is_dir():
        raise DailyError("invalid_folder")
    try:
        path.mkdir(mode=0o700, parents=parents, exist_ok=False)
        path.chmod(0o700)
    except FileExistsError:
        pass
    return private_dir(path)


def within(child, parent) -> bool:
    """Whether a resolved path is inside a resolved directory (not equal)."""
    try:
        Path(child).relative_to(Path(parent))
        return True
    except ValueError:
        return False


def atomic_write_json(path, value) -> None:
    """Write one JSON document atomically and fsync the containing directory."""
    path = Path(path)
    parent = path.parent
    private_dir(parent)
    if path.is_symlink():
        raise DailyError("symlink_path")
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical_bytes(value))
            stream.write(b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_json(path):
    path = Path(path)
    if path.is_symlink():
        raise DailyError("symlink_path")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise DailyError("invalid_json") from error


def file_stamp(path) -> dict:
    """A small ownership stamp; used only to detect replacement, never for guessing."""
    info = Path(path).lstat()
    return {
        "device": info.st_dev,
        "inode": info.st_ino,
        "size": info.st_size,
        "mtimeNs": info.st_mtime_ns,
    }


def stamp_matches(path, stamp: dict) -> bool:
    try:
        current = file_stamp(path)
    except OSError:
        return False
    return all(current.get(key) == stamp.get(key) for key in
               ("device", "inode", "size", "mtimeNs"))
