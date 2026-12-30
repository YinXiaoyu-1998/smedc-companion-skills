"""Build the synthetic #491 rehearsal without using or shipping customer workbooks."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from collect import dates, verify
from workbook import DAILY_COLUMNS, CONDITIONAL_COLUMNS

STORE = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"
END = "2027-01-03"
HEADERS = ["序号", "工号", "姓名", "部门", "考勤日期", "班次时间", "有效打卡数据", "考勤部门", "实际出勤时长_小时"]
LOAN = ["序号", "工号", "姓名", "所在部门", "借调部门", "考勤日期", "借调时段", "有效打卡数据", "实际出勤时长"]
COLUMNS = {"selected": [*DAILY_COLUMNS, *CONDITIONAL_COLUMNS[:3]],
           "visible": list(CONDITIONAL_COLUMNS[:3])}


def write(path, headers, rows, total=True, mislabel=False):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for i, row in enumerate(rows, 1):
        if headers == HEADERS and len(row) == len(headers) - 2:
            row = [*row[:-1], row[2], row[-1]]
        sheet.append([str(i), *row])
    if total:
        sheet.append(["总计", *[None] * (len(headers) - 2), sum(row[-1] or 0 for row in rows)])
    workbook.save(path)
    if mislabel:
        with ZipFile(path) as source:
            files = [(f, source.read(f)) for f in source.namelist()]
        with ZipFile(path, "w") as output:
            for name, data in files:
                if name.endswith("sheet1.xml"):
                    data = re.sub(b'<dimension ref="[^"]+"', b'<dimension ref="A1"', data)
                output.writestr(name, data)


def fixture(root, *, corrected=False, second=False, store=STORE, company="lc-01", path="集团/甲店",
            observed=None, window=None):
    window = window or {"startDate": "2026-12-28", "endDate": END}
    stores = [{"storeId": store, "storeName": "甲店", "paths": [path], "fromDay": window["startDate"]}]
    days = dates(window)
    rows = []
    for day in days:
        rows.extend([
            ["0001", "甲一", path + "/小时工", day, "10:00-12:00 | 17:00-19:00",
             "10:00:00-12:00:00 | 17:00:00-19:00:00", 4],
            ["0002", "甲二", path, day, "11:00-12:00", "11:00:00-12:00:00", 1],
            ["0003", "甲三", path, day, "11:30-13:00",
             "11:30:00-13:00:00" if corrected else "11:30:00- ", 1.5 if corrected else 1]])
        if second:
            rows.append(["0004", "乙一", "集团/乙店", day, None, None, 0])
    if second:
        stores.append({"storeId": SECOND, "storeName": "乙店", "paths": ["集团/乙店"],
                       "fromDay": window["startDate"]})
    scope = {"companyRef": company, "accountRef": "login-1", "window": window, "stores": stores}
    view = {"companyRef": company, "accountRef": "login-1", "window": window,
            "paths": [s["paths"][0] for s in stores], "rowCount": len(rows)}
    write(root / "daily.xlsx", HEADERS, rows, mislabel=True)
    write(root / "loan.xlsx", LOAN, [])
    direct_hours = 2.5 if corrected else 2
    write(root / "department.xlsx", ["序号", "部门", "日出勤项", *days, "合计"],
          [[path, "实际出勤时长", *([direct_hours] * len(days)), direct_hours * len(days)],
           [path + "/小时工", "实际出勤时长", *([4] * len(days)), 4 * len(days)]], total=False)
    reports = []
    for kind, count in [("daily", len(rows)), ("loan", 0), ("department", 2)]:
        filters = {**view, "rowCount": count}
        reports.append({"kind": kind, "before": filters, "after": deepcopy(filters),
                        "file": str(root / (kind + ".xlsx"))})
    return {"workflow": True, "scope": scope, "reports": reports, "columns": COLUMNS,
            "observedAt": observed or "2027-01-04T08:00:00+08:00"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--store", default=STORE)
    parser.add_argument("--company", default="lc-01")
    parser.add_argument("--path", default="集团/甲店")
    parser.add_argument("--corrected", action="store_true")
    parser.add_argument("--observed")
    args = parser.parse_args()
    root = args.directory.resolve()
    root.mkdir(parents=True, mode=0o700, exist_ok=False)
    value = fixture(root, store=args.store, company=args.company, path=args.path, corrected=args.corrected,
                    observed=args.observed)
    (root / "input.json").write_text(json.dumps(value, ensure_ascii=False))
    summary = verify(value, root)
    result = json.loads((root / (summary["manifest"] + ".manifest.json")).read_bytes())
    print(root / (result["batches"][-1]["sourceHash"] + ".json"))
