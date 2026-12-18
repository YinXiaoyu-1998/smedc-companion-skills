# 安装与验证 WorkBuddy 配套 Skills

从同一份配套 Skills 源码仓库运行以下命令。员工上手顺序见[上手指南](GETTING_STARTED.md)。

```bash
python3 workbuddy/bsk/build.py check
python3 workbuddy/bsk/build.py install --root ~/.workbuddy/skills
python3 workbuddy/bsk/build.py verify --root ~/.workbuddy/skills
```

`check` 核对仓库中的生成文件。修改上游 Skill 或适配规则后，运行
`python3 workbuddy/bsk/build.py build` 更新生成文件，再审阅变更。

`install` 会预先检查整批写入路径，要求安装目标位于 WorkBuddy 发现根，拒绝 Codex 发现目录、
源码仓库、Home 目录及写入目标上的符号链接。它逐个替换发行包内的文件，最后更新各 Skill 的入口，
保留额外的本地文件。已有同名 Skill 会升级到本次发行内容。
`verify` 通过与安装共用的清单核对每个发行文件与当前源码的内容。失败时修复显示的路径并重跑安装。

安装器以 `skills/<id>/` 的完整目录为底本，再叠加 `bsk/generated/<id>/` 中同路径的说明，并附上本手册和运行辅助脚本。单独复制生成目录会遗漏底本中的引用、脚本和依赖声明。

```mermaid
flowchart LR
    S["skills/ 中的完整技能"] --> P["安装到 WorkBuddy 发现目录"]
    O["bsk/generated/ 中的宿主说明"] --> P
    A["workbuddy/ 手册与辅助脚本"] --> P
    P --> V["verify 核对安装文件"]
```

每个安装副本自带说明、运行脚本、iframe 导出脚本和文件清单。可直接从任一已安装的 Skill
目录运行 `python3 workbuddy/scripts/preflight.py`，只读检查可用文件、核心 Skill 本地引导、
CLI、daemon、扩展连接等本机依赖。该检查不安装、不联网、不读取凭据；基础接入使用核心 Skill
管理的专属 Node 运行时与批准配置，不需要全局 Node/npm。需要工作簿的任务仍使用宿主提供的
Node.js 和库，不得调用专属 Node 代替。源码仓库中的同一命令会额外验证生成文件。SMEDC 身份、
WorkBuddy 首次信任和实际工具调用按上手指南核实。

升级后，开一个新 WorkBuddy 会话重新加载 Skills。在 Windows PowerShell 中使用本机的
`python` 命令和 WorkBuddy 发现目录绝对路径。

## 按所选任务补齐依赖

菜单相关的五个入口均包含原件校验器，按各目录 requirements.txt 检查 Python 3.11+ 与 openpyxl。Windows 环境另验证 `ZoneInfo("Asia/Shanghai")` 可用。每日任务沿用一个宿主计划；升级安装不启用新数据源。

安装器处理十一项美团导出、`reply-meituan-reviews` 和 `smedc-workflows`。下列独立技能按已选择的任务，从同一来源提交的 `skills/<id>/` 完整复制到同一 WorkBuddy 发现目录下的 `<id>/`。首次安装使用尚不存在的目标目录。更新已有副本时，先保留本地定制和发现目录外的恢复副本，再完整替换，核对宿主加载路径。

| 所选任务 | 另行安装的同仓依赖 | 安装后核对 |
| --- | --- | --- |
| 评价处理 | `review-responder` | `reply-meituan-reviews` 的相邻目录可读取定制版 `review-responder/references/playbook.md` |
| 每周企业全景驾驶舱 | `smedc-business-analysis` | 新会话能加载报告 Skill 并找到 `scripts/run_weekly_report.py` |
| 每日美团入库 | `smedc-delivery-ledger` | 新会话能加载收货单上传与台账核对指引 |

`verify` 检查安装器清单内的文件。按上手指南另外核对官方核心 Skill、BrowserSkill 连接及所选业务依赖。
