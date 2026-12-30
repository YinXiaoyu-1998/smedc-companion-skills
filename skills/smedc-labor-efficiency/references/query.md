# 只读查询与本地计算

## 从整店到档口

调用 `query_workforce`。以下是合成输入。正式查询替换为当前企业、授权店和选定的包含首尾两天的营业日区间。

```json
{"request":{"action":"labor_efficiency","enterpriseKey":"demo","storeIds":["00000000-0000-4000-8000-000000000011"],"startDate":"2026-12-14","endDate":"2026-12-20","grain":"day","byDepartment":false}}
```

| 问题 | 参数与实际范围 |
| --- | --- |
| 整店日、周、月 | 用上述形状。需要门店人事与经营数据 `business` 读取权。营业额和有效订单来自营业分组表。 |
| 热菜、凉菜、面档、前厅 | `byDepartment:true`，可传 `departmentIds` 筛选最多 100 个已核实的标准部门 UUID。可先从未筛选的部门日行精确匹配。脚本不接收筛选后的混合小计。 |
| 午晚市、夜宵 | `grain:"meal"`，沿用返回的餐段和实际营业窗口，不自定午晚市边界。 |
| 峰谷和错峰支援 | `grain:"hour"` 或 `"half_hour"`，需要时同时开部门分组。按服务返回顺序和营业日解读凌晨，起止桶可能不足整段。无活动时段可能被省略，不自行补零。 |

部门或分时还需 `item_sales`。店内订单和平台外卖订单用于核实单头、渠道与下单时间。无权或缺失时沿用实际警告。品项按销售金额、下单时刻归集，退菜已处理，套餐不得再加子菜表。新版按已确认的独立商品和出品部门归属读取，旧版沿用菜品库部门，员工按实际工作店和当时的档案部门归属。不要改用 POS 出品部门、乐才路径、员工所属店或用工类型。乐才和原生每店日只认返回的一个来源。

一次最多 31 天、93 店日。优先同查可能互相支援的店以保留跨店冲突检查，超限先拆连续日期，再拆门店。每页最多 500 行，按原条件附加服务给的 `cursor` 直到 `nextCursor:null`。超出明细容量时缩小日期。冲突、拒绝、换号或撤权后丢弃旧页，重新核对权限。拆批只分别列出结果，跨批无法去重人日和复核跨店冲突，不合成全域排名。

## 给计算器的文件

在技能目录运行 `python3 scripts/analyze.py /绝对私有路径/input.json`。每个批次、粒度和部门筛选单独运行。由 Agent 保存实际请求和返回，结构如下，尖括号内容替换成对象。

```text
{
  "current": {"pages": [
    {"request": <首个输入中的 request>, "response": <完整返回>},
    {"request": <原 request 加 cursor>, "response": <下一页返回>}
  ]},
  "baseline": {"pages": [<同结构的较早期间各页>]}
}
```

只有一页就只有一项。可省略 baseline。response 支持直接结果、官方单 text MCP 回包或其 JSON-RPC result 包装。两期实际可见店、企业、粒度和部门筛选须一致。范围不一致就按当前共同授权重查。服务可能缩小可见范围，结果只按实际可见店生成。若仅部分批次成功，明示分析范围，失败批次不补零。

- `serviceDayTotals` 沿用该查询的服务日合计，按营业日和人员去重。未筛选时含待归属，筛选后为选定范围。每页重复，仅取一次。即使查询餐段，合计仍覆盖整日。多天的 people 是人日，同一人同日跨店去重，不能称为在册人数。露出部分覆盖的服务原值时写“已核实小计”，标明 `unknownPeople` 和 `availableStoreDays / storeDays`，可用店日也可能仅部分覆盖。
- `groups` 按店、部门 UUID、时段和待归属标识分开。日行取核定工时，分时取卡对交集。按指标检查 metrics 中纳入的 days、原始分子 numerator、分母 denominator 和省略的 omitted。单日沿用服务率，多日合计相同有效店日的分子和秒数或人日再求比率。时间段分组不合计人数。金额为元，`seconds` 为秒，展示值四舍五入。原始金额可能以十进制字符串输出。核对 `versions` 时按同查询的店日逐一比，整店与部门的证据版本可以不同。
- `excluded` 非空看 `exceptions` 的原值和警告。不得重新计算被服务置空的比率，不进入完整排名。对照 `change` 为空代表缺可比分组、工时来源变化、零单或异常，不代为填值。返回了变化量仍要核对节假日和业务条件。
- `unassigned:true` 单列，不分摊。区分 `unassignedSales`、`unassignedSeconds`、`unlocatedSeconds` 和未知工时。`salesDifference`、`orderDifference`、`missingTimeOrders` 是店日对账事实，多个桶可能重复，按店日只读一次。

| 警告或现象 | 先查什么 |
| --- | --- |
| missing_attendance、unknown_hours、allocation_conflict、identity_pending | 查工作店日结、跨店重叠及身份匹配。工时人数全未知显示“—”，真零工时保留 0，零分母不出人效。unknownPeople 是人数或人日，绝不据此推缺失小时数。计划减可定位时长也不能当作缺卡时长。 |
| duration_difference、incomplete_punches、outside_business_window、overlapping_window | 分清核定时长和卡对经过时长，保留服务允许的全天结果。不可定位时间不均摊。 |
| unassigned_sales、unassigned_hours、department_conflict | 查菜品库授权、编码规格、费用项和当时员工部门，单列待归属。 |
| missing_business、missing_items、sales_mismatch、missing_amount | 查营业分组表与销售品项、套餐和退菜对账。 |
| order_heads_unavailable、unknown_channel、unknown_order、unverified_order、unmatched_delivery | 核对店内或平台订单头和状态。暂计与已核实区分。 |
| missing_order_time、unknown_meal_period、overlapping_meals、no_located_activity | 回到较粗粒度重查，不拿结账时间或固定饭点替代。 |

## 可选补充

**前厅取数**优先复用经营驾驶舱在同一授权和版本下的逐日堂食结果（weekly_dine_in_by_day.csv 或 monthly_dine_in_by_day.csv），只取目标店日。没有成品时沿用核心技能的分区流程。先查 `describe_structured_dataset_coverage`，再按需取 `download_structured_partitions`，核对当前有效授权、店日覆盖、清单版本、行数和校验和。下载参数里的旧 `storeIds` 可能是平台商户号，不能拿人事 UUID 代填。以正式门店映射核实同店，不按简称关联。

- 桌次取 `business` 的堂食「桌台使用次数」合计（dining_method、table_use_count），含第一轮。桌台数量是配置，不能重复累加。
- 人次取 `in_store_orders` 中已结账堂食的「用餐人数」（order_status、dining_mode、diner_count），同店日按订单号去重。缺单号、非正整数、同单冲突、单笔达到 1,000 人等沿用驾驶舱排除规则并复核异常。存在遗漏时只报已核实小计，不作为完整负荷。缺权限不改用全渠道单数。
- 确认堂食服务全部由该部门覆盖，多个前厅组不得重复领取全店桌次。分工不清时仅列整店背景。原始订单、工号和个人字段不进入计算器。

**作业量**只在部门日查询时，在对应期间的 pages 同级放 `workload`。使用用户明确提供或受权查得、与企业及工作部门逐日一一对应的汇总。核对统计单位和覆盖，禁止把订单号当桌次或客数。例中所有值为合成值。

```json
[{"storeId":"00000000-0000-4000-8000-000000000011","day":"2026-12-14","departmentId":"00000000-0000-4000-8000-000000000021","unit":"桌次","quantity":42}]
```

同一部门同店一天只用一种工作量，允许桌次、人次、份、杯、打包单、标准人分钟。缺日不算，多个指标分别运行。若仅菜品销售待归属，独立核实的完整作业量和工时仍能算服务负荷，销售人效继续留空。

**人工成本**只在明确需要时核对 `profitStatementEnterprises.read` 和财务授权。先用 `describe_structured_dataset_coverage` 查 `profit_statements` 的覆盖，再用 `query_structured_dataset` 查同企业、同正式门店 UUID、同完整自然月。覆盖参数去掉 view，查询形状如下。

```json
{"dataset":"profit_statements","financial":{"enterpriseKey":"demo","storeIds":["00000000-0000-4000-8000-000000000011"],"fromPeriod":"2026-12","toPeriod":"2026-12","view":"store_month","metricCodes":["labor_cost","operating_revenue"]}}
```

仅在财务与实际考勤对应人员范围已确认时，在整店 day 期间的 pages 同级加 `finance`，传本次完整单页财务结果。若有下一页按更小店组分别重查，禁止只截最后一页。交付前核对财务版本、记账基础及政策。缺科目、口径未知或收入非正时不算成本率。财务权限或范围不足，仍交付可用的经营人效。不要传递原始工资或个人信息。

## 本期业务判断

官方 launcher 达到 0.41.0 且服务和工具发现均支持时，汇总 request 加 `"version":2`。旧版只取汇总。按需要选择 `rows[].metricRef`，原 request 去掉 version、cursor，改 `action:"labor_contributions"`，加当前 `resultRef` 和所选 `metricRef`，逐页追加新游标。将各页的 request 和 response 依次写入与 pages 同级的 contributions 数组。每项取全，验合计和去重。员工明细只在授权成立时可用。无权限时停在可读汇总，禁止从名单或历史文件补人。身份、权限或资料变化后丢弃整批重查。

只在部门查询按需追加同级 decisions 数组。每个对象写本批 resultRef、待归属行的 metricRef 和 reference、同店同日同段目标的 targetRef、目标中已归属销售行引用数组 basis、判断理由 reason、反向核查 counterexample 和 match。只有 unresolved 可用。match 取 department，只有同规格、同单位并经业务核实的唯一对应才用 sku。规格不明时不做成本换算。每条销售只选一次，正式例外、冲突、排除和待核单据不得覆盖。

结果 local.groups 给出各目标 before、after、deltaSales 和判断，pending 为未采用的待归属销售引用。核实销售行引用、渠道、数量与外卖单头。部门单量按店、日、渠道、单头去重，无可用单头不补订单比率。原汇总和本期结果分别保留，不叠加。只在本地保存必要的脱敏证据。
