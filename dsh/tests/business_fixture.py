"""Generate isolated synthetic business exports; no customer files are needed."""

import argparse
import json
from pathlib import Path

from openpyxl import Workbook


REGISTRY = (Path(__file__).resolve().parents[2] /
            "skills/smedc-business-analysis/tests/fixtures/registry_response.json")


def scope(day, store_count, headers):
    day = day.replace("-", "/")
    return (f"营业日期【{day}-{day}】；门店【已选{store_count}个】；退单状态【全部】；"
            "订单分类【全部】；订单来源【全部】；统计维度【" + "、".join(headers[:17]) +
            "】；营业指标【" + "、".join(headers[17:]) + "】")


def baseline():
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    dataset = next(d for d in registry["datasets"] if d["dataset"] == "business")
    headers = [field["sourceColumn"] for field in dataset["fields"]]
    stores = [f"合成餐厅（演示{i + 1:02}店）" for i in range(12)]
    counts = dict(zip(stores, [67] * 6 + [66] * 4 + [56] * 2))
    day = "2025-01-17"
    return {"date": day, "stores": stores, "headers": headers,
            "rows": sum(counts.values()), "storeCounts": counts,
            "scope": scope(day, len(stores), headers)}


def write_book(path, expected, variant):
    book = Workbook(write_only=True)
    sheet = book.create_sheet("营业分组表")
    headers = list(expected["headers"])
    stores = expected["stores"]
    if variant == "missing-column":
        headers.remove("扫码支付微信营业收入")
    if variant == "missing-stores":
        stores = stores[:-2]
    sheet.append([sheet.title])
    sheet.append([scope(expected["date"], len(stores), headers)])
    sheet.append(headers)
    values = [1] * len(headers)
    values[0] = expected["date"].replace("-", "/")
    values[headers.index("四级组织机构名称")] = ""
    if variant != "empty":
        for n, store in enumerate(stores):
            values[3] = store
            values[5] = f"SYNTH-{n}"
            for i in range(expected["storeCounts"][store]):
                values[headers.index("时段")] = f"样本时段{0 if variant == 'duplicate' and i == 1 else i}"
                sheet.append(values)
    sheet.append(["合计"] + ["--"] * (len(headers) - 1))
    with path.open("xb") as out:
        book.save(out)


def generate(destination):
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.is_symlink() or any(destination.iterdir()):
        raise ValueError("Use a new or empty fixture directory")
    expected = baseline()
    with (destination / "expect.json").open("x", encoding="utf-8") as out:
        json.dump(expected, out, ensure_ascii=False, indent=2)
    for variant in ("complete", "missing-stores", "missing-column", "empty", "duplicate"):
        write_book(destination / (variant + ".xlsx"), expected, variant)
    return expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    generate(parser.parse_args().out)
