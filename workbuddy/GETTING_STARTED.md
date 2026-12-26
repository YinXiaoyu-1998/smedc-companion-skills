# 在 WorkBuddy 安装企业智脑（SMEDC）配套 Skills

**仅分析菜单或整理表格**时，先按[本地菜单分析](INSTALL.md#本地菜单分析)安装所需技能。使用现成的本地附件可直接开始。读取企业智脑（SMEDC）时另做第 2 步，核对身份、工具能力和本次授权。只有采集美团网页原件才需要连接浏览器。

以下是同一台电脑上的 WorkBuddy、Chrome 和 BrowserSkill 本地连接流程。需要 Git、Python 3.11+
运行配套安装和只读预检。企业智脑（SMEDC）基础接入不需要预装全局 Node.js 或 npm：官方核心
Skill 负责安装并管理 SMEDC 专属 Node 运行时、批准的 Launcher 和启动配置。需要工作簿或文档
生成的 WorkBuddy 工作流仍使用宿主提供的 Node.js 和库构建，不得调用 SMEDC 专属 Node 代替，
也不要把它加入 PATH。配套 Skill 不复制 Launcher 批准版本号，也不要求管理钥匙串。

## 1. 克隆配套仓库并检查缺项

```bash
git clone https://github.com/YinXiaoyu-1998/smedc-companion-skills.git
cd smedc-companion-skills
python3 workbuddy/scripts/preflight.py
```

只读自检不安装、不联网、不读取凭据，也不运行登录或 `self-check`。它先核对当前用户的
WorkBuddy 用户级核心 Skill 与独立核验的官方副本。未提供副本时仅报告待核实。核验通过才运行核心 Skill 自带的本地引导
`preflight` 与 `config`，展示专属运行时与批准启动配置是否就绪。无法核验核心来源时不执行
其脚本，并报告需由核心 Skill 核验；项目级、仓库或自定义目录中的脚本不会执行。SMEDC 身份、
WorkBuddy 能否发现 Skill 和美团登录态需要在 WorkBuddy 会话里核实；本地预检通过不代表已登录、
已连接或已完成宿主首次信任。安装后也可以在任一已安装的配套 Skill 目录中运行同一条
`preflight.py` 命令。

## 2. 安装核心 Skill，连接 SMEDC 并登录

首次安装核心 Skill 时，复制官方仓库中的 Skill 子目录。已有安装时按核心 Skill 的更新流程处理。

```bash
core_checkout=$(mktemp -d "${TMPDIR:-/tmp}/smedc-core.XXXXXX")
git clone https://github.com/YinXiaoyu-1998/smedc-mcp-skill.git "$core_checkout"
mkdir -p ~/.workbuddy/skills/smedc-mcp
cp -R "$core_checkout/skills/smedc-mcp/." ~/.workbuddy/skills/smedc-mcp/
```

1. 按[核心 Skill 的官方安装指引](https://github.com/YinXiaoyu-1998/smedc-mcp-skill/blob/main/skills/smedc-mcp/SKILL.md#official-install-or-update)
   完成专属 Node 运行时和经批准 Launcher 的安装。不要改用系统 `node`、npm `latest`、
   独立版本号或单项 `command`；`self-check` 等可能读写凭据的深度检查只在核心 Skill 要求
   排障时使用，不作为配套预检或每轮运行步骤。版本和平台路径都以核心 Skill 为准。
2. 按 [WorkBuddy 的 MCP 指南](https://www.codebuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/MCP-Guide)
   在 WorkBuddy 添加或确认名为 `smedc` 的本地 stdio MCP。使用核心 Skill 生成的完整配置：
   `command` 是专属 Node 绝对路径，`args` 是 Launcher JS 绝对路径加 `serve`，`env` 按
   核心配置仅设置 `SMEDC_BASE_URL`。WorkBuddy 的用户级与项目级入口按当前模式实际生效者为
   准，部分模式会忽略项目级入口。不要只看配置文件是否存在。保留其他 MCP
   连接器。保存后新建对话，实际调用原生 `mcp__smedc__*` 只读工具核对工具发现和返回，不能
   只凭配置、静态工具列表或核心自检判定已连接。
3. WorkBuddy 首次使用/连接时的信任确认由员工在 WorkBuddy 中完成，它与 macOS 钥匙串授权、
   企业智脑官方网页登录分别记录。不要修改 WorkBuddy 的审批数据库或记录代替用户确认；若再次出现
   macOS 钥匙串授权请求，停止该路径并记录时间、宿主、程序身份和阶段，不要求员工提供系统密码
   或手工管理钥匙串。
4. 开一个 WorkBuddy 新会话，请它加载 `smedc-mcp` 并调用 `smedc_auth_status`。
   如果需要认证，通过核心 Skill 的 `smedc_login` 打开官方页面，由本人完成登录，回到会话
   再确认状态。后续工作流还需要员工账号拥有对应的中央配置与权限。

由安装代理核对官方来源与修订后，用独立检出的同版目录复核。不要将安装目录自身作为依据。

```bash
python3 workbuddy/scripts/preflight.py --verified-core "$core_checkout/skills/smedc-mcp"
```

## 3. 安装和连接 BrowserSkill

1. 按[腾讯的 BrowserSkill 安装指引](https://github.com/Tencent/BrowserSkill/blob/main/AGENT_INSTALL.md)
   安装 `bsk` CLI，并按指南把 `browser-skill` 安装或启用在 WorkBuddy。宿主命令调用应能执行
   `bsk --version`。如果 CLI 在默认的 `~/.local/bin`，每次新的 shell 调用都用完整路径或设置
   好该次调用的 PATH。Windows 的默认可执行文件为 `bsk.exe`。
2. **先检查 daemon**。在 WorkBuddy 运行 `BSK_AUTO_START=0 bsk status --json`。确认没有 daemon
   或启动中的后台任务时，请 WorkBuddy 用宿主管理的后台任务运行
   `BSK_AUTO_START=0 bsk daemon start --foreground`，再用另一次工具调用复查 `status --json`。
   后续调用使用同一个 `BSK_HOME`。权限错误或超时应先诊断，避免重复启动。
3. 安装官方 Chrome 扩展并开启**本地连接**。本地连接可用时配对是可选的。需要验证连接身份时，
   在 daemon 已运行后执行 `BSK_AUTO_START=0 bsk daemon pair`，将 private link 粘贴到扩展的配对
   设置，直至显示 Connected · Verified。将配对链接留在本机设置界面。步骤见[官方扩展连接指引](https://github.com/Tencent/BrowserSkill/blob/main/AGENT_INSTALL.md#4-connect-the-browser-extension)。
4. 运行 `BSK_AUTO_START=0 bsk browsers --json` 和 `BSK_AUTO_START=0 bsk doctor`，确认所需的 Chrome
   实例已连接、体检退出成功且无 FAIL。`doctor` 可能同步宿主的 BrowserSkill 文件，由本步骤单独运行。请 WorkBuddy 在新会话里加载 `browser-skill`，用 Agent Window 打开一个
   示例页，读取页面后结束测试会话。这一步验证当前 WorkBuddy 会话可实际调用 BrowserSkill。
5. 使用同一个 Chrome 实例。在 Agent Window 打开美团管家，由员工完成美团登录和验证码。检查页面
   里的账户、品牌、报表权限。

## 4. 安装配套 Skills

回到配套仓库根目录，按[安装与验证](INSTALL.md)运行 `check`、`install`、`verify`。
然后开一个新 WorkBuddy 会话，加载 `smedc-workflows` 和 `smedc-download-meituan-business-data`。
再次运行本地自检修复缺项。按所选任务核对[需要另行安装的配套技能](INSTALL.md#按所选任务补齐依赖)，并在新会话中确认依赖也可加载。

## 5. 第一次下载验收

在新 WorkBuddy 会话发出「按每日美团入库的来源采集阶段，只下载前一营业日的营业数据原件」。
先用原生 SMEDC 工具读取身份、中央配置和权限，再进入美团「自助营业取数」，核对查询条件，
按[网页操作手册](references/browser-skill.md)第 6 节对报表 iframe 触发一次导出。

本次只做本地下载和校验，返回匹配日期、门店和查询范围的原件、绝对路径及验证结果。下载文件
请保存在本地工作区或 `~/Downloads`。定时任务启用、上传和评价发布属于独立动作。自动任务禁用邮件。
