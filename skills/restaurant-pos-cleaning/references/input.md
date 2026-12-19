# 输入、计算与交接

路径相对配置文件。各企业和门店分开处理。输出只写入新目录，原件留在用户授权的私有目录。

## 官方下载

通过企业智脑（SMEDC）核心技能核对当前账号及品项、订单、核销、菜单、门店卡和总部资料的实际权限。指定 `menuAnalysis.version=2` 领取 `item_sales`，保留目录中的清单、CSV 和 JSONL。最多 31 个门店日，拆分领取时使用同一截止，营业日不得重叠。将本次经官方入口核验的授权作用域和门店稳定标识传给程序。关联文件中的显示名称、原件名称与映射分别核对，保留原件名称。

```json
{
  "source": "smedc",
  "files": ["download/november"],
  "enterprise": "示例企业",
  "store": "示例店",
  "start": "2026-11-01",
  "end": "2026-11-30",
  "authorizationScope": "<当前核验的 64 位十六进制作用域>",
  "storeScope": "<当前核验的 64 位十六进制门店标识>"
}
```

旧 v1 清单缺账号与门店稳定作用域。经授权的隔离对照可用 `legacyControl: true` 单独读取，留有旧清单风险记录和独立指纹。日常分析重新按当前权限领取。文件散列用于比对已领取的内容，当前账号权限由官方入口核验。缺清单或无法核权时停止使用该官方来源。

经用户确认跨期模拟后，可增加 `"simulation":{"confirmed":true,"date":"2026-12-18","menu":"download/menu","cards":"download/cards"}`。两个目录是同店同日官方下载清单，其文件须与本轮门店标识和授权一致。可选 `catalog` 文件为本轮授权总部目录 JSON，字段 `enterprise`、`authorizationScope`、`date` 和 `products`（逐项含文本 `spu`、`sku`、`spec`）。同一 SPU 若本店和总部均有条目，身份必须一致。模拟成本保留快照日期。

## POS 附件和标准双表

```json
{
  "source": "pos",
  "files": ["sales.xlsx"],
  "enterprise": "示例企业",
  "store": "示例店",
  "start": "2026-11-01",
  "end": "2026-11-30",
  "mapping": {
    "fields": {"number":"小票编码","day":"营业日","eventId":"明细唯一编号"},
    "sheets": {"消费记录":"items","账单":"orders"},
    "cutoff": "05:00",
    "quantitySemantics": "net",
    "coverage": [{"day":"2026-11-04","status":"closed","evidence":"门店经确认的休店记录"}]
  }
}
```

支持 XLSX 及 UTF-8、GB18030 CSV。用户确认缺列附件的企业、门店归属。明细至少有日期、订单号、菜名、数量，以及单价或销售额。营业日直接使用，时间戳含午夜需按已确认切分规则处理。事件标识须能区分同单真实加菜。重复附件按投影内容核对，保留来源摘要。部分重叠且无事件标识时要求来源对照。逐店日核对独立头单和同日重号。

`quantitySemantics` 为 `net` 时保留已净扣数量，为 `gross_disjoint` 时仅在确认同一销售行的退赠数量是互斥、未净扣时使用。资料有退赠但语义未知时保留原值，暂停受影响的日销和成本。完整零行日、闭店日、缺日分开记录。有可信证据的完整零日计入开放营业日分母。闭店日从日销分母扣除。缺日暂停全期日销和零销量判定。

标准双表保留原工作表名、列序和原统计范围。ABC产品结构数据的列为菜名、售价（元）、成本（元）、销量、菜品版块、主食材（可选）。点菜模型数据的列为结账单号、日期、菜品名称、销量、单价、菜品板块、用餐人数。SKU 身份与金额验证后投影，确认的零量规格保留。仅有汇总时不推桌数、人数与共现。程序生成的完整工作簿通过规格、订单与追溯表恢复，保留模拟标记与日期。

## 本轮规则配置

所有名单只用于本轮、同店、同数据范围。默认模型是有效堂食单点。已证实包含套餐时整单移出，包括同桌加点。未决券保留核对，券名或支付渠道不能直接证明套餐。分析人员可提供 `packageProjects` 的已证实套餐核销项目或 `packageSections` 的已核 POS 标记，使用精确名称。只有归属及有效余额均能核实的项目才进套餐范围。

| 配置 | 字段与口径 |
| --- | --- |
| `rules.productRoles` | 逐 SKU 传 `sku`、`role`（`core`、`accompaniment`、`non_product`、`review`），可加 `basis`（`agent`、`operator`）、`evidence` 和 `production`。可以由 Agent 据本轮材料判断，也可以直接使用经营者指定。确认角色按 SKU 生效，用品和包装保留对账。未覆盖的常规菜保留，歧义 SKU 单独判断。 |
| `rules.excludeNames` | 本次核实的精确用品或其他排除名称，匹配原名和菜单名。旧 `excludeSections` 仅供隔离对照。 |
| `rules.people` | 可提供本店确认的 `capacity`，以及 `overrides` 数组 `{day,number,confirmed:true,people,evidence?}` 和有优先顺序的 `perHead` 数组 `{sku,requiredPerGuest:true,adjustmentsConfirmed:true,evidence?}`。每桌使用第一项可确认按位项目，保留原值和冲突。旧按位名称名单仅供追溯。 |
| `rules.unitConversions` | `{sku,from,to,factor,evidence}`，`factor` 为每一销售单位所含的配方产出单位数。加工份数只用于将卡内合计分摊一次。单位冲突保留来源销量和金额，缺换算时暂停毛利。 |
| `rules.inStock` | `{store,start,end,spu,sku,name,price,section,unit?,spec?,segment?,confirmedFullPeriod:true,evidence}`。官方来源另传 `storeScope`。`state` 可为 `available`、`discontinued` 或 `combo_only`。仅有快照或期间不完整时仍保留名册，零销量待核。 |
| `rules.sectionAvailability` | `{name,segment,store,start,end,complete:true,evidence}`，官方来源另传 `storeScope`。完整板块名单由上项提供。只用同餐段、人数可信、同期可点且完整板块的八人桌计算建议，分别去掉一桌检查超配方向是否翻转。早餐使用餐段需求数据。 |

## 事实与核验

`facts.json` 的结构版本继续为 1，规则标识为 `menu-facts.v2`。事实指纹纳入来源、确认的企业与门店、授权和门店作用域、期间、文件摘要、映射、覆盖范围、日切、规则及成本选择。目标和后续业务审批另存。调用报告前校验派生文件和本轮回答绑定的指纹。

- `summary`、`products`、`sections`、`bands`、`tables` 和 `abc` 保留原指标结构。人数待核、无入选菜的有效订单仍保留在整体点击分母。人均的头单菜品收入和人数来自同一可核样本。分价格带为每 10 元左开右闭。金额以十进制核算，按原单位记录数量和售价。
- `products` 保留 SKU 粒度销售、价格、成本和双维 ABC。`recognitionProducts`、`recognitionBaskets` 和 `recognitionPairs` 为可复核的顾客认知粒度。同店同 SPU、同菜名、单位、板块及口味主料一致的纯大、小份合席，成员保留 SKU。同桌取成员并集。其余规格保持单列。
- `sectionSamples` 保留餐段证据、点过板块的有效桌数、同餐段八人桌数、完整名册数及建议。真实零次点击与无适用样本分别记录。`peopleAudit` 保留需要核人数的原值与本次依据。`coverage` 记录来源覆盖、闭店、零日及未确认情况。
- 排除记录按首次原因、SKU 和单位保留行数、折前销售额、品项收入及对应占比。缺成本单列且只影响毛利。正成本覆盖不全的规格退出双维 ABC，其他来源差异留供复核。
- 输出清单记录输入和派生文件散列。原始行引用、核销、观测及排除分别保留在 JSONL。Excel 前面为标准双表，最后集中放置追溯与核对证据。报告正文只给经营判断、金额与行动，口径和排除集中在文末一张默认收起的卡片。

## Excel 数字溯源（追加）

`scripts/workbook.py` 在原有标准双表和追溯表之后追加 5 张数字溯源表；原有工作表、列序和值不变，标准双表仍可往返恢复。

- **追溯索引**：唯一回索入口。写明企业、门店、期间和成本口径；提供分层入口与汇总数字（订单数、销量、营业额、成本、毛利等），汇总数值和 ABC / 规格映射中的相关数字可点进对应 `SKU索引` 行。
- **SKU索引**：每个 SKU 一行（产品标识、菜品编码、菜品SKU编码、规格、单位、销量、售价、成本、品项行数、关联订单数、原料行数、成本版本、成本证据状态）。提供 ABC、规格、品项明细、SKU订单、成本原料、来源版本六个入口；入口只指向该 SKU 的第一条明细，不跨 SKU 或跨店。
- **SKU品项明细**、**SKU订单明细**：第 3 行为表头并已设置自动筛选，可按 `菜品SKU编码` 或 `标准显示名` 筛选；点菜行号与 `品项追溯` 一致，订单事实行号可回查 `订单事实`。`SKU订单明细` 将同单同 SKU 多行合并为一行销量并列出点菜行号。明细行不逐行建立超链接。
- **成本原料**：按 SKU 与成本版本列出成本卡原料。卡级字段为 `version`（摘要）、`sourceRow`、`portions`（加工份数）、`unitCost`、`outputUnit` 等；`ingredients[]` 读取 `name`、`main`、`sourceRow`、`unit`、`quantity`，并原样读取可选的 `code`（物品编码）、`gross`（毛料量）、`baseUnit`（基准单位）、`baseGross`（基准单位毛料量）、`amount`（消耗金额含税）。字段不存在则留空，不补零；无成本卡、未配置或配方生效期不明时只显示已有状态，不编造原料。
- **来源版本** 仍保存文件摘要、表头映射、观测时间等原始来源证据；`来源入口` 指向该 SKU 命中的来源版本行。`来源引用` / `订单引用` 的前缀是文件摘要，后缀可定位原件行。缺失的来源引用不设链接。

所有新增跳转使用 openpyxl `Hyperlink(location=...)` 的工作簿内地址，不含 `target`、外部关系、超链接关系或宏。新增表第 1 行 A 列（原表为 A1 首列表头）可返回 `追溯索引`。新增表首两行写明本工作簿的企业、门店与期间；筛选、入口和锚点均按同一门店内同一 SKU 的 `产品标识`、`菜品SKU编码`、`规格` 对齐。

链接只按 SKU 建立（`SKU索引` 的入口和数字），不为每条品项、订单或原料明细建链接，避免行数增大导致工作簿膨胀。金额精度与文本公式注入防护沿用 `_cell` / `_decimal`：文本始终写为 inline string，超出 Excel 15 位精度的数值保留原十进制文本。
