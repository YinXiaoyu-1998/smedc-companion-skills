# 测算和交付

使用 Node.js 20+，营业分区汇总另用 Python 3.11+，均只用标准库。从本技能目录执行。输入、输出与附件都留在技能及源码仓外的本次私有目录，使用绝对路径。下列 JSON 是 Agent 内部一次性工作材料，无需用户填写，不新增企业智脑字段。路径相对输入文件或为绝对路径。每次选择新的输出文件名。

```sh
node scripts/report.cjs INPUT.json --check
node scripts/report.cjs INPUT.json OUTPUT.html
```

## 初筛

第一条只要求 `params`，可附 `channels`。先算、读警示和资金表、补证，再完成正式输入。以下仅示意字段位置，中文占位需全部换成本次判断，不能直接交付。来源按数组顺序从 1 编号。

```json
{
  "enterprise":"业务企业全名", "site":"项目及铺号", "address":"核对过的地址", "date":"评估日期",
  "params":{"mode":"fixed","unit":"month","quote":null,"gross":null,"usable":null},
  "basis":"报价计量、谁承担哪些费用、每个假设取值的理由及范围", "basisRefs":[1],
  "sources":[{"kind":"user","note":"材料名称、日期、位置及关键事实"}],
  "decision":"hold", "reason":"最重要的影响和决定性条件", "refs":[1],
  "actions":["下一步由谁在什么条件下验证什么，结果如何改变决定"],
  "checks":[{"item":"经营所需的一项关键条件","status":"unknown","note":"缺什么证明及索取对象","refs":[1]}],
  "findings":[{"title":"具体发现","observation":"有依据的事实","impact":"对这个品牌的经营影响","refs":[1]}],
  "challenge":"最可能推翻当前判断的证据及验证办法"
}
```

- `sources` 可用 `user` 提供材料、`visit` 现场观察、`smedc` 授权经营汇总、`public` 公开核查（另填 `url`，使用不含查询串和签名的公开原文链接）、`assumption` 情景假设。每条写明对象、出处、时间和范围。推算解释假设如何得到。每个关键发现独立引用来源，假设要在正文就近标明。
- `photos` 可传对象数组，含 `path`、`caption`、`refs`。嵌入本次允许展示的本地 JPEG、PNG、WebP（单张至多 16 MiB）。先查看原图，选必要且已脱敏的图片，避免暴露个人信息或定位元数据。无法安全展示时只保留文字观察。不要将本地路径填入说明。
- `peers` 可填写本轮 `peers.py` 的输出文件路径。企业须一致。正文说明样本取舍、周内周末、餐段、渠道与新店差异。报告中不放原始分区。
- `checks` 分别用 `clear`、`unknown`、`blocked`。未知不能写成不满足。已确认无法解决的开业硬伤必须 `stop`。可要求 `hold` 暂缓、`negotiate` 调整商务、`review` 进入投资复核。后者需要全部关键条件已核实、可比店、目标达标、完整租期现金流、至少一项降低月结余的压力测试且无重大警示。没有任何状态代表自动批准签约。
- 正文与行动中的计算值优先用 `[[rent]]`、`[[breakEven]]`、`[[profit]]`、`[[cap]]`、`[[goal]]`、`[[orders]]`、`[[beOrders]]`、`[[goalOrders]]`、`[[more]]`、`[[need]]`、`[[payback]]`，单位自行写在标识后。缺失指标不引用。

## 参数与口径

金额使用人民币元，面积平方米，百分数 8 表示 8%。数值用 JSON 数字。未知省略或填 null，只有确证或明示假设才可填 0。字段表按问题取用。

| 参数 | 含义 |
|---|---|
| `mode` / `unit` | fixed 固定、higher 保底和扣点取高、plus 底租另加扣点、share 纯扣点。month 月租、year 年租、sqmMonth 每平月租、sqmDay 每平日租。纯扣点用 month，省略 quote。报价口径不明时不填金额，分情景写明解释。 |
| `quote, rate, area` | 原始报价、扣点百分数、合同明确的计租面积。日租按全年 365 天月均换算。合同另有计租日规则时先明确换算为月租并注明。 |
| `gross, usable` | 建筑和使用面积。不得默认任一等于计租面积。分别核对公摊、后厨与可安排的顾客区域。 |
| `fees, labor, overhead` | 每月物业及其他固定场地费、基础人工、其余固定支出，均不含租金。三者齐备才计算保本。 |
| `sales, margin` | 稳定月同口径收入、扣除全部随销量变化的成本后的贡献毛益率。若有分渠道数据，改在顶层传 `channels` 数组，每项含 `name,sales,volumeCost`，即渠道、收入和变动成本，程序合并后计算贡献率。两种输入不并用。 |
| `target, days, ticket, capacity` | 企业要求的月经营结余、月营业天数、折后单均、同口径日均可承接单量上限。capacity 需按各餐段分别核实后汇总。 |
| `extraDays, extraTicket, extraMargin, extraCapacity` | 为填补目标差额，指定某餐段每月营业天数、增量单均、增量贡献毛益率、每次餐段剩余单量能力。正文写清餐段，新增人手或设备另做情景。 |
| `lost` | 被分流的老店月贡献损失与新增总部支出之和。仅用于企业增量。 |
| `outlay, deposit, months, free, step, prepay, exit, ramp` | 不含押金和预付租金的一次性开办投入、可退押金、租约月数、前期全免租月数、底租年递增百分数、预付月数、末月其他净回收、从租约首月起每月收入占正常月的百分数数组（装修无收入月填 0，余月按 100%，明确无爬坡才用空数组）。另传 `budget` 可核对资金占用。 |

**用实际业务校准。** 先看租金和面积利用，再看[本量利门槛](https://www.accaglobal.com/gb/en/student/exam-support-resources/fundamentals-exams-study-resources/f5/technical-articles/CVP-analysis.html)、单量是否能被需求及容量同时支持。收入缺失仍可给保本线。缺成本可看可用固定开支或所需贡献率。无可信预测则给门槛和验证动作，不硬凑经营利润。比较实际租金与扣租前结余减目标所得上限。单降保底无效时同时谈扣点。不要用净利或单菜毛利替换贡献率。

**压力测试。** 顶层 `cases` 为数组，每项含 `name,reason,refs,changes`。`changes` 局部覆盖 params，其余沿用原方案，写清具体变化量。分渠道时切换情景直接覆盖汇总 sales 和 margin。根据弱店、旺季影响、替代动线、不同报价、用工台阶或店型调整选取有依据的变化。不得给不同铺位直接套相同的需求和产能。提出降租或改店型后重算，复核可操作性。

**回收分析。** 现金流模块要求完整投入、租期、变动和固定经营成本等参数。按[增量现金流和回收期](https://www.accaglobal.com/gb/en/student/exam-support-resources/foundation-level-study-resources/ffm/ffm-technical-articles/discounted-payback.html)评估，分开考虑资金峰值、回本发生月份、期末净现金流。月初付底租、月末结超额扣点，押金末月全退，全免租不免物业及固定开支，按约定期末净回收反映退场费用。试算不含税费融资调整和折现。若有分段扣点、只免部分租金、按不同基数抽成、变动人工台阶或复杂结算，不用简单模型冒充合同精算。可分别在每个适用区间试算，写出边界，无法覆盖时留空相关结果，注明需复核的条款。
