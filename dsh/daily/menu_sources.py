"""Local verification for the four menu sources owned by workstream 08.

``verify(frozen, item, file_path, observation)`` projects one plan item from
``dsh.daily.plan`` onto the real, existing menu-source verifier CLI and adds
the frozen-scope binding.  It never writes a file, starts a download or talks
to a service.  ``observation`` is the caller's page readback evidence; its
shape is documented in ``dsh/menu/README.md`` and checked here for the fields
that a page -- not a spreadsheet -- has to prove.

Only these sources are handled: item_sales, coupon_redemptions,
coupon_redemptions_partial, store_dish_catalog and store_cost_cards.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .inputs import check_frozen
from .plan import shared_modules
from .util import DailyError, digest, file_sha256

OWNED = frozenset({
    "item_sales", "coupon_redemptions", "coupon_redemptions_partial",
    "store_dish_catalog", "store_cost_cards",
})
BASE = {"coupon_redemptions_partial": "coupon_redemptions"}
SKILL = {
    "item_sales": "smedc-download-meituan-item-sales",
    "coupon_redemptions": "smedc-download-meituan-coupon-redemptions",
    "store_dish_catalog": "smedc-download-meituan-store-dish-catalog",
    "store_cost_cards": "smedc-download-meituan-cost-cards",
}
TITLES = {
    "item_sales": {"品项销售明细", "菜品销售明细"},
    "coupon_redemptions": {"团购核销明细", "团购核销明细（新）", "团购核销明细(新)"},
    "store_dish_catalog": {"门店数据导出"},
    "store_cost_cards": {"门店成本卡设置", "门店成本卡"},
}
# Page readbacks use the same canonical labels as the exported condition row.
ITEM_FIXED = {"菜品分类", "菜品名称", "菜品标签", "订单分类", "订单来源", "新订单来源",
              "订单子来源", "订单号/原单号", "点菜员", "星期", "标识", "桌台区域",
              "菜品下单来源", "出品部门"}
ITEM_REQUIRED = {"菜品类型", "销售方式", "品项类型", "菜品分类", "订单分类", "订单来源",
                 "订单子来源", "菜品名称", "出品部门"}
ITEM_SPLIT = {"加料(配菜)单独统计", "加料（配菜）单独统计", "堂食餐盒单独统计",
              "加料单列", "餐盒单列", "加料拆分", "餐盒拆分"}
ITEM_ITEMTYPE = {"菜品(含菜品绑定的做法加料及餐盒)", "菜品含关联做法加料餐盒",
                 "菜品（含关联做法、加料、餐盒）", "菜品(含关联做法、加料、餐盒)"}
COUPON_ALL = {"团购平台", "平台", "收银项目名称", "项目名称", "券类型", "操作人",
              "团购券码", "订单编号", "订单来源"}
COUPON_REQUIRED = {"团购平台", "券类型", "操作类型"}
ALL = {"全部", "不限"}
NEGATIVE = {"未选中", "否", "不单列", "不拆分"}


class _Reject(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _reject(code):
    raise _Reject(code)


def _tokens(value):
    """Normalise a readback value; None means it cannot describe a selection."""
    if isinstance(value, list):
        return {str(v).strip() for v in value if str(v).strip()}
    if isinstance(value, str):
        return {v.strip() for v in re.split(r"[,，、+]", value) if v.strip()}
    return None


def _is_all(value):
    return value in ALL if isinstance(value, str) else False


def _check_item_filters(filters):
    if not isinstance(filters, dict):
        return {"PAGE_FILTERS"}
    codes = set()
    for key in ITEM_REQUIRED - set(filters):
        codes.add("PAGE_FILTER_MISSING")
    for key, value in filters.items():
        if key in ITEM_FIXED or key == "销售金额":
            if not _is_all(value) and not (key == "销售金额" and value == "--"):
                codes.add("PAGE_FILTER_RESTRICTED")
        elif key == "销售方式":
            if not (_is_all(value) or _tokens(value) == {"销售", "退菜"}):
                codes.add("PAGE_FILTER_SALES_MODE")
        elif key == "菜品类型":
            if not (_is_all(value) or _tokens(value) == {"单品", "套餐明细"}):
                codes.add("PAGE_FILTER_ITEM_TYPE")
        elif key == "品项类型":
            if value not in ITEM_ITEMTYPE:
                codes.add("PAGE_FILTER_ITEM_KIND")
        elif key in ITEM_SPLIT:
            if value not in NEGATIVE:
                codes.add("PAGE_FILTER_SPLIT")
        else:
            codes.add("PAGE_FILTER_UNKNOWN")
    for key in ("销售方式", "菜品类型", "品项类型"):
        if key in filters and not _valid_choice(key, filters[key]):
            codes.add("PAGE_FILTER_CHOICE")
    return codes


def _valid_choice(key, value):
    if key == "销售方式":
        return _is_all(value) or _tokens(value) == {"销售", "退菜"}
    if key == "菜品类型":
        return _is_all(value) or _tokens(value) == {"单品", "套餐明细"}
    return value in ITEM_ITEMTYPE


def _check_coupon_filters(filters):
    if not isinstance(filters, dict):
        return {"PAGE_FILTERS"}
    codes = set()
    missing = COUPON_REQUIRED - set(filters)
    if missing or not ({"项目名称", "收银项目名称"} & set(filters)):
        codes.add("PAGE_FILTER_MISSING")
    for key, value in filters.items():
        if key == "操作类型":
            if not (_is_all(value) or _tokens(value) == {"消费", "撤销"}):
                codes.add("PAGE_FILTER_OPERATION")
        elif key in COUPON_ALL:
            if not _is_all(value):
                codes.add("PAGE_FILTER_RESTRICTED")
        else:
            codes.add("PAGE_FILTER_UNKNOWN")
    return codes


def _check_weekly_filters(base, filters):
    if not isinstance(filters, dict):
        return {"PAGE_FILTERS"}
    codes = set()
    if base == "store_dish_catalog":
        status = next((filters.get(k) for k in ("售卖状态", "销售状态", "当前售卖状态", "状态")
                       if k in filters), None)
        kind = next((filters.get(k) for k in ("类型", "菜品类型") if k in filters), None)
        if not _is_all(status) or not _is_all(kind):
            codes.add("PAGE_FILTER_RESTRICTED")
        required = {k for k in ("售卖状态", "销售状态", "当前售卖状态", "状态", "类型", "菜品类型")
                    if k in filters}
        if not required:
            codes.add("PAGE_FILTER_MISSING")
        for key, value in filters.items():
            if key not in {"售卖状态", "销售状态", "当前售卖状态", "状态", "类型", "菜品类型"} \
                    and not _is_all(value):
                codes.add("PAGE_FILTER_RESTRICTED")
    else:
        if filters.get("是否配置成本卡") not in ALL:
            codes.add("PAGE_FILTER_CONFIGURED")
        if filters.get("是否删除") != "否":
            codes.add("PAGE_FILTER_DELETED")
        if filters.get("展示临时菜") != "是":
            codes.add("PAGE_FILTER_TEMP_DISH")
        plate = filters.get("菜品类型", filters.get("菜品"))
        if plate not in {"堂食菜品", "堂食"}:
            codes.add("PAGE_FILTER_DINING")
        for key, value in filters.items():
            if key not in {"是否配置成本卡", "是否删除", "展示临时菜", "菜品类型", "菜品"} \
                    and not _is_all(value):
                codes.add("PAGE_FILTER_RESTRICTED")
    return codes


def _parse_when(text, end=False):
    if not isinstance(text, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
            text += " 23:59:59" if end else " 00:00:00"
        return datetime.fromisoformat(text.replace("T", " "))
    except ValueError:
        return None


def _check_page_window(base, expected, page, observed):
    """Date/time readback must be the same window the export evidence claims."""
    window = page.get("window")
    if not isinstance(window, dict):
        return {"PAGE_WINDOW"}
    start = _parse_when(window.get("start"))
    end = _parse_when(window.get("end"), end=True)
    if start is None or end is None or start > end:
        return {"PAGE_WINDOW"}
    day = datetime.fromisoformat(expected["date"])
    if base in {"item_sales"}:
        return set() if start.date() == end.date() == day.date() else {"PAGE_WINDOW"}
    if base == "store_dish_catalog" or base == "store_cost_cards":
        return set() if start.date() == end.date() == observed.date() else {"PAGE_WINDOW"}
    # coupon_redemptions: the page has a second-precision event time range.
    if start != day.replace(hour=0, minute=0, second=0):
        return {"PAGE_WINDOW"}
    if expected["partial"]:
        return set() if end == observed.replace(tzinfo=None, microsecond=0) - timedelta(seconds=1) \
            else {"PAGE_PARTIAL_CUTOFF"}
    return set() if end == day.replace(hour=23, minute=59, second=59) else {"PAGE_WINDOW"}


def _page_codes(base, expected, observation, observed):
    page = observation.get("page")
    if not isinstance(page, dict):
        return {"PAGE_EVIDENCE_MISSING"}
    codes = set()
    if page.get("title") not in TITLES[base]:
        codes.add("PAGE_TITLE")
    if page.get("ready") is not True or page.get("queryCompleted") is not True:
        codes.add("PAGE_NOT_READY")
    if page.get("loading") is not False:
        codes.add("PAGE_LOADING")
    if page.get("accountRef") != expected["accountRef"]:
        codes.add("PAGE_ACCOUNT")
    if page.get("group") != expected["group"]:
        codes.add("PAGE_GROUP")
    if page.get("stores") != expected["storeNames"]:
        codes.add("PAGE_STORE_SELECTION")
    codes |= _check_page_window(base, expected, page, observed)
    filters = page.get("filters")
    codes |= (_check_coupon_filters(filters) if base == "coupon_redemptions" else
              _check_item_filters(filters) if base == "item_sales" else
              _check_weekly_filters(base, filters))
    # The count must be the page's own complete-query readback, not an
    # assertion attached only to the top-level observation.  This is also
    # what separates a proven zero from an empty-looking, still-loading page.
    for key in ("rowCount", "pageSkuCount"):
        if key in observation:
            if type(observation[key]) is not int or observation[key] < 0:
                codes.add("PAGE_COUNT_INVALID")
            elif "rowCount" == key and type(page.get(key)) is not int:
                codes.add("PAGE_COUNT_INVALID")
            elif page.get(key) != observation[key]:
                codes.add("PAGE_COUNT_MISMATCH")
    return codes


def _context(frozen, item):
    """Bind the plan item back to its frozen scope and derive the real filters."""
    try:
        check_frozen(frozen)
    except (DailyError, KeyError, TypeError, ValueError):
        _reject("FROZEN_INVALID")
    if not isinstance(item, dict) or item.get("dataset") not in OWNED:
        _reject("ADAPTER_DATASET_MISMATCH")
    dataset = item["dataset"]
    scope = item.get("scope")
    if not isinstance(scope, dict) or scope.get("dataset") != dataset \
            or item.get("scopeHash") != digest(scope):
        _reject("SCOPE_HASH_MISMATCH")
    if item.get("planState") != "ready" or item.get("local") is not True:
        _reject("PLAN_ITEM_NOT_READY")
    base = BASE.get(dataset, dataset)
    _execution, menu = shared_modules()
    expected_sh = next((scope_ for key, scope_ in menu.daily_scopes(frozen["snapshot"])
                        if key.split("/")[0] == dataset and digest(scope_) == item["scopeHash"]), None)
    if expected_sh is None or expected_sh != scope:
        _reject("SCOPE_NOT_FROZEN")
    stores = scope.get("sourceStoreNames")
    account = scope.get("accountRef")
    group = scope.get("group")
    if not (isinstance(stores, list) and len(stores) == 1 and isinstance(stores[0], str)
            and stores[0] and isinstance(account, str) and account
            and isinstance(group, str) and group):
        _reject("SCOPE_SOURCE_INVALID")
    if base in {"store_dish_catalog", "store_cost_cards"}:
        update = item.get("weeklyUpdate") or {}
        if update.get("status") not in {"due", "failed"}:
            _reject("WEEKLY_NOT_DUE")
        if update.get("weekStart") != scope.get("weekStart") \
                or scope.get("weekStart") != frozen["snapshot"].get("weekStart"):
            _reject("WEEKLY_WINDOW_MISMATCH")
        # Never let a replaced plan item unlock a weekly run.  The frozen
        # weeklyUpdates is the authority, and the shared menu helper enforces
        # exact uniqueness for (dataset, account, weekStart, refresh, store).
        value = {"status": frozen["status"],
                 "run": {"workflowId": frozen["workflowId"], "snapshot": frozen["snapshot"]}}
        state, row = menu.weekly_state(value, scope, menu.weekly_index(value))
        if state not in {"due", "failed"}:
            _reject("WEEKLY_UPDATE_" + str(state).upper())
        if row is None or row.get("dataset") != dataset \
                or row.get("storeName") != scope.get("storeNames", [None])[0] \
                or row.get("accountRef") != scope.get("accountRef") \
                or row.get("weekStart") != scope.get("weekStart"):
            _reject("WEEKLY_UPDATE_MISMATCH")
        date = frozen["executionDate"]
    else:
        window = scope.get("window")
        if not isinstance(window, dict) or window.get("startDate") != window.get("endDate"):
            _reject("SCOPE_WINDOW_INVALID")
        date = window["startDate"]
    expected = {"dataset": base, "date": date, "filters": menu.FILTERS[base],
                "storeNames": list(stores), "accountRef": account, "group": group}
    if base == "coupon_redemptions":
        expected["partial"] = dataset == "coupon_redemptions_partial"
    return dataset, base, expected


def _run_verifier(base, evidence, file_path):
    """Call the unchanged skill CLI, so the real field checks stay in one place."""
    root = Path(__file__).resolve().parents[2]
    script = root / "skills" / SKILL[base] / "scripts" / "verify.py"
    if not script.is_file():
        return None, "VERIFIER_MISSING"
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", prefix="dsh-menu-", suffix=".json",
                                        delete=False)
    try:
        with handle:
            json.dump(evidence, handle, ensure_ascii=False, separators=(",", ":"))
        args = [sys.executable, str(script), "--evidence", handle.name]
        if file_path is not None:
            args.append(str(file_path))
        try:
            done = subprocess.run(args, capture_output=True, text=True, timeout=600,
                                  cwd=str(script.parent))
        except subprocess.TimeoutExpired:
            return None, "VERIFIER_TIMEOUT"
        if done.returncode == 0:
            try:
                return json.loads(done.stdout), None
            except ValueError:
                return None, "VERIFIER_OUTPUT"
        reason = ""
        text = (done.stderr or done.stdout or "").strip().splitlines()
        if text:
            reason = text[-1]
            if reason.startswith("Rejected: "):
                reason = reason[len("Rejected: "):]
        return {"rejected": reason[:240]}, "SME_VERIFY_REJECTED"
    finally:
        try:
            Path(handle.name).unlink()
        except OSError:
            pass


def _safe_sha(path):
    try:
        return file_sha256(Path(path)) if path is not None and Path(path).is_file() \
            and not Path(path).is_symlink() else None
    except (OSError, TypeError, ValueError):
        return None


def expected_scope(frozen: dict, item: dict) -> dict:
    """The page/export scope this frozen item must satisfy (never from a file)."""
    return _context(frozen, item)[2]


def verify(frozen: dict, item: dict, file_path, observation: dict) -> dict:
    """Return ``{ok, status, sha256, rowCount, codes, scopeHash, ...}``.

    A rejected observation never raises: the caller can journal the codes and
    keep the original file.  ``status`` is ``verified``, ``observed_zero`` or
    ``rejected``.  Zero is accepted only for the two event sources and only
    when the page says the completed query returned no rows.
    """
    scope_hash = item.get("scopeHash") if isinstance(item, dict) else None
    def bad(codes, **extra):
        return {"ok": False, "status": "rejected", "sha256": _safe_sha(file_path),
                "rowCount": 0, "codes": sorted(set(codes)), "scopeHash": scope_hash, **extra}
    try:
        dataset, base, expected = _context(frozen, item)
    except _Reject as error:
        return bad([error.code])
    except (KeyError, TypeError, ValueError):
        return bad(["MENU_SCOPE_INVALID"])
    if not isinstance(observation, dict):
        return bad(["OBSERVATION_INVALID"])
    version = observation.get("menuSourceVersion", 1)
    if type(version) is not int or version != 1:
        return bad(["MENU_SOURCE_VERSION_UNSUPPORTED"])
    if "workflowAction" in observation:
        return bad(["WORKFLOW_ACTION_NOT_LOCAL"])
    observed_at = observation.get("observedAt")
    if not isinstance(observed_at, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+08:00", observed_at):
        return bad(["OBSERVED_AT_INVALID"])
    try:
        observed = datetime.fromisoformat(observed_at)
    except ValueError:
        return bad(["OBSERVED_AT_INVALID"])
    if observed.date().isoformat() != frozen["executionDate"]:
        return bad(["OBSERVATION_STALE"])
    if observation.get("before") != expected or observation.get("after") != expected:
        return bad(["STALE_REPORT_FILTERS"])
    page_codes = _page_codes(base, expected, observation, observed)
    if page_codes:
        return bad(page_codes)
    evidence = {"observedAt": observed_at, "expected": expected,
                "before": observation["before"], "after": observation["after"]}
    for key in ("rowCount", "export", "emptyResult", "pageSkuCount"):
        if key in observation:
            evidence[key] = observation[key]
    evidence["page"] = observation["page"]
    if observation.get("emptyResult") is True and file_path is not None:
        return bad(["ZERO_WITH_FILE"])
    result, failure = _run_verifier(base, evidence, file_path)
    if failure:
        reason = result.get("rejected", "") if isinstance(result, dict) else ""
        extra = {"reason": reason} if reason else {}
        return bad([failure], **extra)
    out = {**result, "ok": True, "scopeHash": scope_hash, "dataset": dataset,
           "mode": "local_readonly_drill", "uploaded": False}
    out.setdefault("rowCount", 0)
    out.setdefault("sha256", None)
    out["codes"] = sorted(result.get("codes", []))
    if out.get("status") == "observed_zero":
        out["zero"] = True
        out.setdefault("bytes", 0)
    elif isinstance(result.get("byteSize"), int):
        out["bytes"] = result["byteSize"]
    return out


def verification_evidence(result: dict) -> dict:
    """Narrow to journal-safe fields (never the source path or vendor rows)."""
    allowed = ("ok", "status", "sha256", "rowCount", "codes", "scopeHash", "dataset",
               "bytes", "zero", "evidenceHash", "columnCount", "storeCount", "storeCounts",
               "sheetRows", "storeRows", "configuredRows", "unconfiguredRows", "skuCount",
               "spuCount", "pageSkuCount", "rowCountSource", "observedAt")
    out = {key: result[key] for key in allowed if key in result}
    if result.get("status") == "verified" and not out.get("bytes"):
        # journal.record_verification needs a positive size and hash.
        out["bytes"] = result.get("byteSize", 0)
    return out
