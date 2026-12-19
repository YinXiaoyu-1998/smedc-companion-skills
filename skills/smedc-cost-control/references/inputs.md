# 计算前的对账

1. 用门店身份、库存业务日期和营业日截止时间限定范围。日结用相邻、可比并且与当期流转相接的库存边界。月度同样用确认的开、闭盘点。在同一物料有多个仓或多个盘点时，先确认覆盖仓库与同一截止点；排除重复盘点和被后续复盘替代的部分，再汇总为门店物料期初和期末。缺任一应盘仓或口径不符则省略相应边界，保留缺口证据。只有明示实盘为零才提交零。
2. 进货、调拨与报损归一到门店和物品编码。按原件方向和实际入库／出库日期入账，核对业务发生过账状态。三类进货只有单据关系能证明同一次入库时才去重，疑似重叠保留证据并暂缓将受影响来源标为齐备。把每个物品的计量统一为经证实的基准单位和一致的显示名，保留原单位及换算依据。例如克可按同量纲转公斤，箱数须用当前物品包装换算依据。同编码出现多个未换算单位时，该物料结果暂缺，其他物料可继续。同编码显示名差异保留提示；首个已核对的显示名用于结果。
3. 单品报表的「单品」销量与「套餐子菜」分别进入计算。此口径适用于已确认单点销量与套餐子菜互不重叠的报表。单品报表的套餐主商品行不参加原料计算。同名菜品两边各取自己的销量，再按匹配后的成本卡合计。使用明确 SKU 或精确规格匹配；只有名称时，先用「关联菜品名称」，名称无候选再用「菜品名称」。先按已知 SKU 和规格精确筛选，排除未配置及已删除的候选。同店同名只有一张可用候选时可匹配；缺 SKU／规格且有多候选、给定规格未匹配或没有适用卡时跳过该销量，保留原因、销量和候选。套餐子菜原件的「菜品编码」未经验证时不当作成本卡 SKU。
4. 固化每个售出身份已核实的配方，核对门店适用和历史版本，保留 SMEDC 卡 ID、revision 和原行号。卡上用量属于整组「加工份数」时，先按可验证的销售份量折为单份原料毛料量，再统一单位。理论基线取成本卡的「物品编码」和其毛料量，替代料字段单独留作核对证据，不叠加到该用量。赠送和退菜沿用已核实的报表销量口径。未决标准／例外配方或无法换算时，保留对应销量并省略未决配方。期间内配方变化分别绑定实际版本。
5. CSV 的库存来源缺口按门店声明，会影响关联的实际用量和加权单价。若两份销量范围均已验证但有菜品被排除，显示其余已匹配菜品贡献的理论用量，差额标为试算。原料没有已知理论贡献时留空。保留排除表和范围证据，方便后续复核。

## 输入契约

UTF-8 JSON，都是本期、已归一化的局部材料。日期为 ISO 日期，数量和金额为十进制字符串。由取数和核对步骤组装；`verify_inventory.py` 的流转行可直接作为 `movements` 行，盘点须先验证与汇总。

| 顶层字段 | 内容 |
| --- | --- |
| `start_date`、`end_date` | 统计窗口，包括起止日。 |
| `stores` | `{store, complete: [...]}`。`complete` 只列全量下载并核对的来源，或有查询零结果证据的来源。可用值 `other_receipt`、`purchase_receipt`、`delivery_receipt`、`transfer_in`、`transfer_out`、`damage`、`sales`。 |
| `snapshots` | 已验证覆盖并按仓合计的 `{store, kind, item_code, item_name, unit, quantity, source}`，`kind` 为 `opening` 或 `closing`。每店每物每边界最多一条；`source` 指向本地汇总所使用的单据和行证据。 |
| `movements` | `{store, kind, date, item_code, item_name, unit, quantity, source}`；三类进货及调入另需 `amount`。`source` 应是单号与行号。数量按原方向填录；调出和报损在公式中减去。 |
| `sales` | `{store, date, dish, quantity, source}`。按已核实的营业日和配方版本身份提供，`source` 在门店内唯一。可附 `dish_name`、`channel`、`sku`、`specification`、`excluded_reason`、`candidate_specifications` 供排除表追溯。已有明确排除原因的销量保留在输入中。逐行排除后汇总，同一身份的已匹配行继续计入。排除行正负相抵仍保留明细行数和排除标记。 |
| `recipes` | `{store, dish, item_code, item_name, unit, quantity, source}`。仅提交已确认可应用的一套完整配方；每行是单份用量。`source` 使用卡 ID、revision 和明细行，配方允许同物品多行。 |

## 按单营业日匹配销量原件

核对两份原件的门店、营业日和导出筛选。从官方成本卡目录按企业及销售名称查全候选，并固定同一来源体系。将该门店的目录行存为 JSON 数组，保留 `enterprise_name`、`store_name`、`source_namespace`、`dish_name`、`sku_id`、`specification_name`、`cost_card_id`、`revision`、`has_cost_card` 和 `source_dish_deleted`。空门店卡须先核实适用依据，当前原件匹配脚本只接已明确适用该门店的目录行。

需要 Python 3.11+ 和 `openpyxl`。以下命令生成包含 `sales` 和待下载 `cost_card_ids` 的本地 JSON。用官方成本卡工具按 ID 下载，核对目录与实际下载版本，并将明确可用的配方填入计算输入。若某个报表范围查询确认为零，记录零结果后直接组装规范化输入。

```bash
python3 scripts/prepare_sales.py --store '门店原名' --date 2026-01-03 \
  --dishes /path/dishes.xlsx --combo /path/combo.xlsx \
  --catalog /path/store-cost-card-catalog.json --output /path/sales.json
python3 scripts/calculate.py /path/validated-input.json /path/cost-control.csv
```

配方行的 `dish` 须原样复制对应销量的 `dish`。有版本时用 `成本卡 ID@revision` 区分同一卡的不同版本，下载仍用 `cost_card_ids` 里的原始 ID。目录缺版本时只能按卡 ID 初配，核实版本后再绑定配方。跨日试算应逐日使用第一条命令，保证文件名和来源行可区分，按版本各提供一套配方。不能把多日汇总表交给单日匹配脚本。

第二步同时写出 `cost-control-excluded-sales.csv`，按营业日、门店、销量来源和菜品规格列出销量、候选规格和排除原因。

用量差额、金额差额为实际减理论。单价保留 8 位、金额保留 2 位，统一在输出时四舍五入。金额差额用未舍入的单价和用量差额计算。分母为零或负数时不显示单价和金额。区分空白与实为零；同编码的显示名差异只标记该行，无法转换的单位冲突会暂缺该原料的结果。重复来源和越界日期需要先去重或排除，再重跑对应范围。
