# 安装与验证 WorkBuddy 配套 Skills

从同一份配套 Skills 源码仓库运行命令。只做菜单分析可直接使用下面的按需安装。网页采集与自动任务另见[上手指南](GETTING_STARTED.md)。

## 本地菜单分析

先核对 WorkBuddy 实际使用的技能发现目录和已安装的同名副本。下例为只需 SKU 精简报告的安装和校验，会同时提供菜单分析数据准备。其他报告按表替换 ID。只需要 Excel 时选择数据准备。多个报告可重复传 `--menu`，校验时提供相同选项。

```sh
python3 workbuddy/bsk/build.py install --menu smedc-menu-sku-slimming --root ~/.workbuddy/skills
python3 workbuddy/bsk/build.py verify --menu smedc-menu-sku-slimming --root ~/.workbuddy/skills
```

| 菜单任务 | `--menu` 的参数 |
| --- | --- |
| 菜单分析数据准备 | `smedc-restaurant-pos-cleaning` |
| 菜单盈利结构诊断 | `smedc-menu-profit-diagnosis-sop` |
| 一帅九将产品结构设计 | `smedc-yishuai-jiujiang-design` |
| 菜单 SKU 精简 | `smedc-menu-sku-slimming` |
| 菜单季度上新 | `smedc-menu-quarterly-refresh` |

本地菜单入口沿用完整上游目录，不加载网页采集适配说明。安装器复用内容相同的依赖，遇同名不同内容、来源文件缺失或路径链接会在写入前停止。先保留本地定制与发现目录外的恢复副本，在空的私有暂存目录分别安装和校验，再按已授权的更新流程完整替换。勿把新旧脚本混在一个目录中。

1. 按数据准备技能说明确认宿主 Python 3.11+ 及表格依赖。使用指定本地附件时无需连接浏览器。读取企业智脑（SMEDC）先按[上手指南](GETTING_STARTED.md)核实官方核心、已发布的兼容客户端、账号和门店授权。不要自行添加客户端版本或把未获授权的资料加入分析。
2. 安装后开新会话，确认 `smedc-restaurant-pos-cleaning` 和所选报告的 ID、来源目录和实际加载路径。让宿主按已加载的准备技能运行 `python3 scripts/prepare.py --config CONFIG.json --output NEW_DIR`。只整理数据时追加 `--excel`。配置、输出与回答文件放在安装目录外，用绝对路径传入。
3. 在所选报告的技能目录运行 `python3 scripts/build_report.py --facts NEW_DIR/facts.json --output REPORT.html`。按需加 `--answers ANSWERS.json`。重用本轮事实前复查范围、权限与版本。缺少会改变结论的条件时集中询问，未回答的部分保留待核。交付所选单文件 HTML，不自动发信、设置日程或修改菜单。
4. 用本地合成资料核对桌数、营业额和输出路径，断网打开文件并检查打印。安装校验只证明磁盘文件匹配，宿主实际发现和业务读取需要另行核实。

## 网页采集与自动任务

以下默认命令只处理原有网页采集和自动任务包。按需安装的本地菜单分析使用上面的 `--menu` 方式核对。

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

菜单相关的五个美团下载入口均包含原件校验器，按各目录 requirements.txt 检查 Python 3.11+ 与 openpyxl。Windows 环境另验证 `ZoneInfo("Asia/Shanghai")` 可用。每日任务沿用一个宿主计划；升级安装不启用新数据源。

安装器处理十一项美团导出、`smedc-reply-meituan-reviews` 和 `smedc-workflows`。下列独立技能按已选择的任务，从同一来源提交的 `skills/<id>/` 完整复制到同一 WorkBuddy 发现目录下的 `<id>/`。首次安装使用尚不存在的目标目录。更新已有副本时，先保留本地定制和发现目录外的恢复副本，再完整替换，核对宿主加载路径。

| 所选任务 | 另行安装的同仓依赖 | 安装后核对 |
| --- | --- | --- |
| 评价处理 | `smedc-review-responder` | `smedc-reply-meituan-reviews` 的相邻目录可读取定制版 `smedc-review-responder/references/playbook.md` |
| 每周企业全景驾驶舱 | `smedc-business-analysis` | 新会话能加载报告 Skill 并找到 `scripts/run_weekly_report.py` |
| 每日美团入库 | `smedc-delivery-ledger` | 新会话能加载收货单上传与台账核对指引 |

`verify` 检查安装器清单内的文件。按上手指南另外核对官方核心 Skill、BrowserSkill 连接及所选业务依赖。
