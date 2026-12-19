# 企业智脑配套 Skills

面向企业智脑（SMEDC）的独立工作流。
每个 `skills/<name>/` 子目录维护自己的指导、引用、脚本、配置与测试。[English](README.md)。

## 技能目录

| Skill | 用途与前置条件 |
| --- | --- |
| [smedc-workflows](skills/smedc-workflows/SKILL.md) | 分别选择每日入库、评价或自然周驾驶舱；包含版本化 Codex／Gmail 适配、准备检查、完整分批迁移与恢复。需要兼容服务与 launcher 已发布；安装不会启用任务。 |
| [smedc-business-analysis](skills/smedc-business-analysis/SKILL.md) | 基于受权的企业智脑数据生成经营诊断和企业全景驾驶舱 HTML（自然周或自然月）；需要核心 Skill 和已认证会话。 |
| [smedc-delivery-ledger](skills/smedc-delivery-ledger/SKILL.md) | 原始收货单上传、关联检疫照片、服务端每日 PDF／ZIP 交付；需要核心 Skill 及归档交付启用，不在本地生成台账。 |
| [smedc-inspection](skills/smedc-inspection/SKILL.md) | 读取和填报授权巡检卷、附现场照片、创建生效模板或保存草稿。按实际动作核对所需工具，以及当前门店填写或模板管理权限。 |
| [download-meituan-business-data](skills/download-meituan-business-data/SKILL.md) | 导出原始营业 XLSX。 |
| [download-meituan-dish-sales](skills/download-meituan-dish-sales/SKILL.md) | 导出原始菜品销售 XLSX。 |
| [download-meituan-combo-sales](skills/download-meituan-combo-sales/SKILL.md) | 逐营业日导出并校验带规格的套餐子菜销售原始 XLSX。 |
| [download-meituan-delivery-ledger](skills/download-meituan-delivery-ledger/SKILL.md) | 下载配送收货单，核验单张 XLSX 或 ZIP 中的逐单原件。 |
| [download-meituan-inventory](skills/download-meituan-inventory/SKILL.md) | 导出盘点、采购收货、调拨、其他入库和报损明细。校验需 Python 3.11+ 和 `openpyxl`。配送收货单用 `download-meituan-delivery-ledger`。 |
| [smedc-cost-control](skills/smedc-cost-control/SKILL.md) | 在本地计算各店原料用量与差额，交付 CSV。需 Python 3.11+、`openpyxl`、`smedc-mcp` 成本卡读取权限及已核对的库存、收货、单品和套餐子菜销量。 |
| [meituan-order-details-download](skills/meituan-order-details-download/SKILL.md) | 按日期口径、门店和订单状态导出店内订单明细原始 XLSX，处理异步下载及超量分段。 |
| [meituan-takeout-order-details-download](skills/meituan-takeout-order-details-download/SKILL.md) | 按日期口径、门店和订单条件导出平台外卖订单明细原始 XLSX，处理直接下载与异步下载清单。 |
| [reply-meituan-reviews](skills/reply-meituan-reviews/SKILL.md) | 采集九列评价表，保留已有回复，只为未回复且有正文的评价起草；仅发布明确获批的新稿，需要本仓库的定制回复文案 Skill。 |
| [review-responder](skills/review-responder/SKILL.md) | 定制中文餐饮商家回复文案；原始归属信息保留在 Skill 内。 |

仅操作美团需要浏览器能力及用户自行完成的美团登录，不需要企业智脑账号。
上传结构化数据另需用户明确要求、核心 Skill 及已认证的管理员。上传巡检照片需要当前门店的填写权限。
浏览器选择、下载处理和回复审批细则只在所链接的 Skills 中维护，README 不重复操作手册。

说“给我升级一下 SMEDC”即可刷新这台电脑上所有已安装的官方配套 Skill。代理按[已安装配套 Skill 更新流程](README.md#refresh-installed-companions-during-a-general-upgrade)核验来源、替换并验证宿主加载。WorkBuddy 按同一来源提交同步适用的覆盖文件。

## 通用流程与企业配置

分发技能不携带企业名、门店名单、来源账号、收件邮箱、回复白名单或企业原时间表。
独立技能使用本次请求和实际页面范围；`smedc-workflows` 读取已确认的企业配置后调用对应技能。
新安装时间由用户确认，迁移保留原宿主实际读回的计划；不使用某个企业的日程作为全局默认。
macOS Codex、Gmail、北京时间和美团报表格式是当前工作流包的支持范围，不代表企业身份。
`review-responder` 的中文餐饮语气是通用默认风格；品牌事实、语气要求与发布授权由调用流程提供。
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
cp -R /tmp/smedc-companion-skills/skills/smedc-delivery-ledger ~/.agents/skills/smedc-delivery-ledger
cp -R /tmp/smedc-companion-skills/skills/smedc-inspection ~/.agents/skills/smedc-inspection
cp -R /tmp/smedc-companion-skills/skills/download-meituan-business-data ~/.agents/skills/download-meituan-business-data
cp -R /tmp/smedc-companion-skills/skills/download-meituan-dish-sales ~/.agents/skills/download-meituan-dish-sales
cp -R /tmp/smedc-companion-skills/skills/download-meituan-combo-sales ~/.agents/skills/download-meituan-combo-sales
cp -R /tmp/smedc-companion-skills/skills/download-meituan-delivery-ledger ~/.agents/skills/download-meituan-delivery-ledger
cp -R /tmp/smedc-companion-skills/skills/download-meituan-inventory ~/.agents/skills/download-meituan-inventory
cp -R /tmp/smedc-companion-skills/skills/smedc-cost-control ~/.agents/skills/smedc-cost-control
cp -R /tmp/smedc-companion-skills/skills/meituan-order-details-download ~/.agents/skills/meituan-order-details-download
cp -R /tmp/smedc-companion-skills/skills/meituan-takeout-order-details-download ~/.agents/skills/meituan-takeout-order-details-download
cp -R /tmp/smedc-companion-skills/skills/review-responder ~/.agents/skills/review-responder
cp -R /tmp/smedc-companion-skills/skills/reply-meituan-reviews ~/.agents/skills/reply-meituan-reviews
```

更新已有安装时，获取默认分支并记录 commit；比较请求范围内的完整子目录，先保留本地定制。
暂存并校验替换内容，将恢复副本放在所有 Skill 发现目录之外，再完整替换子目录。
不要覆盖合并、留下旧文件，或在发现目录内创建备份 Skill。确认文件和宿主实际加载的新副本后，
再移除恢复副本并报告完成；需要宿主重载时明确报告待完成。不得静默安装未请求的配套技能或依赖。
核心 Skill 遵循独立的[替换流程](https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/references/update-skill.md)。

## 开发

```bash
python3 -m pip install -r skills/smedc-business-analysis/requirements-dev.txt -r skills/reply-meituan-reviews/requirements-dev.txt -r skills/smedc-workflows/requirements-dev.txt
python3 scripts/validate_all_skills.py
```

定向检查：

```bash
python3 -m unittest discover -s skills/smedc-business-analysis/tests -v
python3 -m unittest discover -s skills/smedc-delivery-ledger/tests -v
```

Delivery-ledger 测试仅使用 Python 标准库；business-analysis 元数据测试另用 PyYAML。
运行和数据清理要求由各 Skill 维护。临时报表、下载数据和执行流水账不放入本仓库。

## WorkBuddy 宿主支持

WorkBuddy 通过 BrowserSkill（`bsk` CLI 和 Chrome 扩展）采集网页来源。配套 Skills 安装
到 WorkBuddy 的发现目录，从同一份 Codex `skills/` 源码生成。

首次使用请按[上手指南](workbuddy/GETTING_STARTED.md)安装官方 SMEDC launcher、在 WorkBuddy
登录并连接 BrowserSkill。安装前后都可以运行 `python3 workbuddy/scripts/preflight.py`
检查本机依赖和已安装文件。美团报表 iframe 的下载步骤见[网页操作手册](workbuddy/references/browser-skill.md)。

WorkBuddy 支持中央 MCP 动作、本地文件验证和工作流续轮。邮件阶段记录为 blocked，审阅表和
驾驶舱保留在本地。定时规格为 PAUSED，时间表由员工确认。已验收一份营业报表原件的手动采集，
真实定时触发待验收。详见[能力映射](workbuddy/HOST_MAP.md)。
