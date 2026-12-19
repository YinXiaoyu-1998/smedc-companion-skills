# 菜品销售、档口与成本卡

档口归类直接读取报表生成的 `dish_catalog_matches.csv`。其中 `match_field` 标明采用的销售字段，`match_status` 区分已匹配、歧义、未分类和未匹配。已归类的销售行只计一次。

成本卡仍需在同企业、来源和授权范围内选取。用销售 `matched_product_name` 匹配卡的 `dish_name`，无匹配时才试 `product_name`。同名多张卡保留候选，按门店、SPU、SKU、规格与配方核实，缺少依据就保留歧义。空门店的通用或历史卡是否适用、例外用料是替换还是追加，均需业务证据。[读取已授权的成本卡 CSV](cost_cards.zh.md)。
