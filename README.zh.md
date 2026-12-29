# 企业智脑配套 Skills

面向企业智脑（SMEDC）的独立工作流。
每个 `skills/<name>/` 子目录维护自己的指导、引用、脚本、配置与测试。[English](README.md)。

## 技能目录

| Skill | 中文别名 | 用途与前置条件 |
| --- | --- | --- |
| [smedc-workflows](skills/smedc-workflows/SKILL.md) | 企业智脑-工作流 | 分别选择每日入库、评价或自然周驾驶舱，可单独[读取乐才门店](skills/smedc-workflows/references/lecai.md)；包含版本化 Codex／企微适配、准备检查、完整分批迁移与恢复。需要兼容服务与 launcher 已发布；安装不会启用任务。 |
| [smedc-business-analysis](skills/smedc-business-analysis/SKILL.md) | 企业智脑-全景驾驶舱 | 基于受权的企业智脑数据生成经营诊断和企业全景驾驶舱 HTML（自然周或自然月）；需要核心 Skill 和已认证会话。 |
| [smedc-labor-efficiency](skills/smedc-labor-efficiency/SKILL.md) | 企业智脑-餐饮人效分析 | 对比门店、部门、餐段的工时与产出，拆解人效变化，核对服务负荷及可选月度人工成本率。只读本地分析，需支持人效查询的核心技能、服务与授权。 |
| [smedc-delivery-ledger](skills/smedc-delivery-ledger/SKILL.md) | 企业智脑-配送台账 | 原始收货单上传、关联检疫照片、服务端每日 PDF／ZIP 交付；需要核心 Skill 及归档交付启用，不在本地生成台账。 |
| [smedc-inspection](skills/smedc-inspection/SKILL.md) | 企业智脑-门店巡检 | 读取和填报授权巡检卷、附现场照片、创建生效模板或保存草稿。按实际动作核对所需工具，以及当前门店填写或模板管理权限。 |
| [smedc-profit-statements](skills/smedc-profit-statements/SKILL.md) | 企业智脑-门店利润表 | 本地解析 XLS/XLSX，按门店 UUID 提交标准月报并回查。需要兼容的核心技能、服务和财务授权。 |
| [smedc-restaurant-pos-cleaning](skills/smedc-restaurant-pos-cleaning/SKILL.md) | 企业智脑-菜单分析数据准备 | 菜单分析数据准备。核对用户指定的 POS 附件或企业智脑授权下载，生成单店事实。单独整理时交付 Excel。 |
| [smedc-menu-profit-diagnosis-sop](skills/smedc-menu-profit-diagnosis-sop/SKILL.md) | 企业智脑-菜单盈利结构诊断 | 菜单盈利结构诊断。按营业额、毛利额、点单与价格带分析产品和板块。 |
| [smedc-yishuai-jiujiang-design](skills/smedc-yishuai-jiujiang-design/SKILL.md) | 企业智脑-一帅九将产品结构设计 | 一帅九将。比较核心菜品组合、同桌联动、桌型消费与日销目标。 |
| [smedc-menu-sku-slimming](skills/smedc-menu-sku-slimming/SKILL.md) | 企业智脑-菜单 SKU 精简 | 菜单 SKU 精简。区分零销量和低频菜，检查保护名单、承接关系和静态调整结果。 |
| [smedc-menu-quarterly-refresh](skills/smedc-menu-quarterly-refresh/SKILL.md) | 企业智脑-菜单季度上新 | 菜单季度上新。核对替换席位、试菜、价格、供应、产能及待签核事项。 |
| [smedc-download-lecai-attendance](skills/smedc-download-lecai-attendance/SKILL.md) | 企业智脑-乐才考勤下载 | 在本机下载及核对日结、小时借调与部门日出勤。每日入库按设置选用。 |
| [smedc-download-meituan-business-data](skills/smedc-download-meituan-business-data/SKILL.md) | 企业智脑-美团营业数据下载 | 导出原始营业 XLSX。 |
| [smedc-download-meituan-dish-sales](skills/smedc-download-meituan-dish-sales/SKILL.md) | 企业智脑-美团菜品销售下载 | 导出原始菜品销售 XLSX。 |
| [smedc-download-meituan-combo-sales](skills/smedc-download-meituan-combo-sales/SKILL.md) | 企业智脑-美团套餐销售统计下载 | 逐营业日导出并校验带规格的套餐子菜销售原始 XLSX。 |
| [smedc-download-meituan-item-sales](skills/smedc-download-meituan-item-sales/SKILL.md) | 企业智脑-美团品项销售明细下载 | 按完整营业日逐店核对单品与套餐明细、销售与退菜，保留同单加菜行。 |
| [smedc-download-meituan-coupon-redemptions](skills/smedc-download-meituan-coupon-redemptions/SKILL.md) | 企业智脑-美团团购核销明细下载 | 按收银门店和核销时间导出全平台消费与撤销，区分完整自然日和当日跨夜尾段。 |
| [smedc-download-meituan-store-dish-catalog](skills/smedc-download-meituan-store-dish-catalog/SKILL.md) | 企业智脑-美团门店菜单下载 | 从门店数据导出获取含售卖状态、预估成本和套餐组成的门店双表。 |
| [smedc-download-meituan-dish-catalog](skills/smedc-download-meituan-dish-catalog/SKILL.md) | 企业智脑-美团总部菜品目录下载 | 按集团范围导出总部菜品和总部套餐双表，检查 SKU 及套餐父子关系。 |
| [smedc-download-meituan-cost-cards](skills/smedc-download-meituan-cost-cards/SKILL.md) | 企业智脑-美团成本卡下载 | 分别校验集团完整成本卡或指定门店的堂食成本卡原件，单店按 SKU 总数和文件名核对范围。 |
| [smedc-download-meituan-delivery-ledger](skills/smedc-download-meituan-delivery-ledger/SKILL.md) | 企业智脑-美团收货单下载 | 分批导出收货单 ZIP，验证每单一份原始 XLSX。 |
| [smedc-meituan-order-details-download](skills/smedc-meituan-order-details-download/SKILL.md) | 企业智脑-美团店内订单明细下载 | 按日期口径、门店和订单状态导出店内订单明细原始 XLSX，处理异步下载及超量分段。 |
| [smedc-meituan-takeout-order-details-download](skills/smedc-meituan-takeout-order-details-download/SKILL.md) | 企业智脑-美团平台外卖订单明细下载 | 按日期口径、门店和订单条件导出平台外卖订单明细原始 XLSX，处理直接下载与异步下载清单。 |
| [smedc-reply-meituan-reviews](skills/smedc-reply-meituan-reviews/SKILL.md) | 企业智脑-美团评价回复 | 采集九列评价表，保留已有回复，只为未回复且有正文的评价起草；仅发布明确获批的新稿，需要本仓库的定制回复文案 Skill。 |
| [smedc-review-responder](skills/smedc-review-responder/SKILL.md) | 企业智脑-商家评价回复文案 | 定制中文餐饮商家回复文案；原始归属信息保留在 Skill 内。 |

仅操作美团需要浏览器能力及用户自行完成的美团登录，不需要企业智脑账号。
上传结构化数据另需用户明确要求、核心 Skill 及已认证的管理员。上传巡检照片需要当前门店的填写权限。
浏览器选择、下载处理和回复审批细则只在所链接的 Skills 中维护，README 不重复操作手册。

旧版中没有 `smedc-` 前缀的官方配套技能，升级时在原 ID 前加 `smedc-`。先核对旧版来源和本地修改，待相关任务结束后将旧目录备份到技能发现路径之外，再按新 ID 安装并核对加载路径。若新旧目录同时存在，先核实两份内容，勿覆盖。已有定时任务按[任务升级流程](skills/smedc-workflows/references/installation.md#升级本机定时任务)同步依赖，保留任务身份。

说“给我升级一下 SMEDC”即可刷新这台电脑上所有已安装的官方配套 Skill。代理按[已安装配套 Skill 更新流程](README.md#refresh-installed-companions-during-a-general-upgrade)核验来源、替换并验证宿主加载。WorkBuddy 按同一来源提交同步适用的覆盖文件。

## 本地菜单分析

只整理资料时安装 `smedc-restaurant-pos-cleaning`。出报告时再选表中的一个专业技能。使用同一提交的完整目录，保留技能 ID、脚本、说明和本地样式。已有同名技能时，先核实来源与实际加载路径，保留用户定制，避免覆盖或误用旧副本。[WorkBuddy 按需安装](workbuddy/INSTALL.md#本地菜单分析)沿用相同的五个 ID。

按准备技能说明检查 Python 3.11+ 及[表格依赖](skills/smedc-restaurant-pos-cleaning/requirements.txt)。用户指定附件时直接核对本地 Excel 或 CSV。读取企业智脑资料时需官方核心技能、已发布且支持菜单关联的客户端，以及本次账号对相关门店与类别的有效权限。切换报告时先核对店期、权限和版本，只有仍适用的资料才可复用。缺少成本或经营决定时，报告标明可核实范围与待确认项。

在相应技能目录执行公开命令。配置与输出放在私有工作目录，用绝对路径替换下列参数。单独交付 Excel 时为首条命令添加 `--excel`，生成所选报告时可为第二条命令添加 `--answers ANSWERS.json`。

```sh
python3 scripts/prepare.py --config CONFIG.json --output NEW_DIR
python3 scripts/build_report.py --facts NEW_DIR/facts.json --output REPORT.html
```

四份报告中的每一份都独立生成一份离线 HTML。按用户请求交付，不自动上传或发送。实际经营目标、保护名单和历史成本模拟选择仅用于本次分析。

## 通用流程与企业配置

分发技能不携带企业名、门店名单、来源账号、收件邮箱、回复白名单或企业原时间表。
独立技能使用本次请求和实际页面范围；`smedc-workflows` 读取已确认的企业配置后调用对应技能。
新安装时间由用户确认，迁移保留原宿主实际读回的计划；不使用某个企业的日程作为全局默认。
macOS Codex、企微、北京时间和美团报表格式是当前工作流包的支持范围，不代表企业身份。
`smedc-review-responder` 的中文餐饮语气是通用默认风格；品牌事实、语气要求与发布授权由调用流程提供。
测试中的虚拟企业、来源身份和历史时间表仅用于回归验证，不作为安装输入。

## 版本归属

[官方核心 Skill](https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/SKILL.md)
维护唯一批准的 launcher 精确安装 pin，以及更新、登录流程。Companion 使用该 pin 和 MCP entry
`smedc`，不选 npm `latest`，不从服务元数据自行改 pin，也不另定安装版本。
包发布、服务部署、租户配置分别核对。

Skill 修订以来源 Git commit 和子目录标识，不使用 launcher 版本号代替。
更新本仓库不等于更新核心 Skill、launcher 或本机已安装副本。缺少前置项时停止数据访问，
安装或升级仅在用户授权范围内进行。

## 安装与更新

使用 `~/.agents/skills`（Windows 为 `%USERPROFILE%\.agents\skills`）。以下仅为**首次安装示例**，
只执行用户请求的 Skill 对应命令，目标目录必须不存在；临时 checkout 路径已存在时另选新路径。

需要访问企业智脑时，只安装核心子目录：

```bash
mkdir -p ~/.agents/skills
git clone https://github.com/YinXiaoyu-1998/smedc-mcp-skill.git /tmp/smedc-mcp-skill
cp -R /tmp/smedc-mcp-skill/skills/smedc-mcp ~/.agents/skills/smedc-mcp
```

配套仓库只需克隆一次，再复制请求范围内的子目录：

```bash
git clone https://github.com/YinXiaoyu-1998/smedc-companion-skills.git /tmp/smedc-companion-skills
cp -R /tmp/smedc-companion-skills/skills/smedc-workflows ~/.agents/skills/smedc-workflows
cp -R /tmp/smedc-companion-skills/skills/smedc-business-analysis ~/.agents/skills/smedc-business-analysis
cp -R /tmp/smedc-companion-skills/skills/smedc-labor-efficiency ~/.agents/skills/smedc-labor-efficiency
cp -R /tmp/smedc-companion-skills/skills/smedc-delivery-ledger ~/.agents/skills/smedc-delivery-ledger
cp -R /tmp/smedc-companion-skills/skills/smedc-inspection ~/.agents/skills/smedc-inspection
cp -R /tmp/smedc-companion-skills/skills/smedc-profit-statements ~/.agents/skills/smedc-profit-statements
cp -R /tmp/smedc-companion-skills/skills/smedc-restaurant-pos-cleaning ~/.agents/skills/smedc-restaurant-pos-cleaning
cp -R /tmp/smedc-companion-skills/skills/smedc-menu-profit-diagnosis-sop ~/.agents/skills/smedc-menu-profit-diagnosis-sop
cp -R /tmp/smedc-companion-skills/skills/smedc-yishuai-jiujiang-design ~/.agents/skills/smedc-yishuai-jiujiang-design
cp -R /tmp/smedc-companion-skills/skills/smedc-menu-sku-slimming ~/.agents/skills/smedc-menu-sku-slimming
cp -R /tmp/smedc-companion-skills/skills/smedc-menu-quarterly-refresh ~/.agents/skills/smedc-menu-quarterly-refresh
cp -R /tmp/smedc-companion-skills/skills/smedc-download-lecai-attendance ~/.agents/skills/smedc-download-lecai-attendance
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-business-data ~/.agents/skills/smedc-download-meituan-business-data
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-dish-sales ~/.agents/skills/smedc-download-meituan-dish-sales
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-combo-sales ~/.agents/skills/smedc-download-meituan-combo-sales
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-item-sales ~/.agents/skills/smedc-download-meituan-item-sales
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-coupon-redemptions ~/.agents/skills/smedc-download-meituan-coupon-redemptions
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-store-dish-catalog ~/.agents/skills/smedc-download-meituan-store-dish-catalog
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-dish-catalog ~/.agents/skills/smedc-download-meituan-dish-catalog
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-cost-cards ~/.agents/skills/smedc-download-meituan-cost-cards
cp -R /tmp/smedc-companion-skills/skills/smedc-download-meituan-delivery-ledger ~/.agents/skills/smedc-download-meituan-delivery-ledger
cp -R /tmp/smedc-companion-skills/skills/smedc-meituan-order-details-download ~/.agents/skills/smedc-meituan-order-details-download
cp -R /tmp/smedc-companion-skills/skills/smedc-meituan-takeout-order-details-download ~/.agents/skills/smedc-meituan-takeout-order-details-download
cp -R /tmp/smedc-companion-skills/skills/smedc-review-responder ~/.agents/skills/smedc-review-responder
cp -R /tmp/smedc-companion-skills/skills/smedc-reply-meituan-reviews ~/.agents/skills/smedc-reply-meituan-reviews
```

更新已有安装时，获取默认分支并记录 commit；比较请求范围内的完整子目录，先保留本地定制。
暂存并校验替换内容，将恢复副本放在所有 Skill 发现目录之外，再完整替换子目录。
不要覆盖合并、留下旧文件，或在发现目录内创建备份 Skill。确认文件和宿主实际加载的新副本后，
再移除恢复副本并报告完成；需要宿主重载时明确报告待完成。不得静默安装未请求的配套技能或依赖。
核心 Skill 遵循独立的[替换流程](https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/references/update-skill.md)。

## 交付物维护

先查最终文件由谁生成。只负责下载或转交的技能保留原件，台账 PDF 沿用现有格式。真正生成文档的技能修改源模板，用同一份合成输入比较改动前后的产物。

| 想改的内容 | 优先复用 | 打开成品后核对 |
| --- | --- | --- |
| 报告标识、焦点与操作 | [报告样式约定](skills/smedc-business-analysis/references/report_style.zh.md)、[通用样式](skills/smedc-business-analysis/assets/brand.css)、[品牌读取函数](skills/smedc-business-analysis/scripts/report_common.py) | 拔掉网络仍能读取海马和正文。诊断卡可用键盘展开，打印时能看到内容。 |
| 周报、月报和经营建议 | [驾驶舱生成器](skills/smedc-business-analysis/scripts/weekly_dashboard.py)、[布局](skills/smedc-business-analysis/assets/weekly/dashboard.css)、[交互](skills/smedc-business-analysis/assets/weekly/dashboard.js)、[建议嵌入](skills/smedc-business-analysis/scripts/attach_business_advisory.py) | 周月各出一份。从总览到门店，六项指标共用白底且分别可点。切换周期、选区和门店，核对零值、缺失、极值、单位、图例与顾客声音。 |
| 评价审阅表 | [工作簿与预览生成器](skills/smedc-reply-meituan-reviews/scripts/review_workbook.mjs)、[导出测试](skills/smedc-reply-meituan-reviews/tests/test_review_workbook.py) | 对照 Excel 和 PNG，检查九列顺序、长文换行、时间精度、已有回复、待审核新稿和无正文空值。预览不发布回复或触发通知。 |

区分界面色和数据色。例如侧栏可以更新品牌色，词云即使引用了相同变量也要保留原来的映射。先分开变量，再对照同一门店、日期与交互状态下的柱线、点、图例、词云、阈值和表格条件色。遇到差异先确认业务含义，不要用整页滤镜或批量替色。

主题资源随技能本地分发，避免从相邻仓或在线地址临时取样式。品牌升级时按[资源说明](https://github.com/YinXiaoyu-1998/SMEDC_FRONTEND/blob/main/design/README.md)核对版本与文件摘要。检查受影响的宿主副本，公开样例交给官网仓用模拟输入打包。更新代码不等于更新用户安装或定时任务。

## 菜单来源验证

工作流包 1.4.1 的乐才采集需要服务能力 1.3.1 或更新兼容版，以及已批准、满足最低版本的 launcher（0.40.0 或更新）。六项来源仅按明确配置加入[同一每日任务](skills/smedc-workflows/references/execution.md#菜单来源与每周检查)，旧任务不自动采集。升级前保留原安装锁和未决动作。回退时先暂停并核对在途回执，关闭新来源后再使用旧包。独立下载只取得原件。

用 `python3 tests/menu_fixture.py OUTPUT_DIR` 在空临时目录生成 S0 三份合成原件和带 SHA-256、独立期望值的 manifest.json。两单共 5 行、6 份、100 元，核销单独使用 009。时间和 ZIP 成员顺序固定，使用 Python 3.11+ 与 openpyxl 3.1.5。用 `python3 -m unittest discover -s tests -p test_menu_exports.py -v` 在临时安装中重放。五个独立下载目录各带同一份 scripts/workbook.py，修改时同步五份，回归检查逐字节一致。合成回放不代表真实美团或宿主登录验收。

品项销售、团购核销和门店菜单可独立手动批量核验。证据文件顶层写 `menuSourceVersion: 2`，用 `startDate`、`endDate` 代替 `date`。销售和核销最多连续 31 个完整日、10,000 个门店日。门店菜单只限实际观测日。定时任务、门店成本卡和核销临时段继续用 v1。批量上传前核对已批准的 0.33.0 或更新兼容版和服务能力，详见三个技能的「独立手动批量补采」。

## 开发

```bash
python3 -m pip install -r skills/smedc-business-analysis/requirements-dev.txt -r skills/smedc-reply-meituan-reviews/requirements-dev.txt -r skills/smedc-workflows/requirements-dev.txt
python3 -m pip install -r skills/smedc-profit-statements/requirements.txt
python3 scripts/validate_all_skills.py
```

定向检查：

```bash
python3 -m unittest discover -s skills/smedc-business-analysis/tests -v
python3 -m unittest discover -s skills/smedc-labor-efficiency/tests -v
python3 -m unittest discover -s skills/smedc-delivery-ledger/tests -v
python3 -m unittest discover -s tests -p test_menu_installation.py -v
```

Delivery-ledger 测试仅使用 Python 标准库；business-analysis 元数据测试另用 PyYAML。
运行和数据清理要求由各 Skill 维护。临时报表、下载数据和执行流水账不放入本仓库。

## WorkBuddy 宿主支持

使用现成附件分析菜单可直接按[本地菜单分析](workbuddy/INSTALL.md#本地菜单分析)安装和验证。以下浏览器步骤用于采集网页资料。

WorkBuddy 通过 BrowserSkill（`bsk` CLI 和 Chrome 扩展）采集网页来源。配套 Skills 安装
到 WorkBuddy 的发现目录，从同一份 Codex `skills/` 源码生成。

首次使用请按[上手指南](workbuddy/GETTING_STARTED.md)安装官方 SMEDC launcher、在 WorkBuddy
登录并连接 BrowserSkill。安装前后都可以运行 `python3 workbuddy/scripts/preflight.py`
检查本机依赖和已安装文件。美团报表 iframe 的下载步骤见[网页操作手册](workbuddy/references/browser-skill.md)。

官方核心 Skill 负责管理 SMEDC 专属 Node 运行时、批准 Launcher 配置和登录流程，WorkBuddy
基础接入不需要系统全局 Node.js 或 npm。需要工作簿或文档的所选工作流仍使用宿主提供的
Node.js 和库，不得调用 SMEDC 专属 Node 代替或加入 PATH。配套预检只读且仅本地：先核验
当前用户 WorkBuddy 用户级安装的核心 Skill 来源，再运行核心自带的本地 `preflight` 和
`config` 引导；不安装、不联网、不读取凭据，无法核验时报告需由核心 Skill 核验。配套不复制
Launcher 版本号，也不管理系统钥匙串。WorkBuddy 用户级与项目级实际生效的配置、宿主首次信任
确认、macOS 钥匙串授权和真实 `mcp__smedc__*` 工具调用分别核实。

WorkBuddy 支持中央 MCP 动作、本地文件验证和工作流续轮。自动任务禁用邮件，按已保存的企微配置交接。审阅表和
驾驶舱保留在本地。定时规格为 PAUSED，时间表由员工确认。已验收一份营业报表原件的手动采集，
真实定时触发待验收。详见[能力映射](workbuddy/HOST_MAP.md)。
