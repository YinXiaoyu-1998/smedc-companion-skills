"""Generate one synthetic workbook and local recipe in a new private directory."""

import argparse
import json
from pathlib import Path

from openpyxl import Workbook


def example(root: Path):
    root.mkdir(mode=0o700)
    book = Workbook()
    page = book.active
    page.title = "1月"
    page.append(["示例店 2026年1月", None])
    page.merge_cells("A1:B1")
    page.append(["科目", "本月"])
    page.append(["一、收入", 60000])
    page.append(["二、净利润", -550])
    page.append(["净利率", -550 / 60000])
    path = root / "sample.xlsx"
    book.save(path)
    store = "7aa90abb-fbac-4b06-b018-b8ea086c75fe"
    config = {
        "enterpriseKey": "demo-catering",
        "directory": {
            "enterpriseKey": "demo-catering",
            "stores": [
                {
                    "storeId": store,
                    "status": "confirmed",
                    "version": "4",
                    "name": "示例店",
                }
            ],
        },
        "dictionaryVersion": "1.0",
        "policyIds": ["standard-v1"],
        "metricCodes": ["total_revenue", "net_profit"],
        "map": {"收入": "total_revenue", "净利润": "net_profit", "净利率": "@rate"},
        "files": [
            {
                "path": str(path.resolve()),
                "storeId": store,
                "unit": "元",
                "accountingBasis": "accrual",
                "policyId": "standard-v1",
                "blocks": [
                    {
                        "sheet": "1月",
                        "period": "2026-01",
                        "label": "A",
                        "value": "B",
                        "first": 3,
                    }
                ],
            }
        ],
    }
    (root / "recipe.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return config


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    example(cli.parse_args().directory)
