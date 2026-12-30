#!/usr/bin/env python3
"""Private local export journal and verifier. Browser interactions stay with the host."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import sys
from uuid import UUID
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException

from workbook import FORMAT_CODES, ValidationError, column_check, parse, require, require_columns


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def save(path, value):
    raw = encode(value)
    if path.exists():
        require(not path.is_symlink() and path.read_bytes() == raw, "Existing artifact differs")
        return
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def dates(window):
    start, end = [date.fromisoformat(window[k]) for k in ("startDate", "endDate")]
    require(0 <= (end - start).days < 7, "Expected at most seven consecutive days")
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def coverage(scope):
    paths, expected = {}, {}
    require(scope["companyRef"], "Verified source required")
    for store in scope["stores"]:
        uid = str(UUID(store["storeId"]))
        require(store["paths"] and uid == store["storeId"], "Missing store mapping")
        codes = store.get("orgCodes")
        require(codes is None or (isinstance(codes, list) and len(codes) == len(store["paths"])
                                  and all(isinstance(code, str) and code for code in codes)),
                "Missing organization code")
        for path in store["paths"]:
            require(not scope.get("companyName") or path.startswith(scope["companyName"] + "/"),
                    "Store belongs to another company")
            require(all(path.split("/")) and not any(
                p == path or p.startswith(path + "/") or path.startswith(p + "/") for p in paths
            ), "Overlapping store mappings")
            paths[path] = uid
            for day in dates(scope["window"]):
                if store["fromDay"] <= day <= (store.get("untilDay") or day):
                    expected[path, day] = uid
    require(expected, "No active store-days")
    return expected


def request(scope, view, kind):
    require(kind in ("daily", "loan", "department") and
            scope["companyRef"] == view["companyRef"] and
            ("companyName" not in scope or scope["companyName"] == view.get("companyName")) and
            type(view["rowCount"]) is int and view["rowCount"] >= 0, "Invalid query readback")
    expected = coverage(scope)
    paths = view["paths"]
    require(paths and len(paths) == len(set(paths)), "Duplicate or missing selected node")
    code_by_path = {p: code for store in scope["stores"]
                    for p, code in zip(store["paths"], store.get("orgCodes", []))}
    if any(p in code_by_path for p in paths):
        codes = view.get("orgCodes")
        require(isinstance(codes, list) and len(codes) == len(paths)
                and all(codes[i] == code_by_path[p] for i, p in enumerate(paths) if p in code_by_path),
                "Selected store codes or paths changed")
    cells = {(p, day) for p in paths for day in dates(view["window"])}
    require(cells <= expected.keys(), "Query outside active scope")
    return cells


def filters(view, *, omit_closure=False):
    # A different operator can see exactly the same selected nodes.
    ignored = {"accountRef", "operatorName"}
    if omit_closure:
        ignored.update(("closed", "closures"))
    return {k: v for k, v in view.items() if k not in ignored}


def closed_cells(view, cells):
    """A whole-query negative says nothing about which individual nodes are open."""
    require(view.get("closed") is None or type(view["closed"]) is bool, "Invalid closure readback")
    if "closures" not in view:
        return cells if view.get("closed") is True else set()
    states = {}
    require(isinstance(view["closures"], list), "Invalid node closure readback")
    for item in view["closures"]:
        cell = item["path"], item["day"]
        require(cell in cells and cell not in states and (item.get("closed") is None or type(item["closed"]) is bool),
                "Duplicate, invalid or out-of-scope node closure")
        states[cell] = item.get("closed")
    confirmed = {cell for cell, closed in states.items() if closed}
    require(not (confirmed == cells and view.get("closed") is False), "Conflicting closure readback")
    return confirmed


def closure_absent(view):
    return "closed" not in view and "closures" not in view


def request_key(kind, view):
    return digest([kind, view["companyRef"], view["window"], sorted(view["paths"])])


def check_overlap(root, kind, view, cells, skip=None):
    # A smaller query has a different request hash, but may already be in flight
    # as part of an earlier combined export. Only recover the original request.
    for marker in root.glob("*.request"):
        require(not marker.is_symlink(), "Invalid reservation")
        if marker.stem == skip:
            continue
        other = json.loads(marker.read_bytes())["before"]
        if other["companyRef"] == view["companyRef"] and marker.stem == request_key(kind, other):
            require(cells.isdisjoint((p, d) for p in other["paths"] for d in dates(other["window"])),
                    "Reconcile the overlapping original export first")


def preflight(root, value):
    """Read-only daily query plan. Only reserve can authorize an export click."""
    view = value["before"]
    require(value["kind"] == "daily", "Expected daily query")
    selection = value.get("columns")
    if selection is not None:
        require_columns(selection, "daily")
    cells = request(value["scope"], view, "daily")
    check_overlap(root, "daily", view, cells)
    confirmed = closed_cells(view, cells)
    complete = "closures" not in view or (
        len(view["closures"]) == len(cells) and all(item.get("closed") is not None for item in view["closures"])
    )
    if closure_absent(view) or (confirmed and complete):
        return {"action": "reserve"}
    if len(cells) == 1:
        return {"action": "defer"}
    paths, days = view["paths"], dates(view["window"])

    def query(part, selected):
        result = {"paths": paths[part], "window": {"startDate": selected[0], "endDate": selected[-1]}}
        if "orgCodes" in view:
            result["orgCodes"] = view["orgCodes"][part]
        return result

    if len(days) > 1:
        # Check the six previous days independently of yesterday at the scheduled run.
        cut = 6 if len(days) == 7 else len(days) // 2
        queries = [query(slice(None), days[:cut]), query(slice(None), days[cut:])]
    else:
        cut = len(paths) // 2
        queries = [query(slice(None, cut), days), query(slice(cut, None), days)]
    return {"action": "split", "queries": queries}


def reserve(root, value, retry=False):
    """Exclusive creation before the click prevents fresh attempts on timeout or resume."""
    view, kind = value["before"], value["kind"]
    cells = request(value["scope"], view, kind)
    key = request_key(kind, view)
    first = root / (key + ".request")
    marker = first
    columns = None
    if retry:
        require(first.is_file() and not first.is_symlink() and value.get("reconciled") == {
            "inFlight": False, "downloadFound": False, "dialogOpen": False,
            "originalTaskFound": False}, "Reconcile original request first")
        prior = json.loads(first.read_bytes())
        require(not any((root / (key + ext)).exists() for ext in (".reissue", ".missing-header.json")),
                "Reconcile retained original first")
        if "columns" in prior:
            selection = require_columns(value.get("columns"), kind)
            require(prior["columns"]["selected"] == selection["selected"] and
                    prior["scopeHash"] == digest(value["scope"]), "Export scope or columns changed")
        require(filters(prior["before"]) == filters(view),
                "Query changed since initial export")
        marker = root / (key + ".retry")
    elif not first.exists():
        if kind == "daily" and value.get("workflow"):
            require(preflight(root, value)["action"] == "reserve", "Check smaller daily queries before reserving")
            if view["rowCount"]:
                columns = require_columns(value.get("columns"), "daily")
        else:
            check_overlap(root, kind, view, cells)
    with marker.open("xb") as stream:
        record = {"requestedAt": value["requestedAt"], "before": filters(view)}
        if not retry:
            record["scopeHash"] = digest(value["scope"])
        if columns is not None:
            record["columns"] = {"selected": columns["selected"], "visible": columns["visible"]}
        stream.write(encode(record))
        stream.flush()
        os.fsync(stream.fileno())
    return {"request": key, "trigger": view["rowCount"] > 0, "retry": retry}


def reexport(root, value):
    """One controlled re-export for an archived original verified missing a header."""
    view, kind = value["before"], value["kind"]
    require(kind in ("daily", "loan"), "Missing-column re-export requires an attendance report")
    cells = request(value["scope"], view, kind)
    key = request_key(kind, view)
    first = root / (key + ".request")
    require(first.is_file() and not first.is_symlink(), "Original request required")
    original_record = json.loads(first.read_bytes())
    original_view = original_record["before"]
    require(request_key(kind, original_view) == key and filters(original_view) == filters(view),
            "Original request differs")
    require(original_record.get("scopeHash") == digest(value["scope"]),
            "Original scope differs")
    marker = root / (key + ".reissue")
    require(not marker.exists() and not marker.is_symlink(), "Re-export already reserved")
    auth = value.get("reauthorization")
    require(isinstance(auth, dict) and auth.get("authorized") is True and auth.get("gap") == "missing_header"
            and auth.get("inFlight") is False and auth.get("dialogOpen") is False
            and auth.get("downloadInProgress") is False and view["rowCount"] > 0,
            "Require explicit missing-column authorization and completed download")
    original = Path(auth.get("originalFile") or "").absolute()
    require(original.parent == root and original.is_file() and not original.is_symlink()
            and 0 < original.stat().st_size <= 64 * 1024**2, "Expected a retained original")
    raw = original.read_bytes()
    original_sha = sha256(raw).hexdigest()
    require(auth.get("originalSha256") == original_sha, "Original file changed")
    proof = root / (key + ".missing-header.json")
    require(proof.is_file() and not proof.is_symlink() and json.loads(proof.read_bytes()) ==
            {"sha256": original_sha, "scopeHash": digest(value["scope"]), "before": filters(view)},
            "Missing original verification evidence")
    columns = require_columns(value.get("columns"), kind)
    check_overlap(root, kind, view, cells, skip=key)
    preserved = root / (key + ".original.xlsx")
    require(not preserved.is_symlink(), "Invalid preserved original")
    if preserved.exists():
        require(preserved.read_bytes() == raw, "Preserved original differs")
    else:
        with preserved.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(preserved, 0o600)
    with marker.open("xb") as stream:
        stream.write(encode({
            "requestedAt": value["requestedAt"], "before": filters(view),
            "columns": {"selected": columns["selected"], "visible": columns["visible"]},
            "reauthorization": {"authorized": True, "gap": "missing_header",
                                "inFlight": False, "dialogOpen": False,
                                "originalSha256": original_sha, "original": preserved.name},
        }))
        stream.flush()
        os.fsync(stream.fileno())
    return {"request": key, "trigger": view["rowCount"] > 0, "reissue": True,
            "originalSha256": original_sha}



def mapped_root(path, paths):
    if path and all(part and part == part.strip() for part in path.split("/")):
        return next((p for p in paths if path == p or path.startswith(p + "/")), None)
    return None


def root_path(path, paths):
    root = mapped_root(path, paths)
    require(root, "Unknown or ambiguous store node")
    return root


def attendance_paths(value):
    paths = value.get("attendanceDepartmentPaths", {})
    require(isinstance(paths, dict) and all(
        name and "/" not in name and isinstance(candidates, list)
        and all(isinstance(path, str) and "/" in path and path.rsplit("/", 1)[-1] == name for path in candidates)
        for name, candidates in paths.items()), "Invalid attendance department lookup")
    return {name: set(candidates) for name, candidates in paths.items()}


def attendance_location(label, aliases):
    if not label:
        return set()
    return {label} if "/" in label else aliases.get(label, set())


def verified_loan(entries):
    ranges = []
    for _, row in entries:
        if row["actualSeconds"] == 0 and not row["punches"] and not row.get("loan"):
            continue
        if not row["actualSeconds"] or not row["punches"]:
            return False
        covered_seconds = 0
        for pair in row["punches"]:
            a, b = pair["start"], pair["end"]
            if not a or not b or a >= b or any(start < b and a < end for start, end in ranges):
                return False
            ranges.append((a, b))
            covered_seconds += (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
            if row.get("loan") and not any(s["start"] and s["end"] and s["start"] <= a and b <= s["end"]
                                           for s in row["shifts"]):
                return False
        if covered_seconds != row["actualSeconds"]:
            return False
    return True


def groups(stores, links):
    components = [{s} for s in stores]
    for pair in links:
        related = [part for part in components if pair & part]
        components = [part for part in components if not pair & part] + [set.union(*related)]
    return sorted(sorted(part) for part in components)


def compare_hours(departments, rows, expected):
    """Compare only identical direct-node scopes. Parent totals must never double-count children."""
    comparisons, evidence = [], defaultdict(list)
    for item in departments:
        path, day = item["path"], item["day"]
        label = item["item"]
        if not item["summary"] and (label == "实际出勤时长" or ("实际出勤" in label and "小时" in label)):
            evidence[path, day].append(item["value"])
    for (path, day), values in evidence.items():
        node = root_path(path, {p for p, d in expected if d == day})
        uid = expected[node, day]
        seconds = [r["actualSeconds"] for r in rows[uid, day]
                   if (r["path"] if r.get("loan") else r.get("attendancePath", r["path"])) == path]
        state = "unverified"
        if len(values) == 1 and values[0] is not None and seconds and None not in seconds:
            state = "matched" if sum(seconds) == Decimal(values[0]) * 3600 else "difference"
        comparisons.append({"storeId": uid, "path": path, "day": day, "state": state})
    return comparisons


def verify(value, root):
    scope = value["scope"]
    expected = coverage(scope)
    stores = {(uid, day) for (_, day), uid in expected.items()}
    covered, originals, refs, departments = defaultdict(set), [], defaultdict(list), []
    observed = datetime.fromisoformat(value["observedAt"])
    require(observed.tzinfo, "Observation offset required")
    by_person, links, current_links = defaultdict(list), defaultdict(list), set()
    unresolved_people = {}
    ordinary, loans, pending = Counter(), Counter(), {}
    verified_loan_cells = set()
    zeros, closed, blocked_closure, known_open = set(), set(), set(), set()
    aliases = attendance_paths(value)
    workflow = value.get("workflow")
    active_paths = defaultdict(dict)
    for (path, day), uid in expected.items():
        active_paths[day][path] = uid

    def mark(cells, reason):
        for cell in cells:
            key = expected[cell], cell[1]
            if reason in ("incomplete_export", "unstable_export"):
                pending[key] = reason
            else:
                pending.setdefault(key, reason)

    # A multi-node or multi-day export cannot prove an individual zero.
    for check in value.get("zeroChecks", []):
        view = check["before"]
        require(check["kind"] == "daily" and filters(view) == filters(check["after"])
                and view.get("closed") is True and check["after"].get("closed") is True and view["rowCount"] == 0,
                "Expected a closed, independently verified empty daily query")
        cells = request(scope, view, "daily")
        require(len(cells) == 1 and not cells & zeros and closed_cells(view, cells),
                "Expected one unique closed node and day")
        zeros.update(cells)
    # Retain prior links long enough to replace both sides of a correction.
    for pair in value.get("previousLinks", []):
        day = pair["day"]
        if day not in dates(scope["window"]):
            continue
        ids = set(pair["storeIds"])
        active = {uid for uid in ids if (uid, day) in stores}
        if ids != active:
            for uid in active:
                pending[uid, day] = "linked_store_out_of_scope"
        elif active:
            links[day].append(active)

    for slice_index, report in enumerate(value["reports"]):
        kind, view, after = report["kind"], report["before"], report["after"]
        daily = kind == "daily"
        cells = request(scope, view, kind)
        require(not covered[kind] & cells, "Overlapping export slices")
        covered[kind].update(cells)
        if filters(view, omit_closure=daily) != filters(after, omit_closure=daily):
            after_cells = request(scope, after, kind)
            require(workflow and kind in ("daily", "loan"), "Source or filters changed")
            mark(cells | after_cells, "unstable_export")
            continue
        if daily:
            confirmed = closed_cells(view, cells) & closed_cells(after, cells)
            closed.update(confirmed)
            if not (closure_absent(view) and closure_absent(after)):
                blocked_closure.update(cells - confirmed)
                for readback in (view, after):
                    if "closures" in readback:
                        known_open.update((item["path"], item["day"]) for item in readback["closures"]
                                          if item.get("closed") is False)
                    elif readback.get("closed") is False and len(cells) == 1:
                        known_open.update(cells)
                if workflow:
                    mark(cells - confirmed, "not_closed")
            if report.get("deferred") is True:
                require(len(cells) == 1 and not confirmed and not report.get("file"),
                        "Only defer one unverified node and day")
                mark(cells, "not_closed")
                continue
        independent_zero = (daily and len(cells) == 1 and not view["rowCount"] and confirmed
                            and view.get("closed") is True and after.get("closed") is True)
        if not view["rowCount"] and not report.get("file"):
            if independent_zero:
                zeros.update(cells)
            if kind == "loan":
                verified_loan_cells.update(cells)
            continue
        try:
            book = parse(report.get("file"), kind, workflow=workflow)
            require(view["rowCount"] == book["count"], "Incomplete export count", "count_mismatch")
        except ValidationError as error:
            if not workflow or kind == "department":
                raise
            gap = error.code if error.code in FORMAT_CODES else "incomplete_export"
            if gap in FORMAT_CODES:
                source = Path(report["file"]).absolute()
                key = request_key(kind, view)
                checksum = sha256(source.read_bytes()).hexdigest()
                originals.append({"kind": kind, "sha256": checksum, "gap": gap,
                                  "request": key, "file": str(source)})
                if gap == "missing_header" and source.parent == root and (root / (key + ".request")).is_file():
                    save(root / (key + ".missing-header.json"),
                         {"sha256": checksum, "scopeHash": digest(scope), "before": filters(view)})
            mark(cells, gap)
            continue
        except (OSError, TypeError, ValueError, KeyError, BadZipFile, ParseError, InvalidFileException):
            if not workflow or kind == "department":
                raise
            mark(cells, "incomplete_export")
            continue
        original = {"kind": kind, "sha256": book["sha256"], "count": book["count"]}
        if book.get("duplicateHeaders"):
            original["duplicateHeaders"] = book["duplicateHeaders"]
        originals.append(original)
        if kind == "department":
            for item in book["rows"]:
                require((root_path(item["path"], view["paths"]), item["day"]) in cells,
                        "Department outside selected range")
                departments.append(item)
            continue
        if independent_zero:
            zeros.update(cells)
        if kind == "loan":
            verified_loan_cells.update(cells)

        for line, day, home, row, facts in book["rows"]:
            paths = active_paths[day]
            home_root = mapped_root(home, paths)
            attendance_label = row.pop("attendancePath", "").strip()
            candidates = attendance_location(attendance_label, aliases)
            attendance = next(iter(candidates)) if len(candidates) == 1 else None
            attendance_root = mapped_root(attendance, paths)
            if daily:
                work_root = home_root if not workflow and not attendance_label else attendance_root
                selected = (home_root, day) in cells or (work_root, day) in cells
            else:
                work_root = mapped_root(row["path"], paths)
                selected = (work_root, day) in cells
            related = {(p, day) for p in (home_root, work_root) if p}
            if not selected or not home_root or not work_root:
                # If the row cannot be anchored to its query at all, preserve that slice.
                related.update((p, day) for candidate in candidates if (p := mapped_root(candidate, paths)))
                if not selected or (daily and not candidates):
                    related.update({cell for cell in cells if cell[1] == day} or cells)
                reason = "attendance_path_missing" if daily and not attendance_label else "attendance_path_conflict"
                mark(related, reason)
                unresolved_people[day, row["externalId"]] = reason
                continue
            uid, home_uid = paths[work_root], paths[home_root]
            if uid != home_uid:
                pair = {uid, home_uid}
                links[day].append(pair)
                current_links.add((day, tuple(sorted(pair))))
                row["homeStoreId"] = home_uid
            if attendance:
                row["attendancePath"] = attendance
            if "未收档" in (row.get("status"), facts.get("收档状态"), facts.get("状态")):
                known_open.add((work_root, day))
                blocked_closure.add((work_root, day))
                closed.discard((work_root, day))
                mark(related, "not_closed")
            if not daily:
                row.update(loan=True, homeStoreId=home_uid)
                if not attendance_label:
                    row["attendancePath"] = row["path"]
                if home_uid == uid:
                    mark(related, "ambiguous_loan")
                if attendance_label and attendance_root != work_root:
                    related.update((p, day) for candidate in candidates if (p := mapped_root(candidate, paths)))
                    mark(related, "attendance_path_conflict")
                    unresolved_people[day, row["externalId"]] = "attendance_path_conflict"
            by_person[day, row["externalId"]].append((uid, work_root, row, slice_index, facts))
            refs[uid, day].append([book["sha256"], line])
    if departments:
        save(root / "department.json", departments)

    owners, employees, rows = defaultdict(set), defaultdict(set), defaultdict(list)
    for (day, external), entries in by_person.items():
        regular = [entry for entry in entries if not entry[2].get("loan")]
        borrowed = [entry for entry in entries if entry[2].get("loan")]
        if len(regular) > 1:
            first = regular[0]
            if (len({entry[3] for entry in regular}) == len(regular)
                    and all((entry[:3], entry[4]) == (first[:3], first[4]) for entry in regular)):
                regular = [first]
        unique = regular + borrowed
        settlements = [(uid, row) for uid, _, row, _, _ in unique]
        homes = {row.get("homeStoreId", uid) for uid, row in settlements}
        if len(regular) > 1 or (borrowed and (len(homes) != 1 or not verified_loan(settlements))):
            for uid, row in settlements:
                pending.setdefault((uid, day), "duplicate_or_unresolved_loan")
                pending.setdefault((row.get("homeStoreId", uid), day), "duplicate_or_unresolved_loan")
        for uid, path, row, _, _ in unique:
            if reason := unresolved_people.get((day, external)):
                pending.setdefault((uid, day), reason)
                pending.setdefault((row.get("homeStoreId", uid), day), reason)
            (loans if row.get("loan") else ordinary)[path, day] += 1
            rows[uid, day].append(row)
    required = {"daily", "loan"} if workflow else {r["kind"] for r in value["reports"]}
    require(required, "Report selection required")
    evidence = defaultdict(list)
    require(zeros <= covered["daily"], "Independent zero outside selected daily coverage")
    contradictory = zeros.intersection(ordinary)
    if contradictory:
        require(workflow, "Contradictory daily evidence")
        mark(contradictory, "contradictory_daily")
        zeros.difference_update(contradictory)
    closed.update(zeros - blocked_closure)
    for cell, uid in sorted(expected.items()):
        path, day = cell
        if any(cell not in covered[k] for k in required):
            pending.setdefault((uid, day), "missing_slice")
        elif "daily" in required and cell not in ordinary and cell not in zeros:
            pending.setdefault((uid, day), "missing_daily")
        evidence[uid, day].append({
            "path": path, "closed": True if cell in closed else False if cell in known_open else None,
            "daily": ordinary[cell] if cell in ordinary and cell not in blocked_closure else 0 if cell in zeros else None,
            "loan": loans[cell] if cell in verified_loan_cells else None,
            "zeroConfirmed": cell in zeros and cell not in blocked_closure,
        })
    ready = []
    for day in dates(scope["window"]):
        # Independent groups can be committed and resumed separately. Never split
        # a cross-store record or its reversal. The launcher handles transport chunks.
        for group in groups({uid for uid, d in stores if d == day}, links[day]):
            if any((uid, day) in pending for uid in group):
                reason = ("linked_store_not_closed" if any(pending.get((uid, day)) == "not_closed" for uid in group)
                          else "linked_store_pending")
                for uid in group:
                    pending.setdefault((uid, day), reason)
                continue
            ready.append((day, group))

    for (uid, day), store_rows in rows.items():
        if (uid, day) in pending:
            continue
        for row in store_rows:
            owner = (row.get("homeStoreId", uid), row["name"])
            owners[row["externalId"]].add(owner)
            employees[owner].add(row["externalId"])
    for (uid, _), store_rows in rows.items():
        for row in store_rows:
            owner = (row.get("homeStoreId", uid), row["name"])
            if len(owners[row["externalId"]]) > 1 or len(employees[owner]) > 1:
                row["identityConflict"] = True

    batches = []
    for day, group in ready if workflow else ():
        entries = []
        for uid in group:
            nodes = [{"path": e["path"], "rows": e["daily"] + e["loan"],
                      **({"zeroConfirmed": True} if e["zeroConfirmed"] else {})}
                     for e in evidence[uid, day]]
            entries.append({"storeId": uid, "day": day, "coverage": nodes,
                            "rows": sorted(rows[uid, day], key=encode)})
        batch = {"companyRef": scope["companyRef"], "observedAt": value["observedAt"], "days": entries}
        if (len(entries) > 1000 or any(len(entry["rows"]) > 20000 for entry in entries)
                or len(encode(batch)) > 16 * 1024 ** 2):
            for uid in group:
                pending[uid, day] = "atomic_batch_limit"
            continue
        key = digest(batch)
        save(root / (key + ".json"), batch)
        batches.append({"day": day, "storeIds": group, "sourceHash": key})
    comparisons = compare_hours(departments, rows, expected) if ordinary and departments else []
    result = {"departmentChecks": comparisons, "parserVersion": 3, "scope": scope, "observedAt": value["observedAt"],
              "originals": originals, "links": [{"day": day, "storeIds": ids} for day, ids in sorted(current_links)],
              "batches": batches, "days": [
                  {"storeId": uid, "day": day, "count": len(rows[uid, day]), "references": refs[uid, day],
                   "coverage": evidence[uid, day],
                   "actualSeconds": sum(r["actualSeconds"] for r in rows[uid, day])
                   if (uid, day) not in pending and (rows[uid, day] or "daily" in required)
                   and all(r["actualSeconds"] is not None for r in rows[uid, day]) else None,
                   "gap": pending.get((uid, day))} for uid, day in sorted(stores)]}
    save(root / (digest(result) + ".manifest.json"), result)
    return {"manifest": digest(result), "batches": len(batches), "gaps": len(pending), "storeDays": len(stores)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["preflight", "reserve", "recover", "verify",
                                              "columns", "reexport"])
    parser.add_argument("input", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        value = json.loads(args.input.read_bytes())
        root = args.directory.absolute()
        require(not any(p.is_symlink() for p in [root, *root.parents]), "Private directory required")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(os.name == "nt" or not root.stat().st_mode & 0o077, "Private directory required")
        if args.operation == "columns":
            result = column_check(value, value.get("kind", "daily") if isinstance(value, dict) else "daily")
            print(json.dumps(result))
            return 0 if result["ok"] else 1
        elif args.operation == "preflight":
            result = preflight(root, value)
        elif args.operation == "verify":
            result = verify(value, root)
        elif args.operation == "reexport":
            result = reexport(root, value)
        else:
            result = reserve(root, value, args.operation == "recover")
        print(json.dumps(result))
        return 1 if result.get("gaps") else 0
    except ValidationError as error:
        print(str(error), file=sys.stderr)
    except FileExistsError:
        print("Request already reserved. Reconcile it before continuing.", file=sys.stderr)
    except Exception as error:
        # Spreadsheet exception strings may include contents, so emit only a category.
        print("Unverified export. Check scope, columns, counts, totals and files.", type(error).__name__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
