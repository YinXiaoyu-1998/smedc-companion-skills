# 安装、准备检查和 Codex

## 官方版本和企业设置

先使用核心技能完成官方安装／安全升级／登录。工作流包最低兼容 launcher 为 manifest 声明的版本；这不是安装批准 pin。核心仍批准较旧版本时，显示“工作流暂不可用，等待官方已验证发布”，不自行装候选版本、npm latest 或改现有 MCP 项。普通 SMEDC 功能继续可用。

工作流包 1.5.0 的指定安装需要 launcher 0.40.0 或更新兼容版。Codex 每日自动追赶需要服务能力 1.4.0 及以上。更新任务时说明将按原授权补齐连续启用期间漏掉的日数据。服务较旧时保留正常执行与原轮恢复，不承诺自动补齐。`wecomDelivery.mode=server` 还要求服务 `capability.serverWecom === true`、已保存配置有周一 `effectiveFrom`，且冻结窗口不早于它。旧 1.1.0 至 1.3.x 冻结轮可在升级到 1.4.0 后按原快照续轮，沿用冻结的企微交付方式。即使旧轮开启了邮件，也不执行邮件任务。原来是 `host` 的仍由宿主发送，1.2.0 已选 `server` 的仍由服务端接管。

## 运行组件归属与预检

SMEDC 基础接入的专属 Node 运行时、批准的 Launcher 版本和启动配置只由官方核心 Skill 安装、核验与管理。配套工作流不复制、固定或自行安装这些版本，也不管理钥匙串。核对基础接入时使用核心 Skill 的只读本地引导预检与配置结果；配套预检不调用安装、联网、登录或凭据检查，也不从项目级、仓库或未核验来源的技能目录执行程序。无法核验已安装核心来源时，报告需由核心 Skill 核验，不自行修复或切换运行程序。

需要工作簿、文档或表格生成的任务仍使用宿主提供的 Node.js（例如宿主依赖发现工具返回的路径）和库构建；禁止调用 SMEDC 专属 Node 代替宿主 Node，也不得把专属 Node 加入 PATH 供任意工作流复用。缺少宿主 Node、工作簿库或其他所选依赖只影响对应任务，其他已获得授权且可独立验证的阶段继续；不得因此重装、升级或回退 SMEDC Launcher。企微 CLI、Python 和浏览器能力同样按所选任务单独核对。

从当前宿主发现七个官方工作流工具。用 `query_enterprise_workflows` 读取配置。首次发现传 `{"query":{"mode":"list"}}`，可在 `query` 内加 `enterpriseKey` 筛选企业、用 `limit` 控制页长。有 `nextCursor` 时，以相同筛选条件将其作为下一页的 `cursor`。读取单个工作流配置传 `{"query":{"mode":"detail","enterpriseKey":"demo","workflowType":"weekly-business-report"}}`，其中标识取自实时目录。查看安装、运行和迁移状态用 `get_workflow_status`。当前包核实本机官方 launcher 不低于 0.40.0 时，为列表和详情的 query 以及状态工具和 record_workflow_action 的 get 请求顶层参数逐页添加 `lecaiAware:true`。旧版本和未核实版本省略该字段，按服务能力 1.2.0 保留原流程。

安装前确认当前批准 launcher 满足 manifest 要求，列表返回与 manifest 匹配的实时服务 `capability` 及官方 `setupUrl`。若报 `WORKFLOW_VERSION_INCOMPATIBLE`，按核心 Skill 更新 launcher 和工作流，并核对服务能力版本后重新检查。管理员在官方“自动任务”页为所选业务企业复用或一次保存任务设置。不要拼组织 URL。普通账号不能登记、运行或借 admin 代理读取数据；每项业务读取仍需对应类别、门店及密级权限。

首次核心安装仅介绍三个选项并报告可选状态。用户选定后，在官方 companion 默认分支的已记录 Git commit 检出源码；读更新后的文件、比较完整子树，不覆盖更新的本地定制。执行 `workflow.py install`，输入由 agent 准备：

- `selected`：manifest 的一至三个准确工作流 ID。
- `sourceSkillsRoot`：已核实来源检出的 `skills` 绝对规范路径；`sourceRevision`：该检出实际 Git commit。
- `destinationRoot`：当前用户规范 `~/.agents/skills` 路径；`recoveryRoot` 可选，必须在发现目录外。

只复制选择闭包及本工作流包，不安装核心或其他 companion。重复且相同内容复用。差异先报告并保留本地改进；完成差异审阅后才通过 `expectedInstalledHashes` 指明批准替换的精确旧哈希。替换保留目录外恢复副本、验证逐文件哈希，宿主加载新内容后才清理恢复副本。普通定时运行不得执行安装或更新。

## 每任务准备检查

读取运行环境真实工具文档。检查结果用 `workflow.py readiness`，`checks` 按 manifest capability 名给出 `status/nextStep`，另给 `checkedAt/workflowType/wecomEnabled` 与 `wecomMode`（`host` 或 `server`）。状态只能是 ready、needs_configuration、needs_login、permission_denied、unsupported、unavailable。未实际检查的能力是 unavailable，不能填 ready。

- configuration：实时兼容服务、已保存精确企业／来源账号／来源集团品牌绑定、门店映射和独立任务选择。未知门店 needs_configuration；不是闭店。
- permissions：用 `get_my_permissions` 核对当前有效 admin，以及任务需要读取的资料类别、门店和密级。每日入库从任务详情核对门店、数据集及来源映射，套餐销售仅在配置已选 `combo_sales` 时采集；店内订单使用 `settled_only`。驾驶舱核对已选门店的营业、菜品、店内订单读取权限。缺少业务设置记 `needs_configuration`，缺少账号访问权限记 `permission_denied`，读回失败记 `unavailable`。运行时每次动作仍经服务端检查。
- meituan_erp / meituan_reviews：先按 [浏览器选择与恢复](browser.md) 选择实际可用的 IAB 或本机 Chrome，再分别检查正确来源账号和真实会话；不搬 Cookie。IAB 不可用时必须检查 Chrome，不能提前停止整轮准备检查。
- download / file_format：每日入库按原技能对已选采集范围作小样本导出，核对筛选、原件完整列、行数及来源身份；驾驶舱检查官方范围下载，并按[驾驶舱取数范围](execution.md#企业全景驾驶舱自然周)核对定时任务的营业、菜品和店内订单读取范围。评价导出是可选采集路径，不支持当天导出或零样本时保留真实 download 状态，另验证 meituan_reviews 的逐页读取；file_format 验证审阅表生成和独立重开。页面打开不是导出验证。sampleStatus 只用 verified、no_sample、not_checked；具体方法（如合成审阅表回读）放 nextStep，无样本不伪称导出成功。准备检查与首次实际运行分开。
- workspace：实际可写的专属本地工作目录、文件权限和精确清理归属；不把家目录或共享 Downloads 当 run 根。
- dependencies：所选技能完整子树、版本／哈希及运行依赖。表格和文档依赖通过宿主提供的 Node.js 与库构建（Codex 经 `load_workspace_dependencies` 获取），不硬编码库路径。菜单下载校验和评价解析需 openpyxl；工作簿复用 artifact-tool 构建器。SMEDC 专属 Node 仅服务核心 Launcher，不得用于工作簿替代宿主 Node。
- host_schedule / host_timezone / host_model：原生独立本地 cron、系统 Asia/Shanghai、实际支持的模型与推理选项；缺失就暂停。迁移保留旧任务模型和推理设置，不擅自降级。
- assignment：中央指定 installationId、epoch 与本机登记一致。到期租约不自动授权另一台机器。
- 自动任务禁用邮件。旧安装的邮箱检查项不补查、不授权，也不作为启用或交付条件。服务返回 `capability.workflowMail=false` 表示禁用，旧版本未返回此字段时同样禁发。

- wecom_cli / wecom_identity / wecom_targets：仅 host 模式的自然周驾驶舱在启用企微或管理员主动准备该渠道时检查。按[企业微信](wecom.md)核对独立机器人授权、官方 CLI／Skill 及已选目标。`wecomDelivery.mode=server` 不检查这些本机能力，调用 `workflow.py readiness` 时传 `wecomMode:"server"`；它只读 workflow 详情的 `serverWecomDiscovery`，不需要本机 CLI、Secret 或近期会话。企微依赖失败不阻塞本地报告。入库和评价的企微通知均由服务端处理，不检查本机企微能力。

通过 `manage_workflow_installation` register / record_checks 保存随机非秘密 installationId、设备别名、包版本和真实检查。新版每日任务登记检查时带回最新安装的 `expectedVersion`，保留其他检查及其原时间。如版本冲突，先重新读回并核对期间发生的检查，不能套用新版本号强行覆盖。`firstRunVerification:not_run`；完成实际运行后才能记录 verified / partial / failed。不要为检查发送测试邮件或发布顾客回复。

## 实际宿主安装

不要写 automation.toml。使用 `native.install(input,journal,save)`，它调用当前工具的 `automation_update` create PAUSED，notificationPolicy=failed_runs_only，然后原生 view 并由精确 ID 读取原生定义核验。只读 TOML 是该宿主工具明确支持的检查方式。

`input` 为 `workflowId/name/prompt/rrule/model/reasoningEffort/timezone/platform/projectId`。本地 projectId 来自 `list_projects`，不得沿用旧机项目 ID。新机也可传 `projectId:null`，但须先实际验证隔离工作目录并传 `workspace/workspaceVerified:true`；prompt 明确该绝对目录。回读必须是 `target.type:projectless`。中央快照 projectRef 的 `projectless` 只是描述，绝不把它传给实际 projectId。若宿主拒绝 projectless，选择现有本地项目或请用户在 Codex 添加目录。

选择模型和推理档位时，以当前宿主的模型列表和原生 cron 接口共同支持的值为准。桌面聊天可选择的 Persistent 档位需由实际 cron 接口支持后才能用于定时任务。更新原任务时保留实际读回的模型和档位；运行模式以当前任务聊天中宿主实际提供的能力为准。

一个工作流一个实际任务。分发包不提供全企业统一的默认运行时间。新安装按这台电脑通常保持开机的时段提出建议，取得用户对具体时间表的确认后再安装；未确认时保持待配置，不创建猜测日程。迁移和更新从原宿主实际读回日程，原样保留 RRULE，并核对预期发生时间；多个非整点时刻须正确保留组合，不扩成额外次数。时间只在 Codex 修改，修改后读回并 record_host；不另建中央调度。

传给 native.install 的提示词提供工作流 ID、enterpriseKey、installationId、锁定包版本／Git commit、安装锁路径和本机专属工作路径。安装器给每日入库、评价处理和企业全景驾驶舱统一加上启动顺序，并读回完整提示词。agent 先核验安装锁和依赖，再调用 native.beginGoal，由该入口使用宿主提供的独立 Goal 生命周期或在当前任务聊天继续。驾驶舱定时任务的展示名使用「企业全景驾驶舱（自然周）」。实际执行及完成后的临时文件清理由锁定版本的 [invocation](invocation.md) 接管。门店、品牌策略和历史记录从工作流配置与回执读取。安装锁保存在专属安装目录，避免引用一次性修复目录；清空运行缓存仍须保留包／依赖锁。

`journal` 在首次创建前经 `save` 原子落盘。未知创建结果留 createPending；按本轮返回 ID 精确恢复，或在用户可见宿主中定位本次创建记录，不能重试制造重复。保存 readback hostSnapshot 到中央 `record_host`。缺项继续保存 PAUSED 任务；准备就绪后按中央配置确认、指定安装／接管、启用状态及宿主原生 update 的顺序激活。实际激活仍需读回，不把 register 当启用。

旧的原始定时 prompt 尚未执行中央租约／控制检查，云端撤销不能停止它们。新电脑预检、中央导入和新任务 PAUSED 安装可先完成；实际启用必须等用户确认的切换窗口，取得旧任务已暂停或旧设备已退役的精确证据。没有旧任务的新企业也须明确确认 no_legacy_tasks。assignment 检查记录此事实，不能仅因为云端没有旧租约就自动启用。

调用 `native.setHostState(input,journal,'enabled',save)` 时，input.handoff 为 kind=legacy_paused/old_device_retired/no_legacy_tasks、acknowledged=true、proofHash 和 confirmedAt；证据来自本轮准确宿主读回／明确退役确认并在私有文件保存。当前中央 assignment/control/installation 也必须允许；函数原生 update 后读回并 record_host。合作式撤销保证只适用于已采用这套协议的新安装，不声称阻止旧原始任务或任意获授权管理员。

## 升级本机定时任务

“升级 SMEDC”包含本机已安装的官方工作流和对应定时任务，覆盖已启用及已暂停的任务。指定工作流升级按指定范围办理。通用升级还要按[已安装配套 Skill 更新流程](https://github.com/YinXiaoyu-1998/smedc-companion-skills/blob/main/README.md#refresh-installed-companions-during-a-general-upgrade)更新本机所有已安装的官方配套 Skill。用户在定时任务聊天中显式提出升级时也走本流程。日常调度继续按既有版本锁执行。

1. **准确盘点。** 分页读取中央工作流和安装，对照本机 journal 与 `native.readHost(taskId)` 核对 `workflowId`、`installationId`、实际 `taskId` 及提示词绑定。journal 丢失时，可凭一致的中央登记与本机读回重建。只更新本机归属明确的现有任务，记录原启停状态、RRULE、名称、模型、推理档位、项目、工作目录、时区和通知设置。其他机器、仅有中央配置的项目及无法验证归属的任务按真实情况报告。
2. **暂停后续触发并完成在途核对。** 在修改共用 launcher、工作流包或任务定义前，通过原生宿主暂停受影响的已启用任务，回读暂停状态。核对未结束轮、租约和未知动作。已切换到按业务配置执行的服务时，用兼容新包和重新登记的安装接续 1.0.0 至 1.0.20 未结束轮。保持原 runId、窗口和动作标记，并先读回原回执。从 1.4.2 或后续兼容版升级到不低于 1.5.0 的同主版本，服务能力 ≥1.4.0 时，可在同一指定安装继续未结束的每日 scheduled 轮。仅从 1.4.1 升到 1.4.2 时，服务能力 1.3.2 及以上、同一指定安装、快照含 lecaiWindow 的未结束每日定时轮也可按原快照恢复。保留原轮目录和运行锁，重新登记安装后刷新就绪项和乐才目录。其他未结束轮遵循原固定包版本。将任务清单和原状态写入非秘密接续记录，宿主重启后按该记录接着做。
3. **原地更新同一任务。** 核心技能验证并接通批准的 launcher 后，按本节前面的安装检查更新已选依赖闭包与安装锁。以原任务实测设置和新包版本／源码 commit／锁路径生成新提示词，核对已移除旧版单轮结束或缺 Goal 即退出的过时步骤，携带已有 `journal.taskId` 调用 `native.install(input,journal,save)`，设置 `update:true`，再回读同一个 ID。此路径使用 `failed_runs_only`。如果用户已自定义通知，使用宿主原生更新保留其当前设置，并执行相同的暂停、持久化更新意图和读回检查。
4. **更新并读回中央登记。** 为原 `installationId` 提交 `register`，填已核实的 launcher／工作流包版本；原任务的实际宿主快照走 `record_host`。重新检查受影响的依赖和就绪项并保存 `record_checks`。版本变化后首次运行状态为 `not_run`，实际执行结果另行登记。当前中央控制与指定安装允许且原任务启用时，使用下文的 `native.activate` 恢复同一任务并回读。不要跳过准备检查直接启用。原任务已暂停时保留暂停。
5. **逐任务验收。** 核对本机任务 ID、提示词版本及原设置、实际加载的安装锁与依赖，以及中央版本和宿主状态。只有这些检查通过才算该任务升级完成。报告已更新和待处理的任务及原因；不为验证升级重跑业务或发送通知。

## 非技术用户的运行组件准备

以上命令／JSON 都由安装代理准备和执行，用户只选择任务、在官方页面登录及审阅准确业务差异，不要求用户写文件、找隐藏目录或手工改命令。基础接入的专属 Node 运行时、批准 Launcher 与配置由核心 Skill 负责，不要求系统全局 Node/npm，也不复制批准版本号。需要工作簿或文档的任务，代理调用真实 load_workspace_dependencies，检查返回的 Python >=3.11、openpyxl 导入、宿主 Node >=22 及 artifact 模块；用返回的解释器路径传给 native 的 pythonExecutable。宿主 Node 与 SMEDC 专属 Node 不混用：工作簿构建只用宿主提供的 Node 和库，禁用专属 Node 代替或加入 PATH；缺少宿主依赖仅阻塞该任务，基础接入和可独立验证的其他阶段继续。

有可用 Python 但缺 openpyxl 时，用户已选择该工作流的安装授权内，可在专属工作目录创建当前用户 venv，再安装所选下载或评价 skill 的 requirements.txt；不做全局 pip、不修改系统 Python 或其他任务环境。优先复用已验证的 bundled 库。复制原版工作簿 MJS 到专属 builder，核对 SHA，node_modules 只链接当前宿主实际返回的只读库目录。缺 Python、artifact 模块或导出／预览能力且没有宿主支持的安装方式时，精确记录 dependencies=unavailable，向用户说明“当前运行组件不可用，任务保持暂停；请启用或更新相应 Codex 组件后继续”，不能假完成，也不让用户手工编辑 JSON。基础 SMEDC 继续可用。

代理先调用 native.prepareWorkspace({path,workflowId,installationId})，得到真实写入探针通过的 workspaceRoot/statePath/runsDirectory/builderDirectory；返回值均为规范物理路径。用户选择的 /tmp 等系统别名或文件夹别名先在此明确解析，随后所有状态、锁、原件与清理仍使用严格规范路径保护，不放宽 saveLocal 的符号链接限制。已有非空无归属目录、共享根目录或其他安装的目录会阻塞，代理应选择专属子目录，不让用户手工修路径。

## 启用与升级后的恢复

首次启用和升级恢复统一调用 `native.activate(input, journal, save)`。input 使用本机安装锁的 packageVersion、当前 workflowType、workflowId、enterpriseKey、installationId 和已核实的 handoff。它先验证明确旧任务暂停／退役（或无旧任务）的证据与实际新宿主 PAUSED 状态，再确认当前指定安装和 control.active 权限、检查必需项、登记 assignment、set_state enabled，最后原生启用和回读。control.active 本身只是运行许可；只有满足新服务的完整就绪／指定／启用条件且选择店内订单的每日任务才切换来源要求。驾驶舱、评价和普通草案不会触发该切换；切换前不得擅自调用 set_state enabled。

必需项的检查时间必须在中央时钟过去 24 小时内。旧记录即使标为 ready 也可能已过期。若收到 `WORKFLOW_READINESS_REFRESH_REQUIRED`，保持本机暂停，按错误的 `capabilities` 和[每任务准备检查](#每任务准备检查)逐项实测。自然周任务的 download 需要实测门店范围内的官方下载，不能用读取配置代替。为同一任务提供异步回调 `input.refreshChecks(capabilities)` 并重试 `native.activate`。回调只返回本次要求的真实检查数组，每项包含 capability、status、checkedAt、nextStep，时间取实际检查时刻，禁止给旧结果改时间。已提供回调时入口直接请求缺项，无需先失败一次。

未通过时按具体缺项处理，不执行正式业务或发送测试通知。复检期间若配置、安装归属或本机任务改变，重新核对最新状态再继续。运行期的 `ensureRunReadiness` 要求中央安装已启用，不能替代首次启用入口。

## 可选乐才来源

[读取乐才门店](lecai.md)使用本工作流包已有脚本，可在设置前单独执行。只在原每日任务明确选用乐才时给 install 输入加 `lecaiEnabled:true`，安装 manifest 的 optionalDependencies.lecai，固定同一提交和完整子树摘要。升级时保留旧安装锁并更新原任务，不加独立日程。不选用时无需乐才登录。启用新版日结和当天恢复前核对工作流包至少 1.4.2、服务能力至少 1.3.2 且 lecai 为真、核心技能批准的 launcher 至少 0.40.0、正式工具中含 import_external_attendance、本机 openpyxl 和完整来源映射。按当前登录的可见范围小样本核验两个日结来源，不固定登录人。readiness 传 lecaiEnabled 和实际 checks.lecai，目录 ready 仅说明本次可读取，宿主导出能力另外核验，旧任务美团准备状态独立保留。
