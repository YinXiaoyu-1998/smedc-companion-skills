"""Read only the fields selected for Lecai. Error messages never contain row values."""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from openpyxl import load_workbook

SHANGHAI = timezone(timedelta(hours=8))
ALIASES = {"部门完整路径": "部门", "部门路径": "部门", "所在部门": "部门",
           "考勤部门路径": "考勤部门", "考勤部门完整路径": "考勤部门",
           "借调时间": "借调时段", "有效打卡": "有效打卡数据", "日期": "考勤日期",
           "最终考勤结果": "当日最终考勤结果"}
CLOCK = re.compile(r"(次日|翌日|\+1)?\s*(\d{1,2}):(\d\d)(?::(\d\d))?")
DAILY_COLUMNS = (
    "工号", "姓名", "部门", "考勤日期", "考勤部门", "班次时间", "有效打卡数据",
    "实际出勤时长_小时", "应出勤时长_小时", "排班工时", "当日最终考勤结果",
    "状态", "员工考勤确认", "班次",
)
LOAN_COLUMNS = (
    "工号", "姓名", "所在部门", "借调部门", "考勤日期", "考勤部门", "借调时段", "有效打卡数据",
    "实际出勤时长_小时", "应出勤时长_小时", "排班工时", "当日最终考勤结果",
    "状态", "员工考勤确认", "班次",
)
CONDITIONAL_COLUMNS = ("用工类型", "公休", "收档状态", "锁定状态")
FORMAT_CODES = {"missing_header", "header_conflict", "invalid_header", "hours_mismatch", "count_mismatch"}


class ValidationError(ValueError):
    """A static, safe diagnostic which never contains worksheet data."""

    def __init__(self, reason, code=None):
        super().__init__(reason)
        self.code = code


def require(condition, reason, code=None):
    if not condition:
        raise ValidationError(reason, code)


def canonical_header(value):
    label = re.sub(r"\s+", "", str(value or ""))
    for key in ("实际出勤时长", "应出勤时长", "排班工时"):
        if re.fullmatch(key + r"(?:[\W_]*小时[\W_]*)?", label):
            return key
    for key in ("实际出勤", "应出勤"):
        if re.fullmatch(key + r"[\W_]*小时[\W_]*", label):
            return key + "时长"
    if re.fullmatch(r"日?出勤项", label):
        return "出勤项"
    return ALIASES.get(label, label)


def same_cell(left, right):
    return type(left) is type(right) and left == right


def column_check(value, kind="daily"):
    """Validate the checked-column readback before any export click."""
    require(isinstance(value, dict) and kind in ("daily", "loan") and value.get("kind", kind) == kind,
            "Expected matching attendance column readback", "invalid_header")
    selected, visible = value.get("selected"), value.get("visible")
    require(isinstance(selected, list), "Column selection readback required", "invalid_header")
    require(all(isinstance(x, str) for x in selected), "Invalid selected columns", "invalid_header")
    require(isinstance(visible, list) and all(isinstance(x, str) for x in visible),
            "Invalid visible columns", "invalid_header")
    chosen = [canonical_header(x) for x in selected]
    require(all(chosen) and len(chosen) == len(set(chosen)), "Duplicate or empty selected column", "invalid_header")
    seen = {canonical_header(x) for x in visible}
    standard = list(DAILY_COLUMNS if kind == "daily" else LOAN_COLUMNS)
    required = standard + [name for name in CONDITIONAL_COLUMNS if canonical_header(name) in seen]
    missing = [name for name in required if canonical_header(name) not in chosen]
    allowed = {canonical_header(name) for name in required} | {"序号"}
    require(set(chosen) <= allowed, "Unexpected export columns", "invalid_header")
    return {"ok": not missing, "kind": kind, "standard": standard,
            "conditional": list(CONDITIONAL_COLUMNS), "required": required,
            "selected": selected, "visible": visible, "missing": missing}


def require_columns(value, kind="daily"):
    result = column_check(value, kind)
    require(result["ok"], "Missing selected columns", "missing_header")
    return result


def number(value):
    if value is None or value in ("", "-", "--"):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError("Invalid hours", "hours_mismatch") from None
    require(result.is_finite() and result >= 0, "Invalid hours", "hours_mismatch")
    return result


def seconds(value):
    amount = number(value)
    if amount is None:
        return None
    require(amount <= 24, "Duration exceeds one day", "hours_mismatch")
    return int((amount * 3600).to_integral_value(rounding=ROUND_HALF_UP))


def day_text(value):
    try:
        if isinstance(value, datetime):
            return value.date().isoformat()
        return date.fromisoformat(str(value)).isoformat()
    except (TypeError, ValueError):
        raise ValidationError("Invalid attendance date", "invalid_header") from None


def clock(value, day):
    if not value.strip():
        return None
    match = CLOCK.fullmatch(value.strip())
    require(match, "Unknown time endpoint", "invalid_header")
    next_day, hour, minute, second = match.groups()
    if hour == "24" and minute == "00" and second in (None, "00") and not next_day:
        next_day, hour = True, "0"
    try:
        return datetime.combine(date.fromisoformat(day), time(int(hour), int(minute), int(second or 0)),
                                SHANGHAI) + timedelta(days=int(bool(next_day)))
    except ValueError:
        raise ValidationError("Invalid time endpoint", "invalid_header") from None


def intervals(value, day, shifts=()):
    """Preserve empty endpoints. An overnight shift can date an otherwise orphaned end."""
    if value is None or value == "":
        return []
    parts = re.split(r"\s*[|｜;；\n]\s*", str(value).strip())
    result = []
    for index, part in enumerate(parts):
        pair = re.split(r"[-–~至]", part)
        require(len(pair) == 2, "Unknown interval format", "invalid_header")
        start, end = (clock(token, day) for token in pair)
        if start and end and end < start and end.date() == date.fromisoformat(day):
            end += timedelta(days=1)
        if len(parts) == len(shifts) and not start and end and shifts[index]["end"]:
            anchor = datetime.fromisoformat(shifts[index]["end"])
            if anchor - end > timedelta(hours=12):
                end += timedelta(days=1)
        require(not (start and end) or start < end <= start + timedelta(days=1),
                "Invalid interval", "invalid_header")
        result.append({"start": start.isoformat() if start else None, "end": end.isoformat() if end else None})
    return result


def employee(row, loan, audit=None):
    day = day_text(row["考勤日期"])
    for field in ["姓名", "工号", "部门"] + (["借调部门"] if loan else []):
        require(isinstance(row[field], str) and row[field].strip(),
                "Missing or non-text employee key or path", "invalid_header")
    shifts = intervals(row["借调时段" if loan else "班次时间"], day)
    item = {"name": row["姓名"], "externalId": row["工号"], "path": row["借调部门" if loan else "部门"],
            "actualSeconds": seconds(row["实际出勤时长"]), "shifts": shifts,
            "punches": intervals(row["有效打卡数据"], day, shifts)}
    for source, target in (("排班工时", "plannedSeconds"), ("应出勤时长", "dueSeconds")):
        if source in row:
            item[target] = seconds(row[source])
    for source, target in (("考勤部门", "attendancePath"), ("用工类型", "employmentType"),
                           ("当日最终考勤结果", "status")):
        if row.get(source):
            item[target] = str(row[source])
    for source, target in (("锁定状态", "locked"), ("员工考勤确认", "confirmed")):
        raw = row.get(source)
        if source == "锁定状态" and raw is None and row.get("状态") in ("未锁定", "已锁定"):
            raw = row["状态"]
        if raw in ("已锁定", "已确认", "是", "锁定", True):
            item[target] = True
        elif raw in ("未锁定", "未确认", "待确认", "否", False):
            item[target] = False
    # Keep source facts beyond the normalized upload fields for slice deduplication.
    # Normalize the attendance label separately against the verified organization tree.
    facts = {field: value for field, value in row.items() if field not in ("序号", "考勤部门")}
    if audit:
        facts["__duplicateHeaders__"] = audit
    return day, row["部门"], item, facts


def department(headers, data):
    require(headers[:3] == ["序号", "部门", "出勤项"] and headers[-1] in ("合计", "总计"),
            "Expected a daily department report", "invalid_header")
    dates = [day_text(x) for x in headers[3:-1]]
    require(dates, "Missing department dates", "missing_header")
    output = []
    current = None
    for line, row in data:
        current = row.get("部门") or current
        require(current and row.get("出勤项"), "Missing department key", "invalid_header")
        values = [number(row[k]) for k in headers[3:-1]]
        total = number(row[headers[-1]])
        if total is not None:
            require(sum(x for x in values if x is not None) == total,
                    "Department total mismatch", "hours_mismatch")
        for day, amount in zip(dates, values):
            output.append({"line": line, "path": current, "item": row["出勤项"], "day": day,
                           "value": str(amount) if amount is not None else None,
                           "summary": str(current).endswith(("总计", "合计", "汇总", "小计"))})
    return output


# Unknown columns never populate normalized attendance. Keep all their values
# in local slice comparisons even when the provider repeats a display label.
USED_COLUMNS = {canonical_header(key) for key in (*DAILY_COLUMNS, *LOAN_COLUMNS, *CONDITIONAL_COLUMNS, "序号")}


def parse(path, kind, *, workflow=False):
    path = Path(path).absolute()
    require(path.suffix.lower() == ".xlsx" and not any(p.is_symlink() for p in [path, *path.parents])
            and 0 < path.stat().st_size <= 64 * 1024 ** 2, "Expected a completed XLSX")
    raw = path.read_bytes()
    with ZipFile(BytesIO(raw)) as archive:
        require(sum(part.file_size for part in archive.infolist()) <= 256 * 1024 ** 2
                and archive.testzip() is None, "Invalid XLSX archive")
    book = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
    try:
        require(len(book.worksheets) == 1, "Unexpected worksheet count", "invalid_header")
        sheet = book.active
        sheet.reset_dimensions()  # Some complete exports report A1 only.
        lines = iter(sheet.values)
        header_row = next(lines, None)
        require(header_row is not None, "Missing header row", "missing_header")
        raw_headers = [str(x) if x is not None else "" for x in header_row]
        headers = [canonical_header(x) for x in raw_headers]
        require(all(headers), "Empty header", "invalid_header")
        groups = {}
        for index, name in enumerate(headers):
            groups.setdefault(name, []).append(index)
        duplicate_headers = [
            {"name": name, "count": len(indices), "headers": [raw_headers[i] for i in indices]}
            for name, indices in groups.items() if len(indices) > 1
        ]
        require(kind != "department" or not duplicate_headers, "Duplicate department header", "invalid_header")
        audit = tuple((item["name"], item["count"], tuple(item["headers"]))
                      for item in duplicate_headers) or None
        data = []
        for index, values in enumerate(lines, 2):
            if all(x in (None, "") for x in values):
                continue
            require(len(values) <= len(headers), "Missing header", "invalid_header")
            padded = [*values, *([None] * (len(headers) - len(values)))]
            row = {}
            for name, indices in groups.items():
                first = padded[indices[0]]
                if len(indices) > 1 and name not in USED_COLUMNS:
                    row[name] = tuple(padded[i] for i in indices)
                    continue
                for other in indices[1:]:
                    require(same_cell(first, padded[other]),
                            "Conflicting duplicate header values", "header_conflict")
                row[name] = first
            data.append((index, row))
        report = {"sha256": sha256(raw).hexdigest(), "count": len(data),
                  "duplicateHeaders": duplicate_headers}
        if kind == "department":
            return {**report, "rows": department(headers, data)}
        loan = kind == "loan"
        required = {"工号", "姓名", "部门", "考勤日期", "有效打卡数据", "实际出勤时长"}
        required.update(["借调部门", "借调时段"] if loan else ["班次时间"])
        if workflow and not loan:
            required.add("考勤部门")
        require(kind in ("daily", "loan") and required.issubset(groups),
                "Missing attendance header", "missing_header")
        if data and data[-1][1][headers[0]] in ("总计", "合计"):
            require(data[-1][1].get("姓名") in (None, ""), "Unexpected total row", "invalid_header")
            _, totals = data.pop()
            require(not data or number(totals["实际出勤时长"]) is not None,
                    "Missing actual hours total", "hours_mismatch")
            for key in ("实际出勤时长", "应出勤时长", "排班工时"):
                if key in totals and (total := number(totals[key])) is not None:
                    actual = sum(number(row[key]) or 0 for _, row in data)
                    require(abs(total - actual) < Decimal("0.000001"),
                            "Hours total mismatch", "hours_mismatch")
        for ordinal, (_, row) in enumerate(data, 1):
            if "序号" in row:
                require(str(row["序号"]) == str(ordinal),
                        "Missing or repeated serial number", "invalid_header")
        return {**report, "count": len(data),
                "rows": [(line, *employee(row, loan, audit)) for line, row in data]}
    finally:
        book.close()
