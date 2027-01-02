# 定时运行入口

定时提示词保存工作流绑定、固定包版本／源码修订、安装锁路径和专属 workspaceRoot，并授权原生 Goal 生命周期。手动执行按用户明确授权的工作流和范围开始，只有用户明确要求独立 Goal 时才授权该生命周期。

一次调度触发对应一个任务聊天。旧版 Goal 使用宿主的 `get_goal/create_goal/update_goal` 或 `goals__` 前缀工具。在支持 Persistent 的 Codex 桌面模型上，用户输入 `/goal` 或 `/persistent` 可在当前对话启动 Persistent，工作在同一轮接续。以宿主显示的模式为准。[Codex 长任务文档](https://learn.chatgpt.com/docs/long-running-work)

每次开业务轮前对照中央状态检查准备项有效期。续跑同一业务轮时保留中央 runId、冻结窗口、动作身份、本地锁及执行队列，重新核对身份、控制、指定安装和浏览器来源，复用仍适用的检查。首次触发、换机或更新时实际完成准备检查。

## 启动和恢复

1. 核验安装锁和所选依赖，按 [runtime](runtime.md) 加载 native adapter。定时任务或已明确授权创建独立 Goal 的手动任务先调用 `native.beginGoal({ workflowId, goalRequested: true })`。返回 `mode: "goal"` 时复用或创建当前工作流的独立 Goal。宿主完全没有独立 Goal 工具时返回 `mode: "current_chat"`，直接在当前聊天按下列步骤执行。当前已由宿主启动 Persistent 的手动任务，以及普通手动任务，按用户授权直接执行。所有路径共用中央回执、本地原子检查点和恢复流程；中断后由当前宿主或用户在同一任务上下文接续。独立 Goal 的冲突、暂停、工具拒绝等错误保留并处理，新增调度须另有授权。
2. 读取当前身份、配置、指定安装及当前权限。state.json 是本地缓存；缺失时用已核验安装锁、prompt 绑定和中央 installation/hostSnapshot 重建，先核对实际任务 ID、日程、模型和目录归属，不导入旧机路径。迁移回执和 unknown 动作仍从中央恢复；清空本地记录不等于清空业务历史。
3. Codex 每日定时和用户明确要求立即运行同一定时任务时执行[每日定时逐轮追赶](#每日定时逐轮追赶)。其他任务调用 `native.recoverRun(input)`，先查中央未结束轮或已完成窗口，再决定是否开新轮。新轮由 `native.openRun` 在 `start` 前检查中央必需项。若返回 `WORKFLOW_READINESS_REFRESH_REQUIRED`，按错误的 `capabilities` 清单和 [安装检查定义](installation.md) 实做每一项，持久保存实际结果，再传 `input.refreshChecks = async (capabilities) => /* 读取这些项目的真实检查结果数组 */` 重试。检查记录按 `capability/status/checkedAt/nextStep` 保存，时间取实际验证时刻。适配器合并仍可复用的记录、登记 `record_checks` 并核对响应，再发送 `start`；失败或未验证项目保留准确缺项，不刷新旧结果的时间。用户指定日期的手动美团历史补跑先对同一绑定调用 `native.ensureRunReadiness(input)`，再走 `prepare_backfill`，开轮仍会复核。传旧 state 的 resume 时会交叉核对中央归属，发现冲突先协调。保存返回的完整 session 和 snapshot，再按原规则持锁。
4. 本地动作记录缺失时，先调用 `native.recoverActions(session, savePage)`。savePage 将每页保存到本轮专属 recovery-actions/page-N.json；helper 按中央 runActionRefs 分页发现全部状态的动作 ID，再用现有 get 读取完整最小回执，拒绝跨轮结果和缺页，仅返回计数摘要。用新包接续切换前的旧轮时，即使本机有缓存，也先核对原回执及动作标记。旧服务缺少该索引时明确停止依赖历史的写入，保留原轮，不把缺能力当成零历史。另按原流程核对全工作流的未知动作。已确认的动作复用回执，旧邮件只核对中央历史，其余 unknown/intent 先核对原 provider/job；恢复回执不会恢复已丢失的原件或报告，也不伪造采集覆盖。
5. 从返回 session 生成本轮执行队列。`workflow.py execution-plan --input INPUT --output PLAN` 的 INPUT 是 `{run: session, progress: savedProgress}`；首次省略 progress。有 lecaiWindow 时按[同轮乐才规则](execution.md#每日任务中的乐才考勤)另传 attendanceActions、[新近读回](lecai.md)的 lecaiReady 与 lecaiDiscovery，以及可用的 attendanceManifest。每日菜单任务另传 `status`，取 `native.status({workflowId,runId})` 实际读回，按[菜单来源与每周检查](execution.md#菜单来源与每周检查)逐项处理。队列按冻结配置生成各数据集的独立入库阶段、每个评价来源身份和驾驶舱阶段。准备样本不会自动完成 collect。当前 `next` 是可执行的待办；某类来源阻塞时其他独立类／来源仍能出现。用已恢复回执及各业务技能的完整性检查重建可证明的阶段，证据不足的来源范围仍需重新只读采集；不因进度文件缺失重放已确认或未知的写入。

每日当前窗口已有中央指定的已结束轮，或驾驶舱当前窗口已有同配置和集成版本的最近成功轮时，recoverRun 返回 `alreadyCompleted:true` 及原轮元数据，不新建运行或授予写入绑定。读取原轮回执核验后交付去重结果，保留当前包尚未实际执行新业务周期的验证区别；不借旧成功轮登记新包首次业务执行。评价同窗仍可能出现新评价，继续开启本次采集。用户明确授权、带 prepare_backfill 确认的补跑也不被此去重分支跳过。

若原轮尚未结束，恢复的 session 带回已接管的 `wecomHandoff` 和 `weeklyArtifactHash`。只核对原件、企微交接和本机留存，不重新生成或重复提交。当前窗口已结束且有有效服务端接管回执的轮次，即使配置版本发生变化也不重开。仍在投递或待核对时返回 `alreadyCompleted:true`、`serverDeliveryPending:true` 与 `wecomHandoff`，不再另开同窗口运行。服务端确认后状态才会变成 `succeeded`；宿主不要为等待确认而轮询或重做已交接的报告。

## 每日定时逐轮追赶

每次触发只用一个任务聊天。宿主提供独立 Goal 时各日共用它。每个营业日独立开轮和收尾。用户明确授权的手动补跑、周刷新和[当天只补乐才](#当天只补乐才)仍走各自的入口。

1. 核对当天实际指定任务、官方绑定、原锁与归属。工作流包需 ≥1.5.0，实测 launcher 需 ≥0.40.0。用 `native.nextDailyRun(input, batch)` 取一步。input 传原有 workflowId、enterpriseKey、workflowType、installationId、packageVersion 及必要的 refreshChecks。首次省略 batch，接续时从本次触发的检查点读回。每步都把完整返回（含 batch、session、done、deferredDates 及跨日信息）原子保存到本次触发的专属路径，不能只存在宿主内存。不要带入已结束轮的 resume、手动 backfill 或乐才重试参数。
2. 适配器每步先查中央完整历史，有未结束的定时轮就恢复其原 runId、窗口和快照。服务能力 ≥1.4.0 时允许同一绑定的 1.4.2 及后续兼容定时轮升级续跑。随后按最新 `get_workflow_status` 首页的 `dailyCatchUp.dates` 从早到晚处理历史日期，通常最后处理 `expectedWindow` 的昨日。若 `prioritizeTarget:true`，先处理昨日，再继续核对历史缺口。服务未给计划或版本不足只按原逻辑处理原轮及昨日，不从本地历史推算缺日。已尝试日期本次不再新开，跨上海午夜只收完原轮。单列 `deferredDates` 的未决范围。日期同时列在 dates 时，仍按冻结的 remaining 处理同日其他范围。
3. 所有日期的执行结果与缺口分开交付。`done:true` 仅表示本批结束，`windowChanged:true` 表示跨上海午夜，只收完原轮。列出 `remainingDates`、未决与未成功日期，交下一次触发重新核对。自动范围以中央确认的连续授权、启用日期和最近 90 天的保留期为限。未覆盖的更早历史需明确授权。乐才按正常七日滚动复查，滑出七日的缺口单列。否则先看 session。若 `alreadyCompleted:true`，核对并复用原回执，直接带返回的 batch 取下一步。昨日已有 `targetRunId` 时，即使本地 batch 丢失也按原 status 和 summary 报告，失败、部分完成或未知都不能当成成功或重开。其余轮次使用本轮独立目录、原有锁路径和 `workflow.py lock` 的 acquire，先按启动步骤 4 核对原动作。跨浏览器对话轮次继续当前 session，需恢复租约时带原 batch 和本轮 resume。仅在当前轮结束并释放本机锁后才切换日期。
4. 生成队列前按 session 选择恢复方式。
   - 仅当中央恢复返回 `session.yieldDaily === true`，确认已原子保存 session 和动作回执，直接调用 `native.deferStalledDaily(session)`。它核对原 Job、登记可验证的终态，保留未决 actionId、有效观测和本机文件，以 needs_attention 收尾。禁止继续派发旧动作或重新采集。读回 finishedAt 后按步骤 5 保存结果并释放本机锁。
   - 若有 `session.zeroConflicts`，先留存完整中央摘要和冲突清单，直接走步骤 5，传入 session.summary。若有 `session.attendanceRetry`，按[当天只补乐才](#当天只补乐才)仅恢复考勤队列，保留原 observations。适配器会核对冻结来源轮，旧快照也须核对同窗延期摘要、原回执及当前轮仅有考勤动作。不得因缺失本地状态而重采美团。
   - 其余轮次按启动步骤 5 生成执行队列。逐项核实原 Job 与动作，执行其余独立范围。单日来源失败、文件不全、零条冲突或结果未知时，保留原件和实际观测。已核实成功和有证据的零条照实登记。其余用准确的 incomplete、unreadable 或 no_source，不补造零值。未决动作列明原 actionId 和下一步。查不到可信终态时保留 intent／unknown，不能换键重发。失败和未知按实际结果选 failed、partial、needs_attention 或 unknown，使用 `phase:"finished"`、`cleanup:"retained"` 及非空 unresolved，不能以队列尚有阻塞为由遗留整轮。只剩乐才延期时使用下文的 partialSummary 和原 observations。
5. 持久保存真实完整摘要，调用 `native.finishDailyRun(session, summary)`。它先核对原轮、动作回执和未决上传，再提交并读回。中央明确拒绝成功且提示 `WORKFLOW_ACTION_UNKNOWN` 时，适配器核对原轮后以待核结果收尾，继续保留未完成范围。零条冲突按[菜单规则](execution.md#菜单来源与每周检查)保留已有分区和冲突证据，以待核对关轮。已用 deferStalledDaily 收尾的轮次跳过 finishDailyRun。完成后保存返回的实际状态、摘要和 finishedAt，按[收尾](#收尾与下一轮)登记首轮验证、清理或保留文件、用原 runId 释放锁，带同一 batch 回到第 1 步。失败日期也必须完成这一步。不要每结束一个日期就完成 Goal。
6. 暂停、收权、安装或绑定变化、丢失租约、锁归属不明、中央不可用时停止新增操作。开轮、关轮响应不明先查中央原 runId，不能证明已结束时保留原锁和检查点。没有可信回执不继续下一日。中央确认已关轮但本机中断，按下文原锁恢复流程完成收尾，不重发 finish。

## 执行队列和证据

执行 `next.stage` 对应的 [业务定义](execution.md)，采用该条 `scope` 中的完整范围。每阶段成功后保存实际核验输出，再原子更新 progress：

```json
{
  "runId": "central-run-id",
  "bindingHash": "execution-plan-returned-hash",
  "completed": {
    "task-id": {
      "scopeHash": "task-returned-scope-hash",
      "evidence": [{"path": "/absolute/run/proof.json", "sha256": "actual-file-sha256"}]
    }
  },
  "blocked": {}
}
```

证据必须覆盖该条完整 scope：每日按精确门店／日期保存筛选、全部原件及发布／零条对账；评价 collect 按来源身份保存筛选、页码、总数及去重 ID；驾驶舱保留完整性与经营建议检查。索引引用保留的核验输出／回执文件，不直接引用稍后会清理的原件。只有样本或部分门店时仍保留待办。阻塞写 `blocked[taskId]` 的准确原因；条件恢复后移除该项并重试原任务。每次更新后重新运行 execution-plan，文件缺失／哈希变化、跨轮进度和跳过前置步骤均会拒绝。

队列是本地进度索引，不是外部成功证明。上传、同步和发布仍须原生 claim/check、真实回执和完整读回；host 模式企微周报沿用 `wecom` 动作，服务端模式企微周报以 `wecomHandoff` 读回为据。通知启用但无合格新稿时保存该轮新稿筛选结果。旧 `notify_new_drafts` 进度只作历史记录，不生成任务，也不能用作企微交接证据。旧邮件意图或结果未知时仅核对中央历史，保留原证据。禁用发布不会跳过身份、审阅表和同步的前置步骤。周报 delivery 阶段按[企业微信投递](wecom.md)留存证据，企微逐目标记录消息和附件。任一开启渠道未完成时继续保留本机最终 HTML 和可恢复的剩余范围，依据原动作记录判断部分完成、失败或待核对。

## 对话轮次与浏览器资源

临时浏览器标签通常在对话轮次结束时关闭。尚有来源工作或等待中的导出时，先持久化当前筛选、导出任务及下一步，再对本轮确需接续的标签调用宿主文档支持的 `tab.markHandoff()`。这个标记只保留浏览器资源，不表示任何业务已完成。正式收尾时正常清理临时标签。

续轮先读取当前浏览器文档／清单，以实际存活标签恢复；标签已不存在时，在同一选定浏览器重新打开已核验入口并恢复筛选。REPL 中的函数、闭包及定位器不是持久检查点，环境重置后重新定义；不要从保存的 JSON 恢复旧对象。租约过期时先 resume 原轮，再继续来源调用。浏览器明确不可用时按 browser.md 回退 Chrome，不反复排查 IAB。

## 当天只补乐才

仅在用户明确要求、指定的 Codex 宿主已原地升级工作流包至 1.4.1 或更新兼容版、服务返回 `lecai:true` 和能力 1.3.1 以上时使用。原轮必须是同一上海执行日、同一安装和同一配置的最近一次定时轮，已经以 `[attendance:not_closed]` 或 `[attendance:file]` 为唯一缺口结束（后者要求工作流 1.4.2 和服务能力 1.3.2 以上），所有原动作均已确认且没有认领过乐才写入。普通定时提示词不携带恢复参数。

1. 核对原任务安装锁、原轮释放及当前租约，按中央 `expectedWindow` 传昨日单日 `input.window`。调用 `native.recoverRun({...input, retryAttendanceRunId: 原轮ID})`。这是本地适配器选项，不能写进中央操作。不要传 backfill，不重开已结束的 runId，不新建定时任务。
2. 保存返回的新 session 和新 runId，使用本轮独立目录、锁和进度。若开轮结果未知先查中央未完成轮，核实确为本次开出的新轮，传 `resume: {runId: 新轮ID}` 和同一 retryAttendanceRunId 接续。不得覆盖其他未完成轮，也不得把旧轮的延期清单带入新轮。
3. 仅在返回 `session.attendanceRetry` 时使用此路径。按[同轮乐才规则](execution.md#每日任务中的乐才考勤)重新获取乐才目录并回读，带完整 session 生成 execution-plan。队列只应有 attendance/ 任务。七天窗口与各门店生效区间取交集，逐店逐日核对处理结果。任何美团任务、配置漂移或范围变化均停止并核对。
4. 进度摘要和关轮原样传入 `observations: session.attendanceRetry.observations`，只更新本轮状态和待核项。美团不重新采集或写入，不再次通知企微。核对本轮新回执和 finishedAt，按原流程释放锁。若开轮前已跨上海自然日则不能复用旧窗口，由正常滚动轮覆盖仍在范围内的日期，单列已过期日期。

## 收尾与下一轮

`readyToSummarize=true` 只表示已保存本轮全部阶段证据。再核对中央动作及各业务技能的完成门槛，每日定时调用 finishDailyRun，其他任务调用 closeRun，读回 finishedAt/summary；随后登记真实 firstRunVerification，按 [临时文件清理](runtime.md#临时文件清理) 完成本地收尾，再释放本轮锁。清理受阻时保存待清理清单和原因，交付中央业务结果与清理状态。遇到无法继续的真实阻塞，保存原轮证据和剩余队列。

本次目标范围内各轮均已核对、收尾和交付后，独立 Goal 通过 `native.completeGoal({ workflowId, goalRequested: true })` 核对当前 Goal 归属并设置 `complete`。仍需执行或核对的事项继续保留。阻塞或暂停时遵循宿主 `update_goal` 的条件，恢复由用户或宿主控制。当前聊天路径直接交付实际结果和接续位置，Persistent 的继续或结束由宿主管理。宿主中断后先读回中央和本地保存的状态。

文件错误先按[原件复核步骤](execution.md#每日任务中的乐才考勤)处理。缺列需重导时只按下载技能的授权和防重条件办理。确认原件可恢复后，表头、合计、条数等确定性错误可按计划延期。缺文件、损坏、传输中、结果未知不适用。保留每个 fileGap 的本机原因、范围与原件。下一轮比对日期，单列滑出七天窗口仍未处理的店日，不能擅自扩大范围。

每日任务已核完其他来源、只剩明确未收档、归属、日结覆盖或确定性文件校验待核的店日、关联组和待清理文件时，计划会给出 `readyForPartial:true`，此时 `readyToSummarize` 仍为 false。先重新读完中央动作，确认没有其他失败、待核或结果未知。保留本轮美团 observations，每日定时用 `native.finishDailyRun(session, {...plan.partialSummary, observations})`，当天只补乐才用原 closeRun。不要更改返回的未决原因、partial 或 retained，不填不存在的 actionId。适配器核对已结束的同一轮与完整摘要。读回失败时保留本地锁，按原 runId 查回执，禁止重放 finish。

确认 finishedAt、partial、未决项和原安装一致后，保存摘要和待清理清单，登记实际首轮验证结果。保留原件及规范文件，不运行成功清理。用原 runId 和原锁路径执行 `workflow.py lock` 的 release，结束此轮。若关轮后本机中断仍有旧锁，启动下一轮前用锁中原 workflowId、runId 核对旧轮，确认原安装、本地持有者及已结束回执一致后，按原轮收尾并释放旧锁。没有证明时保留原锁。相同窗口恢复时复用已结束的部分结果。下一次正常定时触发按新冻结窗口复查仍在范围内的延期店日，不把上一轮的清单、完成记录或动作带入新轮。若有其他阻塞，沿用该阻塞原有的核对流程，不能套用收档延期。

后续自动触发仍使用原任务 ID／时间表。真实首轮成功和去重空跑分别记录；已交接的驾驶舱或评价新稿不为验收再发一次。普通运行不更新包，显式更新前先核对旧轮固定版本并保留所需依赖。
