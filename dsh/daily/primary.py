"""Verification bridge for the six primary daily sources (task 07).

``verify(frozen, item, file_path, observation)`` checks the page-query
evidence against the frozen scope, binds the original by SHA-256, then runs
the source's local validator.  ``observation`` is the readback taken after the
query and save; its structure is documented in ``dsh/primary/README.md``.
No function here uploads, dispatches a click or changes a production value.
"""

from __future__ import annotations

from pathlib import Path

from dsh.primary import observation as observation_check
from dsh.primary import workbooks
from dsh.primary.spec import PRIMARY_DATASETS

from . import validate
from .inputs import check_frozen
from .util import digest, file_sha256

__all__ = ["PRIMARY_DATASETS", "verify"]


def _rejected(dataset, scope_hash, codes, **extra) -> dict:
    out = {"ok": False, "status": "rejected", "sha256": None, "rowCount": 0,
           "codes": sorted(set(codes)), "scopeHash": scope_hash,
           "dataset": dataset, "mode": "local_readonly_drill", "uploaded": False}
    out.update(extra)
    return out


def _bind_file(dataset: str, path: Path, observation: dict, digest_value: str,
               codes: set[str]) -> None:
    """Compare the observed saved-file metadata with the actual original."""
    if dataset == "delivery_ledger":
        observed = observation.get("files")
        if not isinstance(observed, list) or not observed:
            codes.add("OBSERVATION_FILES_MISSING")
            return
        names = set()
        for entry in observed:
            if (not isinstance(entry, dict) or not isinstance(entry.get("name"), str)
                    or not isinstance(entry.get("sha256"), str)
                    or type(entry.get("bytes")) is not int):
                codes.add("OBSERVATION_FILES_INVALID")
                return
            names.add(entry["name"])
        if len(names) != len(observed):
            codes.add("OBSERVATION_FILES_INVALID")
        return
    observed = observation.get("file")
    if not isinstance(observed, dict):
        codes.add("OBSERVATION_FILE_MISSING")
        return
    if observed.get("sha256") != digest_value:
        codes.add("FILE_SHA_MISMATCH")
    if observed.get("bytes") != path.stat().st_size:
        codes.add("FILE_SIZE_MISMATCH")
    if observed.get("name") != path.name:
        codes.add("FILE_NAME_MISMATCH")


def _bind_delivery_files(result: dict, observation: dict, codes: set[str]) -> None:
    observed = observation.get("files")
    actual = result.get("files") or []
    if not isinstance(observed, list):
        codes.add("OBSERVATION_FILES_MISSING")
        return
    left = sorted((entry.get("name"), entry.get("sha256"), entry.get("bytes"))
                  for entry in observed if isinstance(entry, dict))
    right = sorted((entry["name"], entry["sha256"], entry["bytes"])
                   for entry in actual)
    if left != right:
        codes.add("FILE_SHA_MISMATCH")


def verify(frozen, item, file_path, observation) -> dict:
    """Return aggregate verification evidence for one frozen primary scope.

    The result always contains at least ``ok``, ``status``, ``sha256``,
    ``rowCount``, ``codes`` and ``scopeHash``.  Only an all-clear result has
    ``ok is True``; a partial or uncertain result is never promoted to
    verified.
    """
    dataset = item.get("dataset") if isinstance(item, dict) else None
    scope_hash = item.get("scopeHash") if isinstance(item, dict) else None
    if dataset not in PRIMARY_DATASETS:
        return _rejected(dataset, scope_hash, ["ADAPTER_UNKNOWN"])
    try:
        check_frozen(frozen)
    except Exception:
        return _rejected(dataset, scope_hash, ["FROZEN_INVALID"])

    codes, context = observation_check.check(frozen, item, observation)
    if codes:
        return _rejected(dataset, scope_hash, codes)
    codes = set()

    path = Path(file_path)
    try:
        if not path.exists():
            raise OSError
        if path.is_dir() and dataset != "delivery_ledger":
            raise OSError
        if path.is_file() and path.is_symlink():
            raise OSError
    except OSError:
        return _rejected(dataset, scope_hash, ["INVALID_FILE"])

    try:
        if path.is_file():
            sha256 = file_sha256(path)
        else:
            sha256 = None
    except OSError:
        return _rejected(dataset, scope_hash, ["INVALID_FILE"])

    result: dict = {"sha256": sha256, "rowCount": 0, "columnCount": 0,
                    "storeCount": 0, "codes": [], "scopeHash": scope_hash,
                    "dataset": dataset, "mode": "local_readonly_drill",
                    "uploaded": False}
    if dataset == "business":
        baseline = observation.get("baseline")
        if not isinstance(baseline, dict):
            return _rejected(dataset, scope_hash, ["OBSERVATION_BASELINE_MISSING"])
        baseline_codes = validate.check_baseline(frozen, item, baseline)
        if baseline_codes:
            return _rejected(dataset, scope_hash, baseline_codes)
        if baseline.get("rows") != context["totalRows"]:
            return _rejected(dataset, scope_hash, ["BASELINE_TOTAL_MISMATCH"])
        result = validate.verify_business(frozen, item, file_path, baseline)
        if result.get("sha256") != sha256:
            codes.add("FILE_SHA_MISMATCH")
        _bind_file(dataset, path, observation, sha256, codes)
        if codes:
            result = {**result, "ok": False, "status": "rejected",
                      "codes": sorted(set(result.get("codes", [])) | codes)}
        return {**result, "scopeHash": scope_hash, "dataset": dataset,
                "mode": "local_readonly_drill", "uploaded": False}

    _bind_file(dataset, path, observation, sha256, codes)
    if dataset == "dishes":
        checked = workbooks.verify_dishes(path, context["date"], context["stores"],
                                          context["totalRows"])
    elif dataset == "in_store_orders":
        checked = workbooks.verify_in_store_orders(path, context["date"],
                                                   context["stores"],
                                                   context["totalRows"])
    elif dataset == "takeaway_orders":
        checked = workbooks.verify_takeaway_orders(path, context["date"],
                                                   context["stores"],
                                                   context["totalRows"])
    elif dataset == "combo_sales":
        checked = workbooks.verify_combo_sales(path, context["date"],
                                               context["stores"],
                                               context["totalRows"])
    else:  # delivery_ledger
        checked = workbooks.verify_delivery_ledger(
            path, context["date"], context["stores"], context["totalRows"],
            observation.get("pages"))
        _bind_delivery_files(checked, observation, codes)
        if sha256 is None:
            files = checked.get("files") or []
            sha256 = (files[0]["sha256"] if len(files) == 1
                      else digest([{"name": f["name"], "sha256": f["sha256"]}
                                   for f in files]))

    merged = set(checked.get("codes", [])) | codes
    out = {**result, **checked}
    out.update({"scopeHash": scope_hash, "dataset": dataset,
                "mode": "local_readonly_drill", "uploaded": False,
                "sha256": sha256, "codes": sorted(merged)})
    status = checked.get("status", "rejected")
    if codes:
        status = "rejected"
    out["status"] = status
    out["ok"] = status == "verified" and not merged
    return out
