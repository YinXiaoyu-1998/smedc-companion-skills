> **WorkBuddy 宿主优先级（browser-skill profile）**：本文件涉及浏览器选择、登录态、
> 下载等待、宿主工具与定时任务的段落，一律以 `workbuddy/references/browser-skill.md`、`workbuddy/HOST_MAP.md`、
> `workbuddy/WORKFLOWS.md` 以及 SKILL.md 顶部的优先级章节为准。业务筛选、原件校验、
> 证据与清理门槛不变。此文件由 `workbuddy/bsk/build.py` 生成，请勿手工编辑。

# 三个固定业务执行定义

每一阶段使用 run.snapshot 中的配置、集成版本、门店和窗口；浏览器来源读取经过 runtime 的当前配置／控制／租约检查，中央支持的动作另经意图和回执检查。浏览器默认 原宿主浏览器（本宿主不适用），不可用时按 [浏览器选择与恢复](browser.md) 检查本机 Chrome。不要让中央配置指定任意脚本、URL 或工具。业务实现属于下列已有技能；执行它们的公共入口，不复制业务逻辑到定时 prompt。

## 每日美团入库

历史定时轮有 `snapshot.catchUp` 时，只按 `catchUp.remaining` 的数据集及各自的门店清单执行。队列、浏览器筛选、原件核验、上传意图及摘要使用同一份缩小后的 scope。配置中已完成的门店不再采集，不把子集替换成全店。仅取冻结单日的完整数据，券核销不前推、不采当日尾段，跳过周资料、刷新和乐才。昨日正常轮仍按原计划处理周检和滚动七日乐才。`snapshot.reusedCouponStores` 内的门店已在本执行日完成前日全天券核销，队列仅略过该项，昨日全天、当日尾段、其他门店及隔日复查照常核对。

定时旧轮跨日恢复时，仅完整日品项销售、全天券核销允许使用原执行日之后的真实观测（含 observed_zero）。绑定原运行、来源账号、门店和业务日，保留实际 observedAt。临时核销和周资料沿用原时刻限制，证据缺失记入缺口。按逐店逐日已发布范围核实成功，上传声明的门店名单不能证明所有门店都已入库。

仅处理 snapshot.configuration.datasets 中明确启用的报表，各类独立检查／恢复。来源产品为 meituan_erp，核对 sourceAccounts 中账号、集团／品牌与企业的显式对应，以及每个来源店稳定 ID／精确全名。只读匹配和排除原因；新增未映射店列为 needs_configuration，不自动扩大范围。

- business：`smedc-download-meituan-business-data`。
- dishes：`smedc-download-meituan-dish-sales`。
- combo_sales：`smedc-download-meituan-combo-sales`，逐营业日导出按门店、带规格的套餐明细。
- in_store_orders：`smedc-meituan-order-details-download`，完整已结账营业日，显式 settled_only。
- takeaway_orders：`smedc-meituan-takeout-order-details-download`。
- delivery_ledger：`smedc-download-meituan-delivery-ledger`，上传／后续服务台账复用 `smedc-delivery-ledger`。

对每个实际选择的来源门店回读完整筛选。营业用已核验的 `全量数据`，菜品用已核验的 `全量菜品`；先选常用方案再设冻结营业日。店内订单用营业日期＋已结账、其他筛选不缩小范围，导出全部查询结果。外卖用营业日期＋有效订单、状态和平台均全部，清除残留条件并导出全部查询结果。收货单用收货日期＋已收货，逐页导出并按唯一单号及查询总数对账，不执行收货操作。每份保留原文件和来源范围证据；传店内订单 `orderScope: settled_only`，收货单逐原始 XLSX 提交且省略日期参数，具体入参由核心契约核验。

按各技能原有筛选回读、异步导出 ID、分段与有界等待规则取得原件。上传前核对实际列、行数、筛选证据、SHA 和原始来源门店；原文件不改字节、不按映射重写门店。ERP 名称与已配置来源店不一致时阻塞该类上传并校正配置，不能本地改表绕过。

套餐销售按冻结的每日采集范围逐日导出。上传前运行下载技能的 `scripts/verify_combo_sales.py`，按冻结名单传 `--store`，明确全店才用 `--all-stores`。使用成功回执的文件、营业日和实际门店，单列缺少明细的门店。同日作为上传起止日期；官方 Job 确认 `published` 后才结束并清理原件。

新工作流的店内订单只有在实际 launcher／服务支持 orderScope 且首个发布版本已验证时才上传 settled_only；仅安装新 skill 或旧路径允许省略参数都不算兼容。原30列契约缺结账时间整列仍拒绝，不补造。不同／unknown 来源范围替换须服务受控预览和明确确认，ORDER_SCOPE_CONFLICT 时不强行上传或改键。历史未知口径继续 unknown。

查得零条与无来源／下载失败／缺列分开：保存有证据的 observed_zero，不传空工作簿、不清空分区、不将缺失门店日视为零。已有非空来源与新零结果冲突时留待核查。上传接受请求后继续官方状态查询，只有 published/applied 的 job 回执允许确认及该份清理。已存在的收货单按下节单独处理。

每日入库先确认批准的 launcher 和匹配服务支持 `query_jobs` 的 `import_receipt`，再用
`native.queryJobHistory({mode:"actions", workflowId, runId, limit:1})` 验证当前轮的中央动作查询。
沿用 claim/check/withLease，将 `native.linkedUploadArgs(session, intent, uploadArgs)` 交给
`upload_structured_dataset`。省略 `waitForResult` 即时领取受理回执，持久保存返回的
`jobRef`，用 `native.queryImportReceipt(jobRef)` 查本次入库。行导入读 `importBatch.status`，
分区导入读顶层 `status`。

丢失上传响应或恢复旧动作时，用 `native.findUploadJob(session, actionId)` 查原动作绑定。
若得到 accepted 且有 `job`，可将其 `{kind, id}` 作为回执引用。旧本地回执只保存了导入
ID 时，可用已知导入类型与原 ID 重建同一引用。仅有当前工作流指派权时，使用中央动作
允许披露的状态。找不到可信关联的未知动作保留 unknown，避免重复上传。

已关联的 Job 达到 published/applied 时登记 `confirmed/service_status`；达到 failed/rejected/cancelled/expired 时登记 `failed/service_status`，传真实 jobId。两类回执均写中央。未创建 Job 的明确请求拒绝仍登记 `failed/request_rejected`。换机读取成功和失败历史即可定位待核对动作。

### 菜单来源与每周检查

同一个每日任务按明确选择展开。工作流包 1.4.2 的乐才采集需要服务能力 1.3.2 或更新兼容版，以及已批准的 launcher 0.40.0 或更新兼容版；旧 1.1.0 至 1.3.x 冻结轮仍按原快照继续。新来源必须有 `menuVersion:1`。旧配置保留原选项。所有采集范围需与冻结的 ERP 账号、集团／企业和门店完全一致，停用、收权或映射冲突后立即停止相应范围。

| 选择 | 独立采集入口 | 一份原件对应的范围与终态 |
| --- | --- | --- |
| item_sales | `smedc-download-meituan-item-sales` | 每店前一完整营业日，分区 published |
| coupon_redemptions | `smedc-download-meituan-coupon-redemptions` | 每收银店分别取前日、昨日完整自然日，及今日零点至采集时刻前的 coupon_redemptions_partial。逐份核对 published，尾段只证明临时覆盖 |
| store_dish_catalog | `smedc-download-meituan-store-dish-catalog` | 每周每店一份双表，分区 published 后核对周检 |
| dish_catalog | `smedc-download-meituan-dish-catalog` | 每周按 hqAccountRef 对应总部取一份双表，目录所有批次确认后核对周检 |
| store_cost_cards | `smedc-download-meituan-cost-cards` | 每周每店独立导出 33 列门店成本卡，按观测日提交分区，published 后核对周检 |
| cost_cards | `smedc-download-meituan-cost-cards` | 每周按 hqAccountRef 对应总部取完整配方，行导入 applied 后核对周检 |

1. 先恢复未结束轮及原动作。用 `get_workflow_status({workflowId,runId})` 的新读回作为 `workflow.py execution-plan` 的 `status` 输入，和 `run`、可选 `progress` 一起传入。按上海实际执行日 executionDate 与本周周一 weekStart 检查 weeklyUpdates。周一优先，漏跑在本周下次运行补做。总部不按门店数展开。换机、新店或配置变化后仍按来源、账号、范围和周一核对。confirmed 不重做，pending 仅核对原动作，due 和明确 failed 才采集。缺少读回不新增周动作。旧轮跨日后不得把今天的菜单或当前尾段补到昨天，未决先查回执。保留遗漏范围，结束原轮后新轮按真实时刻检查。
2. 查询和下载执行各入口 SKILL.md。从任务的 sourceStoreNames 取来源店名，正式店名 storeNames 用于中央动作；若映射后不同，保留原件里的来源名。每份运行 `scripts/verify.py`，保存原件、筛选和 JSON。observed_zero 使用同一轮的 `{run,status,scopeId,verified}` 运行 `workflow.py menu-zero`，把返回的 observation 原样放入本轮摘要，不上传空表。zeroSource 绑定实际账号、来源店、筛选、上海查询时刻和零行证据。尾段只覆盖当日截止前。若返回 needs_attention 与 zeroConflicts，保留原件和查询证据。丢回包先通过 native.readSummary 读原轮及其 zeroConflicts，复用中央保存的整份 observations，禁止重发原冲突零条。原宿主 每日定时通过 `native.finishDailyRun` 核对中央 incomplete 观测、保留 evidenceHash 和未决原因，以 needs_attention 结束，继续无关日期。服务明确拒绝零观测但未指明冲突行时，保留本次未提交的零观测为 incomplete。不能自动确认冲突。其他入口按原流程保留待核对轮，不清理。先复核原正数来源、日期与查询。只有负责人明确核定完整零条可替代该版本时，才在原 observation.zeroSource 增加对应的 confirmConflictHash，值来自同范围冲突回执，原 evidenceHash 和查询信息不变。禁止自动回填冲突摘要。历史补采仅按原授权的完整日期，不额外前推或收集周资料。用户明确要求单次周刷新时，用 `manage_workflow_run` 的 prepare_backfill、昨日窗口与 refreshWeekly=true，确认预览后启动 backfill；保留返回的 refreshId，只检查该刷新范围，不抵消普通周检。
3. 对核验成功的非空原件调用 `workflow.py menu-intent`。输入 `{run,status,scopeId,verified}`，scopeId 取任务 id 去掉末尾斜线及阶段名，verified 是本份校验 JSON。重新核对原件哈希与周状态后保存返回的 prepared。原宿主 调用 `native.submitMenu(session,enterpriseName,prepared)`，仅传已核验的业务企业名。该入口执行 claim、租约和派发前复查。WorkBuddy 用相同 prepared.intent，经原生工具按相同步骤取得许可，将 enterpriseName 和当前 workflowAction 绑定加到 prepared.args 后提交。目录只用 `upsert_dish_catalog` 的 workbookPath，禁止删除与任意行写入；其余只用 `upload_structured_dataset`。集团成本卡 `cost_cards` 不传日期。门店成本卡 `store_cost_cards` 单独勾选，用一个来源店名、实际观测日、含明确未配置行的全部明细数和 `all_store_cost_cards` 提交。原文件名必须保留完整店名和观测月日，不用集团原件替代。日期分区原件的 menuSource 绑定真实检查时刻、行数、范围及筛选，不按页面日期推测采集时刻。
4. 持久保存 jobRef 和 actionId。原宿主 使用 `native.reconcileMenu(session,prepared.intent)`。两宿主均先通过 `record_workflow_action` 的 get 读原动作，结果未知、失租、超时或接管时不重发。分区与成本卡按原动作查关联 Job，若已带 published 或 applied 的发布证明则直接登记 service_status，其他情况再核对 import_receipt 终态。目录由服务核对分批并确认。仅当原轮目录仍为 intent 或 unknown，且当天仍获准续传时，复核原件哈希后用 `native.resumeCatalog(session,enterpriseName,prepared)` 沿用同一动作与原件；已处理批次仅核对摘要，不能另建动作或重传其他未决来源。明确失败的周检沿用原 actionId，重新 claim 后只续传服务允许的部分。工作流控制、权限、指定设备或租约不符时停止新派发。每次重新读取 weeklyUpdates，检查成功与内容变化分别报告。
5. 按逐文件哈希和本轮 confirmed 回执清理，换机后只处理有本机归属证据的文件。保留无法核对的原件。失败只阻塞该项，其他来源继续。资料首次观察前、漏周、归档冲突与生效时间不明单列，不把当前版本复制到过去。来源成功不代表关联数据已齐。

### 收货单逐单对账

- 从原始工作簿读取收货单号，核对来源门店并按正常路径上传。保存原上传响应中与原件匹配的 `importBatch.naturalKey`、返回的行导入 `jobRef`、原件 SHA-256、终态 `applied` 读回及中央 confirmed 回执。
- 官方明确返回 `RECEIPT_ID_CONFLICT` 时保留脱敏响应，将本次上传登记为 `failed/request_rejected`，再调 `native.findUploadJob(session, actionId)`。以服务返回的 `receipt_conflict` 关联核对原件单号和旧批次。若关联内的旧单已 applied，中央已核验企业、门店和单号。缺少可信关联时保留待核对。恢复时直接查询，无需再次提交冲突文件。
- 中央返回同号同门店、状态为 `applied` 时记「SMEDC 已存在，跳过」。旧批次的进货日期允许与本轮采集日期不同。保存中央查询结果、单号、两轮日期和本次动作 ID 作为本轮对账证据。旧批次状态未完成或不可见、门店不符、权限／服务错误、连接版本未支持查询时，保留原件并标明具体待核对原因。继续其余单据；冲突核验无需旧机回执，非冲突错误沿用原恢复规则。
- 对账分别统计新增、已存在跳过和未完成。跳过计入来源单数，可完成该门店的对账。本次被拒的上传回执仍为 failed。将已验证的跳过证据保存在 temporary 外，原件／ZIP 按整轮清理规则处理。
- 已核实完整采集范围和逐单对账时，为非空门店日提交中央 observation，带对账证据哈希 `evidenceHash` 和 `receiptCounts: {source, confirmed, skipped, pending}`。有待核对项时标记 incomplete 并列出具体中央 actionId。完整采集证据使获授权管理员可以用 Job API 更正关轮后的对账结论。

### 每日原件留存

下载与解压进入本轮 `temporary/`，逐份按中央回执及原件哈希清理。收货 ZIP 和详细导出对账也进入 temporary，待整轮成功后统一清理。逐批核对 ZIP 哈希及有效成员，所有成员均须有已入库回执或已验证的同号跳过依据。先在 temporary 外持久保存来源、日期／门店、各批哈希、查询及对账计数和逐单映射／回执索引，再让执行进度引用这些证据。已验证的零条证据同样保留。

## 美团／点评评价

使用 `smedc-reply-meituan-reviews` 的定时运行参考、`review_run.py` 和 `review_workbook.mjs`，起草用定制 `smedc-review-responder`。来源身份包含 product=meituan_reviews、accountRef、channel、优先稳定 POI/sourceStoreId，否则精确全名；同一标准店的多个 POI 独立采集。

先用 `workflow.py review-task` 从冻结 snapshot 与企业显示名生成该轮 task.json，并读取 [versioned review policy](review-execution-policy.md) 和业务技能的 `references/scheduled-runs.md`。以 task.json 的 `sourceIdentityMappings` 逐个执行确切的来源账号、POI、渠道，`mappings` 仅为兼容显示；不得再按渠道交叉展开。每个范围用冻结起止日期、全部回复状态及其他不缩小范围的筛选，优先完整导出，必要时按业务技能分页读回。保留 `run.json` 的窗口与 workflowBinding，`exports.json` 中逐份登记原路径、完整 sourceIdentity、标准店及实际筛选，交 `review_run.py` 解析。未映射只能按中央明确 exclusions 跳过。品牌事实和 tone 用于正文，不决定授权／收件人／工具。

严格保留：已回复文字不改写，评分无正文不生成／发布，图形文字无法识别按已有技能省略并记录，状态不明的行待核对；九列交付、精确时间／分数、源回复和 feedbackId 保持。sync 前读当前权限和存量，保护新旧时间；写后逐条／分页完整字段读回。只读请求最多3个并发并逐结果保存，失败和限流独立恢复；写操作未知先核对。

采集、核验、九列审阅表和同步覆盖全部选定门店及渠道。仅当 `publication.enabled` 开启时，`task.json` 的 `draftStoreNames` 与 `replyWhitelist` 才取 `publication.storeNames`，否则均为空。起草前复核当前设置，只为仍在白名单内、已核验且未回复有正文的评价拟稿。名单外或关闭自动回复时，未回复有正文的行标为“未回复有正文（仅采集）”，第三列留空。包括续跑和页面补采在内，这些行不拟稿、不发邮件、不发布，也不在总结或其他渠道请求审批。

冻结已核验的九列审阅表、文件版本与逐条发布清单。自动任务不执行邮件通知，即使旧快照中 `draftNotification.enabled=true` 也不调用邮箱工具。无合格新稿时记录筛选结果和不适用原因。

另按 [企业微信](wecom.md) 处理独立阶段 `handoff_review_drafts`。按保存的门店范围，从同一份新稿清单交接，不生成第二份草稿。先将这些评价的原始未回复事实按来源执行 `review_sync`，取得已核验的中央行 ID 和本轮确认回执，再按本轮新稿顺序合并交接。草稿不得作为商家已回复内容写入。企微失败不拦截已授权发布和后续真实回复同步。

随后处理回复发布。自动发布按 `publication.enabled`、`publication.storeNames` 和采集渠道筛选有效新稿。发布前核对来源账号、POI、feedbackId、当前未回复状态和准确稿件，claim/check 后才点发布，发布后完整真实回复读回并按 intent artifactHash 提交 provider_readback。correlationMarker 仅在本地绑定该动作。已确认或 unknown 的发布身份不可重放。同步仅使用实际已观察并验证的原评与回复；全部现行门槛成功才整轮归档／清理，保留原忽略项和各自状态的历史事项。

### 评价原件留存

用本轮 `temporary/` 保存来源导出、构建预览和审阅表中间版本。归档保存最终九列审阅表、核对过的来源范围／身份／计数与指纹、发布／同步／通知回执、恢复台账及必要审计。在关轮前按原流程验证归档、七项清理门槛和中央回执。只剩临时副本且归档证据可独立审阅时，按收尾清理临时副本。原件本身若是解决缺口或审阅争议所需的证据，将它作为必要归档证据保留。

## 企业全景驾驶舱（自然周）

使用 `smedc-business-analysis` 已有链路：build_query_plan → 官方范围下载 → load_partition_extract → assemble_query_bundle → run_weekly_report → attach_business_advisory 的 prepare/attach。使用同一生成器输出六项指标、每店图表和评价词云；智能体填写首页判断、经营建议和有证据的评价总结。按业务技能的[驾驶舱指标与顾客声音指引](../../smedc-business-analysis/references/weekly-dashboard.md)完成 prepare／attach，并在 verify_final 运行同一脚本的 `verify --report-type weekly --facts-dir ... --advisory ... --report ...`。使用评价时三步均传同一 `--review-facts`。只有 verify 通过的离线 HTML 可进入后续阶段。

build_query_plan 的 `--store-names` 传冻结的准确完整名称列表；官方下载使用这些完整名称作候选范围，load_partition_extract 在聚合前再做精确等值过滤，相似长店名不进入结果。使用完整店名匹配。超过20店时保持最多2000个完整选择，按20个来源筛选分批请求，消费时仍按全体准确名称过滤；覆盖结果也按所有选定分批完整收集，不能覆盖前一批。默认 range 下载，只有原技能明确选择且部署验证通过时才用 bundle。

驾驶舱按查询计划提取营业、菜品及店内订单数据。堂食客流和翻台率按日聚合，指标详情复用有权限的完整历史与同比窗口。每批按所选门店、工作流支持的数据集及报告窗口执行 `claim` 和 `check`，同时满足当前账号的数据类别、门店和密级权限。

按业务技能「堂食客流与估算翻台」读取可访问的订单覆盖并生成分段下载计划。历史窗口、数据覆盖或账号读取权限不足时，保留对应缺口并继续交付仍可读取的营业、菜品和翻台信息。

对读回的订单核查异常登记，按需传入核查清单。物化后归档全店及各店的逐日和周汇总，并核对最终 HTML 的覆盖与排除提示。

评价复用授权的 `query_store_reviews` 只读分页，使用本轮已核对的准确企业、门店与周窗口。每页前核对最新配置、权限及租约，使用 `native.withLease` 并保存实际读回；权限或覆盖不齐时记录缺口。读取评价不登记为同步或发布。

驾驶舱固定使用业务技能中的关联名称优先匹配、原品项数量保留与餐具收费分列规则；不由企业配置关闭，不复制本机 HTML 替换脚本。

可选 store-groups JSON 为 schemaVersion=1、groups={任意非空组名:[精确店名,...]}，来自中央 groups，不固定要求“大店／小店”。各店只归一个分组；分组不能扩大范围。未分组的已选门店继续纳入，并标未分组。报告 organization 仍来自当前认证账户，展示 company 不充当授权。

沿用上一自然周、环比周、可比同比及既有趋势窗口定义；范围下载受数据权限和coverage约束，不自动补采历史。保留数据缺口、partial 和读取失败的区别。只有通过事实、经营建议和 HTML 完整性核验的最终报告可投递。留存唯一核验版 HTML，保存文件的 SHA-256。[企微](wecom.md)按冻结配置投递该文件。企微关闭时仅在本机留存，失败或未知时保留证据，不改发邮件。

`wecomDelivery.mode=server` 时，`deliverWeeklyReport` 在 `verify_final` 后用同一 HTML 摘要调官方 `manage_workflow_run` 的 `handoff_weekly`，之后只读回 `get_workflow_status.runs[].wecomHandoff`。此模式不检查本机企微 CLI、不创建 `wecom` 动作、不调用本机企微发送；原 `host` 模式流程不变。

### 驾驶舱文件留存

用本轮 `temporary/` 保存工作区里的下载副本、查询明细、组装 bundle 和渲染中间件。保留最终 HTML、覆盖与缺口、核验输出、报告依据的聚合事实、下载摘要以及已启用时的投递回执。候选文件在最终 HTML 和保留证据核验、按已启用渠道核验投递结果后随整轮收尾清理。launcher 自带目录继续由 launcher 的过期清理处理。若报告依赖外部资源，先验证 HTML 和保留资源一起可打开。服务端企微已接管但 `wecomHandoff` 尚未确认时，本轮状态可能为 `partial`；宿主职责已完成就正常关轮，不等待轮询，也不满足 `finishedCleanupProof` 门槛时按原规则保留临时文件。

## 每日任务中的乐才考勤

- 仅同一个 `meituan-daily-ingestion` 定时轮有冻结的 `snapshot.lecaiWindow` 时启用。主窗口仍为昨日，子窗口从昨日向前六天，首尾都取。原轮跨午夜仍按原窗口。缺少子窗口、手动补采、菜单周更单独刷新、评价或周报均不派生。不要用当前时间补窗口。
- WorkBuddy 和其他宿主在核实本机官方 launcher 不低于 0.40.0 后，给列表和详情的 query、get_workflow_status 顶层、record_workflow_action 的 get 请求顶层逐页加 `lecaiAware:true`。旧版和未核实版本省略。进入和接管均先 `recoverActions` 读完当前轮所有原动作，传 `attendanceActions` 到 `execution-plan`。读取冻结来源、安装绑定、租约及实时授权，做本机登录和下载能力核实。仍有待采范围时按[读取乐才门店](lecai.md)在本轮重新检查并提交目录。仅实际登录与下载可用且提交已读回时，把返回的 `{lecaiReady,lecaiDiscovery}` 传给执行计划及本次会话，禁止改冻结快照。独立准备失败仅阻塞乐才，继续美团。共用浏览器时按队列串行操作。
- 核对 `attendance/collect` 的 scope，实际只选 pendingStoreDays 中尚未受理的店日。调用 `smedc-download-lecai-attendance`。凭据只在指定电脑。以组织树和实际查询结果为准。优先合查相同有效日期的多店连续日结。带 workflow:true 运行 collect.py preflight。没有收档字段就省略 closed 和 closures，未锁定、待确认仍可采。明确存在收档标记时按 split 复查，defer 只保留真实读回。仅对最终范围登记并按 trigger 导出，小时借调仍覆盖所有相关两端。回到 `attendance/validate` 时执行其 verify，传 `workflow:true`、collect 任务返回的 `attendanceDepartmentPaths` 和本轮观测时间。必须导出所属部门全路径和考勤部门。考勤部门为准，简称仅在完整组织树中唯一时可解析。保留档案店，同一日的两端原子提交。普通日结即使没有小时借调也可跨店，禁止相加单店人数或按档案店推断工作店。将同来源前轮确认的 links 传为 previousLinks，含已撤销的跨店关系。核对跨日同工号与同名冲突、店日范围、未收档、缺卡和汇总。登记原件摘要和私有清单，进度引用持久的清单及回执，不引用待清理文件。缺口按返回店日保留，不能按空表清旧值。
- 将 `attendanceManifest` 设为本轮清单路径再规划。每项 import_attendance 找清单中覆盖该店日的唯一 batch，联店同日只调用一次。执行 `python3 scripts/workflow.py attendance-intent --input INPUT_JSON --output PREPARED_JSON`，输入 `{run,manifestPath,sourceHash,attendanceActions,lecaiReady,lecaiDiscovery}`，带齐原动作以防换机重复。用 `native.submitAttendance(session, prepared)` 检查并提交，丢失响应先用 `native.reconcileAttendance(session, prepared.intent)` 查询。WorkBuddy 用原生工具先续租、check_actions、record_workflow_action.intent 再次实时核验，最后调用 `manage_workforce` 的 `{request:{action:"import_external_attendance",enterpriseKey,file:prepared.args.file,workflowAction:{workflowId,runId,installationId,assignmentEpoch,controlVersion,actionId}}}`。工作簿、身份与打卡明细均不可贴到工具入参或日志。
- 以原动作 `record_workflow_action.get` 的 confirmed 与 receipt.attendance 为准。服务原子确认，不补写 record_receipts。失租或响应丢失先恢复原轮，核对原动作和当前授权。confirmed 不重放，unknown 只查证。原 intent 无回执或 failed 有明确失败证据（如 request_rejected）时，从原清单和同一规范文件按 resumeActionId 重建，禁止重新导出、改摘要或换动作。仅当服务再次认领返回同一 actionId、相同 identityHash、state 为 intent 且 permitted 为 true，才在有效租约和权限复核通过后提交。分块传输同样使用原文件。缺文件或证据不明时保留待核。刷新 attendanceActions 后再规划，已确认店日无需本地勾选。最后用 `cleanupProof` 读完关联动作，`cleanup` 另传 `run`、`attendanceManifest`。原件可引用所属批次的 actionId，标准文件必须引用对应 actionId。全范围回执齐备才清理。待处理时保留原件、清单和计数。
- 原轮校验受阻且未生成任何批次时，先 resume 原轮并读完动作，刷新乐才目录及权限。没有认领过任何考勤动作时，在本轮私有目录准备 `{run,attendanceManifest,attendanceActions,verifyInput,originalHashes}`，分别取最新 session、原清单路径、原轮完整考勤动作、原 verify 输入路径和按 reports 文件顺序留存的 SHA-256（沿用原下载核验或原审计证据，不得临时重算充当旧证据）。运行 `python3 scripts/workflow.py attendance-recheck --input INPUT_JSON`。通过后仅对返回的 verifyInput、privateDir 原地重跑乐才技能的 `collect.py verify` 一次，保留 observedAt、前后筛选、previousLinks 和原件。无需 reserve、recover 或浏览器导出。核对新清单与原摘要，更新 attendanceManifest 后只解除原 attendance/validate 的文件阻塞，不改其他证据。已有批次或认领则按原动作恢复，禁止换文件。
- verify 退出 1 时仍带回 attendanceManifest，提交所有完整批次。续跑使用已核验的同一清单和中央回执，不再采集已有规范文件或本轮明确延期的店日。明确未收档、归属不明或数据矛盾的店日及其关联组保留原结果。不得用未收档行推断其他日期的身份冲突。
- 其余任务完成后若 `readyForPartial:true`，按[收尾与下一轮](invocation.md#收尾与下一轮)提交 partialSummary 及本轮实际 observations。完成本轮关轮后由下一正常七日窗口复查，无需等待收档、另开补跑或新建任务。
- 逐店日展示新增（changed 且 version 为 1）、修正、未变化、缺口与失败。每份回执的 created、linked、pending 仅用于该批。整轮待核身份和待补档员工按服务端去重汇总，缺少汇总时不要跨日相加。结果进入原轮，存在缺口按 partial 处理。企微只沿用服务端原有整轮汇总，不加名单、个人字段或收件人。自动周报不引用本地人效报告。
