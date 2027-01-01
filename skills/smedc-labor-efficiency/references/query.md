# 只读查询与本地计算

## 从整店到档口

调用 `query_workforce`。以下是新版合成输入。仅当官方 launcher 0.41.0 及以上兼容版本、服务与工具发现均支持时使用。仅支持旧汇总的环境省略 version，标明兼容版，不混合两种版本。正式查询替换为当前企业、授权店和选定的包含首尾两天的营业日区间。

```json
{"request":{"action":"labor_efficiency","version":2,"enterpriseKey":"demo","storeIds":["00000000-0000-4000-8000-000000000011"],"startDate":"2026-12-14","endDate":"2026-12-20","grain":"day","byDepartment":false}}
```

| 问题 | 参数与实际范围 |
| --- | --- |
| 整店日、周、月 | 用上述形状。需要门店人事与经营数据 `business` 读取权。营业额和有效订单来自营业分组表。 |
| 热菜、凉菜、面档、前厅 | `byDepartment:true`，可传 `departmentIds` 筛选最多 100 个已核实的标准部门 UUID。可先从未筛选的部门日行精确匹配。脚本不接收筛选后的混合小计。 |
| 午晚市、夜宵 | `grain:"meal"`，沿用返回的餐段和实际营业窗口，不自定午晚市边界。 |
| 峰谷和错峰支援 | `grain:"hour"` 或 `"half_hour"`，需要时同时开部门分组。按服务返回顺序和营业日解读凌晨，起止桶可能不足整段。无活动时段可能被省略，不自行补零。 |

部门或分时还需 `item_sales`。店内订单和平台外卖订单用于核实单头、渠道与下单时间。无权或缺失时沿用实际警告。品项按销售金额、下单时刻归集，退菜已处理，套餐不得再加子菜表。新版按已确认的独立商品和出品部门归属读取，旧服务可能沿用菜品库部门，员工按实际工作店和当时的档案部门归属。不要改用 POS 出品部门、乐才路径、员工所属店或用工类型。乐才和原生每店日只认返回的一个来源。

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

- `serviceDayTotals` 沿用该查询的服务日合计，按营业日和人员去重。未筛选时含待归属，筛选后为选定范围。每页重复，仅取一次。即使查询餐段，合计仍覆盖整日。新版有 `rateBases` 时，销售和单量分读 sales、orders 下的 numerator、seconds、people、units 与 excludedUnits，对应纳入量、秒数、人日、已纳入和排除的店日或部门店日数。原始合计供对账，不能代替实际纳入量。多天的 people 是人日，同一人同日跨店去重，不能称为在册人数。露出部分覆盖的服务原值时写“已核实小计”，标明 `unknownPeople` 和 `availableStoreDays / storeDays`，可用店日也可能仅部分覆盖。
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

### 先取同批证据

官方 launcher 达到 0.41.0 且服务和工具发现支持时，汇总 request 加 `"version":2`。归属调查用 `byDepartment:true`，要看完整门店请勿限定部门。按返回的每个 `metricRef` 分别取贡献，包含待归属、零销售和零工时行。原 request 去掉 version、cursor，改 `action:"labor_contributions"`，加本批 `resultRef` 和目标 `metricRef`。在 0.42.0 或更新兼容 launcher 且工具与服务均已支持时，只在部门贡献请求中加 `"includeAttributionEvidence":true`，所有页一致。每组首请求不带游标，随后用该组自己的新游标。各页的 request 与 response 按原顺序放在与 pages 同级的 contributions 数组。

销售贡献上的 `attributionEvidence` 分开给出关系、核单、身份、原商品、版本和同店菜单等依据。不要自行生成引用或填充缺字段。单次菜单关联或正式维护按 31 店日拆分。无成本权限可以单独查部门。没有个人明细权限时工时停在可读汇总，禁止从名单或历史文件补人。身份、权限或版本变化后丢弃整批重查。仅有旧版汇总或缺少可核查的证据时，保留实际可验证的结果和版本说明，不制造试算。

### 主动调查和记录

在仓外私有目录保存各文件，以下命令从本技能根目录执行。先将 `input.json` 的 current.pages 和 current.contributions 填成真实授权回包，附上 current.storeNames。运行调查，结果供 Agent 本地阅读。

```sh
python3 -B scripts/attribution.py "$PRIVATE/input.json" > "$PRIVATE/investigation.json"
```

检查 `complete`，缺页或金额未知不能报全店覆盖。逐项核对 `groups`，按金额、频次和决策影响调查 [反例](methods.md#调查顺序与反例)。`options` 的 method 是搜索方式，direct 为本品菜单、目录或关系，exact 为同名，similar 为相近商品，kitchen 为同日单向档口。它们均需独立判断。查 `blockers`、`relationState`、`orderState` 与原行，不按第一个选项或最高覆盖机械选择。一个组若存在不同情况，回到逐行证据，不能整组照搬。

逐组复核 `feeReview:true`，包括已正式归属但作为普通菜销售的包装耗材。核实原品项是独立包装、餐具或费用后，用 `exclude` 仅在试算中单列，保留正式归属。含盒装说明的菜品不可仅凭包装字样剔除。档口为空或显示未设置时，继续查授权菜单和同名商品，不能把缺省值当作同一个出品档口。

在输入的 current 内增加 decisions 数组，以下仅示范结构。复制本批 resultRef、选定组的 groupId、选项的 departmentId 和成对的 kind、ref。引用同组每条可验证的支撑，不填金额、等级或资格。脚本会按各营业日还原引用，独立核查每行。同一部门的重复判断不重计，异向冲突留待核。

```json
[
  {
    "resultRef": "<本批引用>",
    "groupId": "<调查组引用>",
    "departmentId": "<该选项所指部门>",
    "match": "department",
    "reason": "同店菜单和目录规格一致，销售名增加了做法描述",
    "counterexample": "核对了并售品项和计量单位，没有发现同码换品",
    "evidence": [{"kind":"store_menu","ref":"<选项引用>"}]
  },
  {
    "resultRef": "<本批引用>",
    "groupId": "<费用组引用>",
    "match": "exclude",
    "reason": "该组仅含一次性用品",
    "counterexample": "已检查同编码餐品与套餐子项"
  }
]
```

仅做单行判断时，用来源 metricRef 和销售 reference 替代 groupId，以同批原始 evidence 引用核对。旧版 unresolved 的兼容输入可沿用同日同店同段目标 targetRef 及已归属销售引用 basis。新调查优先采用上述有类型的证据。只判部门，未决无需占位。禁止将本期推断作为另一项的正式依据。

### 复算与复核

```sh
python3 -B scripts/analyze.py "$PRIVATE/input.json" > "$PRIVATE/analysis.json"
```

检查 `current.local`。用 `lines` 核对原行及未采纳原因，按 `balances` 复核原待归属和转移后余额。以 `trialGroups` 的 before、after、deltaSales 及逐指标 reasons、comparable 为准，保留正式原值。不把试算叠加到正式值，不混合试算和正式值做两期增幅。

- `coverage.total` 是全部品项有符号净销售，不能换成营业额。零金额计行数，退菜仅冲销一次。正向和负向分别核。分母非正不报金额比例。
- `formal` 是正式归属原值，含后来在分析中另列的费用。`candidate` 是含本期判断的部门候选，扣 `pending` 得核单后的 `verified`，再扣 `unpaired` 得同店日部门时段配正工时的 `paired`。候选加未解 unresolved 和单列 excluded 等于全部品项。待核单金额是受影响品项销售，不是退款金额。无部门线索的待核行保留在未解，不重复扣。
- 正工时配对只表示有工时。销售与单量仍分别看资格。只因待归属停算且证据完整解决的指标才可能在试算恢复，不能手填比率。单量按店日、渠道和单头去重。没有目标行仍可有候选，不建工时、不借别日补齐。缺失或不可比的指标不排名。

## 可独立阅读的本地报告

由 Agent 准备同一份输入。使用 `python3 scripts/report.py INPUT.json OUTPUT.html`，输出是单个离线 HTML，正文、图表和明细复用同一计算项。先核验当前身份和权限、取完整分页，再按交付对象裁剪。每个期间与 pages 同级可加 storeNames（仅实际可见的正式 UUID 对应店名）和 offline。默认只显示汇总，确认允许离线交付的类别才显式增加 `{"sales":true,"hours":true,"costs":true}` 的相应键。即使开启 hours，服务未返回明细仍只能看到汇总。需要在线鉴权的明细每次重新调用官方工具，不落地缓存。请勿在文案中包含个人信息、路径、凭据或未经批准的资料。

顶层 brief 由 Agent 按经营证据撰写。下例是合成结构，各引用须实际存在。需要人时指标别名时，多店或多部门请在 focus 指定店和部门，整店 departmentId 为 null。若确需同一查询同部门跨店合计，可用 storeId 为 combined 的 focus。各批不拼接。指定餐段或小时用 `focus.bucket` 精确匹配服务的时段标签，省略表示本次查询全部时段。未返回目标时段时查餐段配置和定位工时，保留能核实的事实，不能用全天替代。

```json
{"title":"午市先保留高峰支援","action":"值班经理下次开餐前检查备料交接","check":"高峰按 {{sales_per_hour}} 对照，同时记录出餐时间和积单情况","facts":["sales_per_hour"],"focus":{"storeId":"00000000-0000-4000-8000-000000000011","departmentId":"00000000-0000-4000-8000-000000000021","bucket":"午市"},"parameters":[{"label":"试调时长","value":"30","unit":"分钟","author":"值班经理","reason":"按现有交接窗口试排","basis":["sales_per_hour"]}],"gaps":["高峰等餐时间待核"]}
```

完整部门归属报告无需指定 focus。仅在允许离线销售明细时设置 `current.offline={"sales":true}`，不含人员、成本。将以下合成示例按证据改写，放入输入顶层的 brief。标题、行动和复核句的业务数字均用计算项。可用 coverage 下上述字段，附加 .rows 引用行数，对非 total 项附加 .percent 引用金额占比（仅正分母）。另可用 `coverage.balance` 引用本期待归属余额，`coverage.hours` 引用已核工时，`scenario.effect` 和 `scenario.without` 引用最大判断撤回金额和撤回后的部门销售。先核实实际存在相应节点。门店、部门、日期与时段筛选、归属复核明细和最大判断撤回情景由报告生成。

```json
{
  "title": "先核对有出品却没有工时的岗位",
  "action": "值班经理下次排班前，逐单核对 {{coverage.unpaired}} 对应的档口和支援日结。",
  "check": "核实后按相同营业日重查，确认每笔销售与当班岗位相符，再决定是否调班。",
  "facts": ["coverage.total", "coverage.candidate.percent", "coverage.unpaired"],
  "gaps": ["堂食服务岗缺少同班桌次记录"]
}
```

```sh
python3 -B scripts/report.py "$PRIVATE/input.json" "$PRIVATE/部门人效分析.html"
```

打开原始 HTML，核对每店的投入产出、未解项和行动。检查正文、图表及点击后的原始组成，按平台或品项查证据和反例。抽查去掉高影响判断后的建议，区分未获授权、资料不全和可复现的技术问题。发现错误回到输入或程序修正后重新生成，勿直接编辑 HTML。

各项增幅分开匹配两期同店、同部门、同星期在期内的出现次序、同一时段和考勤来源，只合并双方都有有效分子与工时的记录。分母为零或没有共同样本时不报增幅。分时单量按店日、渠道和单头去重，已核零单的工时仍计入。人时出品按单位计，只有明细齐全且单位、数量可核实时才将无该单位出品的已核工时计入，缺明细不补零。

facts 指定首页关键数字。正文中的数字用双大括号引用。可用名称包括 sales_per_hour、orders_per_hour、sales_per_hour.growth（共同样本的人时销售额增幅）、adjusted_per_hour（采用本期判断）、output.份_per_hour（单位跟随来源）、profit_per_hour 和 plan.0（首个建议参数）。建议参数标明作者、理由和对应依据。资料不足则只列可核实的部分，具体事实缺口可放在唯一的 gaps 数组中，文末默认收起。

人时配方毛利只用同时有品项收入 income 和成本的销售行，按有符号的品项收入减对应行成本，分母取这些行所在组的实际工时。缺品项收入仍保留已核销售金额 amount 及相应销售人效。需要配方毛利时，在支持该参数的部门查询中给新版汇总和全部贡献请求同时加 `includeRecipeRefs:true`。用 `menuEvidence` 核对同一单头、归属依据及版本、SPU、SKU、菜单来源、销售换算和配方引用。资料不一致先查本期更正并重取，不能通过修改 resultRef 拼接。仍无法核实时仅略去相关毛利，继续解释销售和工时。邻近日期卡推算的是配方理论成本，保留观测日期、方向与天数，可能改变行动时由 Agent 对照前后同规格配方复算，不把退款直接解释为退料。另行核实成本读取权限，按同一批正式门店和销售来源使用门店菜品准备程序生成的 v3 交接目录。每个期间可在 pages 同级加 menus 数组，每项写本批 resultRef、本次授权核验所得的 storeScope、正式 storeId、刚核对的 authorizationScope、fingerprint、asOf 和本地 directory。脚本校验授权范围、门店绑定、版本、文件摘要、原行引用和份量，不接受跨期模拟。缺相应授权时省略 menus 和 costs。不可将不完整的可计毛利视为全部经营利润。


### 退菜与证据完整性

仅使用本轮 `menu-facts.v3` 的观察清单关联配方。旧清单重新清洗前继续看销售与工时。完整退菜可分别展示 `profit_per_hour`（按退菜冲减成本）与 `retained_per_hour`（原料已耗用），两者均为情景值。单位不明、归属冲突或配方无法核实的负向行保留冲销金额，禁止用正向子集代表整档利润或排名。分时人效按 `metricCoverage` 逐项判断，只用分析器产生的共同样本比较结果。没有方向依据时保留已核小计，按重写提示改写相应句子。
