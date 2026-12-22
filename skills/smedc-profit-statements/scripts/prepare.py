"""Offline only. Generate strict financial payloads from an Agent-reviewed local recipe."""

from __future__ import annotations

import argparse
import json
import os
import re
import uuid
from decimal import Decimal, localcontext
from pathlib import Path

from read_workbook import CELL, read_book


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def short(text):
    return re.sub(r"\s+", "", text)


def label_key(text):
    return re.sub(
        r"^([一二三四五六七八九十0-9]+、|（[一二三四五六七八九十]+）)", "", short(text)
    )


def candidates(stores, hint):
    """Candidates aid local review only. Never choose a UUID automatically."""
    if not hint:
        return []
    alias = short(hint).removesuffix("店")
    return [
        s
        for s in stores
        if s["status"] == "confirmed" and alias and alias in short(s["name"])
    ]


def suggest(book, fallback):
    """Propose conventional month tabs. Other layouts require explicit blocks."""
    proposals = []
    filename_years = set(re.findall(r"(?<!\d)(?:20)?(\d{2})年", book["name"]))
    for name, page in book["sheets"].items():
        month = re.fullmatch(r"0?([1-9]|1[012])月", short(name))
        if page["hidden"] or not month:
            continue
        titles, values = [], []
        for address, raw in page["cells"].items():
            col, row = CELL.fullmatch(address).groups()
            if short(raw) in {"项目", "科目", "指标"}:
                titles.append((col, row))
            if short(raw) in {"本月", "本期金额", "本月金额"}:
                values.append((col, row))
        if len(titles) == 1 and len(values) == 1 and titles[0][1] == values[0][1]:
            label, row = titles[0]
            amount_column, _ = values[0]
            header = " ".join(
                v
                for k, v in page["cells"].items()
                if int(CELL.fullmatch(k)[2]) < int(row)
            )
            years = filename_years | set(re.findall(r"(?<!\d)(?:20)?(\d{2})年", header))
            months = set(map(int, re.findall(r"(?<!\d)(\d{1,2})月", header)))
            year = (
                int("20" + next(iter(years)))
                if len(years) == 1
                else fallback
                if not years
                else None
            )
            period = (
                f"{year:04}-{int(month[1]):02}"
                if year and not months - {int(month[1])}
                else None
            )
            proposals.append(
                {
                    "sheet": name,
                    "period": period,
                    "label": label,
                    "value": amount_column,
                    "first": int(row) + 1,
                }
            )
    return proposals


def amount(raw, factor):
    text = raw.strip().replace("−", "-").replace("（", "(").replace("）", ")")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1].strip()
    require(
        re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", text),
        "invalid money",
    )
    with localcontext() as ctx:
        ctx.prec = len(text) + 6
        number = Decimal(text.replace(",", "")) * factor
        result = format(number.normalize(), "f") if number else "0"
    require(
        re.fullmatch(r"-?\d{1,18}(?:\.\d{1,12})?", result),
        "money exceeds contract precision",
    )
    return result


def version(value):
    require(
        isinstance(value, str) and re.fullmatch(r"0|[1-9]\d{0,18}", value),
        "invalid version",
    )
    return value


def statement(book, spec, block, rules, directory):
    period = block["period"]
    require(
        isinstance(period, str) and re.fullmatch(r"[1-9]\d{3}-(0[1-9]|1[0-2])", period),
        "unconfirmed period",
    )
    uid = block.get("storeId", spec.get("storeId"))
    require(
        isinstance(uid, str) and str(uuid.UUID(uid)) == uid, "expected directory UUID"
    )
    matches = [
        s
        for s in directory["stores"]
        if s["storeId"] == uid and s["status"] == "confirmed"
    ]
    require(len(matches) == 1, "store not active in enterprise")
    page = book["sheets"][block["sheet"]]
    require(not page["hidden"], "hidden worksheet")
    month_tab = re.fullmatch(r"0?([1-9]|1[012])月", short(page["name"]))
    if month_tab:
        require(
            int(month_tab[1]) == int(period[5:]), "period contradicts worksheet month"
        )
    first, last = block["first"], block.get("last", 1048576)
    require(
        isinstance(first, int)
        and isinstance(last, int)
        and 1 <= first <= last <= 1048576,
        "invalid row range",
    )
    label, value = block["label"], block["value"]
    require(
        label != value and all(re.fullmatch("[A-Z]{1,3}", c) for c in (label, value)),
        "invalid columns",
    )
    cells = page["cells"]
    keys = {
        k
        for k in (*cells, *page["errors"])
        if CELL.fullmatch(k)[1] in (label, value)
        and first <= int(CELL.fullmatch(k)[2]) <= last
    }
    errors = keys.intersection(page["errors"])
    require(not errors, f"check formula/error cells {sorted(errors)[:10]}")
    if book["format"] == "xls" or keys.intersection(page["cached"]):
        require(spec.get("verifiedCaches") is True, "check formula caches first")
    unit = block.get("unit", spec.get("unit"))
    require(unit in ("元", "千元", "万元"), "confirm CNY unit")
    multiplier = {"元": 1, "千元": 1000, "万元": 10000}[unit]
    policy = block.get("policyId", spec.get("policyId", "unknown"))
    basis = block.get("accountingBasis", spec.get("accountingBasis", "unknown"))
    require(
        re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", policy) and policy in rules["policyIds"],
        "unknown policy",
    )
    require(basis in ("unknown", "accrual", "cash"), "invalid accounting basis")
    expected = version(block.get("expectedVersion", "0"))
    require(
        expected == "0" or block.get("confirmedReplace") is True,
        "confirm complete replacement",
    )
    mapping = rules["map"] | spec.get("map", {}) | block.get("map", {})
    lines, trace = {}, {}
    for k in sorted(keys, key=lambda x: int(CELL.fullmatch(x)[2])):
        col, row = CELL.fullmatch(k).groups()
        if col != value:
            continue
        metric = label_key(cells.get(label + row, ""))
        code = block.get("byCell", {}).get(k) or (
            mapping.get(metric) if metric else None
        )
        require(isinstance(code, str) and code, f"{k}: unresolved label")
        if code in ("@rate", "@subtotal", "@duplicate", "@comparison", "@header"):
            trace[k] = code
            continue
        factor = -multiplier if code.startswith("-") else multiplier
        code = code.removeprefix("-")
        require(
            re.fullmatch(r"(?:custom:)?[a-z][a-z0-9_]{0,55}", code)
            and code in rules["metricCodes"],
            f"{k}: unregistered metric",
        )
        require(code not in lines, f"{k}: duplicate metric {code}")
        try:
            lines[code] = amount(cells[k], factor)
        except ValueError as error:
            raise ValueError(f"{k}: {error}") from error
        trace[k] = code
    require(1 <= len(lines) <= 300, "invalid statement line count")
    require(
        policy != "standard-v1" or "management_profit" not in lines,
        "management policy required",
    )
    # Only use service identities with every component present, plus reviewed local assertions.
    checks = list(block.get("check", spec.get("check", [])))
    for rule in rules.get("equations", []):
        if rule.get("policyId", policy) != policy:
            continue
        if {rule["total"], *rule["add"], *rule["subtract"]} <= lines.keys():
            terms = rule["add"] + ["-" + code for code in rule["subtract"]]
            checks.append({"total": rule["total"], "terms": terms})
    for equality in checks:
        with localcontext() as ctx:
            ctx.prec = 40
            terms = equality["terms"]
            require(terms, "missing reconciliation terms")
            expected_total = sum(
                Decimal(lines[t.removeprefix("-")]) * (-1 if t.startswith("-") else 1)
                for t in terms
            )
            require(
                abs(expected_total - Decimal(lines[equality["total"]]))
                <= Decimal("0.01"),
                "reconciliation failed",
            )
    result = {
        "storeId": uid,
        "directoryVersion": version(matches[0]["version"]),
        "period": period,
        "currency": "CNY",
        "accountingBasis": basis,
        "policyId": policy,
        "operation": "create" if expected == "0" else "replace",
        "expectedVersion": expected,
        "lines": [{"code": c, "amount": a} for c, a in sorted(lines.items())],
    }
    return result, trace


def encode(record):
    return json.dumps(
        record, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def batches(enterprise, statements):
    require(
        isinstance(enterprise, str) and enterprise.strip() and len(enterprise) <= 128,
        "invalid enterprise",
    )
    payload = None
    count = 0
    for row in statements:
        if payload and (
            len(payload["statements"]) >= 12 or count + len(row["lines"]) > 2000
        ):
            yield payload
            payload = None
        if payload is None:
            payload = {
                "enterpriseKey": enterprise,
                "statementType": "profit_and_loss",
                "schemaVersion": "1.0",
                "dictionaryVersion": "1.0",
                "idempotencyKey": str(uuid.uuid4()),
                "statements": [],
            }
            count = 0
        payload["statements"].append(row)
        count += len(row["lines"])
        require(len(encode(payload)) <= 512 * 1024, "batch too large")
    if payload:
        yield payload


def prepare(config):
    directory = config["directory"]
    require(config["enterpriseKey"] == directory["enterpriseKey"], "wrong directory")
    require(config["dictionaryVersion"] == "1.0", "unsupported dictionary")
    statements, traces, seen = [], [], set()
    for spec in config["files"]:
        book = read_book(Path(spec["path"]))
        require(spec["blocks"], "missing sheet selections")
        detected = {
            b["sheet"]: b["period"]
            for b in suggest(book, int(spec.get("fallbackYear", 0)))
        }
        for block in spec["blocks"]:
            try:
                if (
                    block["sheet"] in detected
                    and block.get("confirmedPeriod") is not True
                ):
                    require(
                        detected[block["sheet"]] == block["period"],
                        "missing or contradictory period evidence",
                    )
                data, trace = statement(book, spec, block, config, directory)
                key = data["storeId"], data["period"]
                require(key not in seen, "duplicate store month")
                seen.add(key)
                statements.append(data)
                traces.append(
                    {
                        "file": book["name"],
                        "sheet": block["sheet"],
                        "storeId": key[0],
                        "period": key[1],
                        "cells": trace,
                    }
                )
            except (ValueError, KeyError) as error:
                raise ValueError(
                    f"{book['name']} / {block.get('sheet')}: {error}"
                ) from error
    require(statements, "empty selection")
    return list(batches(directory["enterpriseKey"], statements)), traces


def reconcile(payload, receipt, result):
    """Compare one submitted batch with its receipt and the exact store-month read-back."""

    def index(items):
        indexed = {(item["storeId"], item["period"]): item for item in items}
        require(len(indexed) == len(items), "duplicate store month")
        return indexed

    def metrics(item):
        values = {line["code"]: Decimal(line["amount"]) for line in item["lines"]}
        require(len(values) == len(item["lines"]), "duplicate metric")
        return values

    require(receipt["status"] == "committed", "receipt not committed")
    require(result["enterpriseKey"] == payload["enterpriseKey"], "wrong enterprise")
    require(not result.get("nextCursor"), "incomplete query pages")
    requested = index(payload["statements"])
    saved = index(receipt["items"])
    found = index(result["items"])
    require(
        requested and requested.keys() == saved.keys() == found.keys(),
        "store/month mismatch",
    )
    for key, sent in requested.items():
        actual = found[key]
        require(saved[key]["version"] == actual["version"], "version mismatch")
        require(
            all(
                sent[k] == actual[k]
                for k in ("policyId", "currency", "accountingBasis")
            ),
            "basis mismatch",
        )
        require(metrics(sent) == metrics(actual), "metric mismatch")


def write(path, record):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(encode(record))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    scan = modes.add_parser("inspect")
    scan.add_argument("paths", type=Path, nargs="+")
    scan.add_argument("--fallback-year", type=int)
    scan.add_argument("--out", type=Path, required=True)
    build = modes.add_parser("build")
    build.add_argument("--config", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    check = modes.add_parser("check")
    for key in ("payload", "receipt", "result"):
        check.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "check":
        reconcile(
            *(
                json.loads(path.read_text(encoding="utf-8"))
                for path in (args.payload, args.receipt, args.result)
            )
        )
        print("All store months, versions and metrics match.")
        return
    if args.mode == "inspect":
        args.out.mkdir(mode=0o700)
        for index, path in enumerate(args.paths, 1):
            book = read_book(path)
            book["suggestedBlocks"] = suggest(book, args.fallback_year)
            write(args.out / f"local-{index:03}.json", book)
        print(f"Inspected {len(args.paths)} files. Check local files before mapping.")
    else:
        payloads, traces = prepare(json.loads(args.config.read_text(encoding="utf-8")))
        args.out.mkdir(mode=0o700)
        write(args.out / "local-trace.json", traces)
        for i, payload in enumerate(payloads, 1):
            write(args.out / f"batch-{i:03}.json", payload)
        print(
            f"Prepared {len(traces)} statements in {len(payloads)} batches. Nothing sent."
        )


if __name__ == "__main__":
    main()
