# 企业微信周报投递

自然周驾驶舱支持企业微信单聊和群聊。管理台按业务企业配置，Gmail 和企微可独立启用，均关闭时仅在本机留存。投递责任按冻结轮次的 `wecomDelivery.mode` 分派：省略或 `host` 沿用原宿主本机官方 CLI 投递；`server` 由企业智脑服务端接管。模式随轮次快照冻结，续轮、升级和恢复都按原快照执行，不能用当前设置改写旧轮。

`server` 配置使用 `botId` 指向企业机器人连接、`targets[].chatId` 指向已确认绑定的公共 ID，并带 `effectiveFrom`（周一的报告周起始日）。只有工作流包 1.2.0+、指定安装 launcher 0.34.0+、当前服务 `capability.serverWecom === true`，且冻结窗口不早于 `effectiveFrom` 时才可交接。版本或能力不符时停止企微渠道并提示升级，不回退到本机发送。

## 服务端模式（wecomDelivery.mode=server）

1. 管理员在「管理设置 → 第三方接入」选择业务企业，接入机器人、绑定群聊或单聊并验证。绑定不选择门店。管理员在「自动任务 → 企业全景驾驶舱（自然周）」决定整份报告发给哪些会话。工作流详情的 `serverWecomDiscovery` 返回本企业已绑定且验证可用的候选（`installationId: "server"`），不是本机发现，也不要写入 `wecomDiscovery`。
2. 本模式不需要本机企微 CLI、Secret、官方企微 Skill 或近期会话检查：不调用 `wecom-cli`、`native.prepareWecomBot`、`native.probeWecom`、`native.refreshWecom`，也不创建 `wecom` 动作 intent 或回执。`workflow.py readiness` 传 `wecomMode: "server"`，检查结果不会包含 `wecom_cli`、`wecom_identity`、`wecom_targets`。旧 host 模式仍按原要求检查。
3. 报告生成和 `verify_final` 不变。调用 `native.deliverWeeklyReport(session, {workspaceRoot, reportPath, verifiedArtifactHash, email})`，`email` 仅在开启邮件时提供。最终 HTML 的同一 SHA-256 用于邮件和服务端交接。
4. 适配器先读 `get_workflow_status` 的 `runs[].wecomHandoff`：同摘要接管已存在则复用，不重复上传。只有原轮明确为无摘要的 pending 且仍有权执行，才调用官方 `manage_workflow_run` 的 `handoff_weekly` 分支：`{kind:"handoff_weekly", installationId, runId, assignmentEpoch, controlVersion, artifactHash, filePath}`，`filePath` 是长期留存目录中最终 HTML 的绝对路径。服务端重算摘要、校验本轮绑定、冻结范围与当前权限并建立逐目标预期。
5. 接管返回 `{runId, wecomHandoff}`：`state` 为 `pending|accepted|confirmed|partial|unknown|blocked`，`artifactHash` 是已核验摘要，`parts[]` 逐目标列出 `message`、`attachment` 的状态、原因与 `actionId`。只有摘要与最终 HTML 一致且状态为 accepted、confirmed、partial、unknown 或 blocked，才表示服务端已接管，后续逐部分发送与核对都由服务端负责；宿主不再调用本地企微，也不因宿主退出而失败。
6. 接管响应丢失时，先按原 `runId` 用 `get_workflow_status` 读回 `wecomHandoff`。读回满足上一步条件即已接管，不得重传；确认未接管且原轮仍有效后，才可对同一摘要重试。已有另一摘要的接管要报 `WORKFLOW_VERSION_CONFLICT`，不能覆盖或换文件重传。
7. 接管后按原流程收尾：宿主职责完成且没有其他未解决项时，用 `status:"succeeded"` 的 summary 调用 `closeRun`。服务端可能把本轮读回为 `partial`（等待服务端发送或确认），这不是宿主失败，不要轮询等待或另开同窗口新轮；后续用 `get_workflow_status` 的 `wecomHandoff` 查看交付进度。服务端确认前不满足 `finishedCleanupProof` 的成功门槛时，按原规则保留临时文件。
8. 恢复原轮用 `recoverRun`：已结束但服务端仍交付中的同一窗口轮次返回 `alreadyCompleted:true`、`serverDeliveryPending:true` 和 `wecomHandoff`，不得另开同窗口运行。即使当前配置版本或集成版本已变化，也不要重做已接管的旧轮。仍须核对原轮摘要和独立邮件结果，`alreadyCompleted` 仅阻止重复开轮。

## host 模式：在指定电脑准备机器人

1. 核对 manifest 的 `wecomAdapter` 和中央安装登记。企微最低已验证 CLI 为 1.3.4，launcher 和工作流包的最低版本以 manifest 为准。检查 `wecom-cli --version`，缺失或不兼容时安装 `npm install -g @wecom/cli@1.3.4` 后复查。[官方 CLI 命令和凭证说明](https://github.com/WecomTeam/wecom-cli/blob/f9b28151dc8d42f703db624fc9b26723c3c93fc5/docs/cli-reference.md)
2. 从官方来源安装 `wecomcli-shared`、`wecomcli-message`、`wecomcli-media`，目标为当前用户 `~/.agents/skills`。使用 manifest 的源码提交检查所用文档版本；如本机已有覆盖相同官方身份、消息、媒体文档的 `wecom-unified`，可复用。安装代理检出 manifest 的官方提交后，可用 `npx skills add <已核实的官方检出路径> -g -y --skill wecomcli-shared --skill wecomcli-message --skill wecomcli-media`，随后核对目标路径和三项文档。[官方 Skill 源码](https://github.com/WecomTeam/wecom-cli/tree/f9b28151dc8d42f703db624fc9b26723c3c93fc5/skills)
3. 在此任务已验证、长期保留的 workspace 中，为管理员在本企业选定的每个机器人调用 `native.prepareWecomBot({ workflowId, installationId, workspaceRoot, botId, displayName })`。保留返回的独立 `configurationDirectory`。同一 workspace 的同一机器人会复用目录和授权。新建任务目录或换机时，在该目录重新绑定同一个业务机器人。
4. 调用 `native.probeWecom({ workflowId, installationId, workspaceRoot, botId, targets })`。仅当确实缺少授权或机器人不匹配时，把机器人的**实际配置目录**代入下方命令，请管理员在指定电脑的本机终端执行。仅在 CLI 的交互提示中输入 Bot ID 和 Secret。Secret 留在官方 CLI 的加密配置，聊天、命令参数、配置与回执只传非秘密信息。

   ```sh
   env -u WECOM_CLI_ACCESS_TOKEN WECOM_CLI_CONFIG_DIR='<实际配置目录>' wecom-cli auth init --manual
   ```

5. 复查实际 `auth show --status` 和 `auth show`、只读消息与媒体接口 schema 和当前可发送会话。已赋值 token 的默认配置或 Webhook 不参与该工作流。检查期间发送和上传次数均为零。若当前某个单聊／群聊未出现在候选中，请先在会话里与该机器人互动，再刷新。CLI 列表是机器人的近期可达会话；同名对象结合类型与来源在管理台核对。
6. 指定本机安装完成后，调用 `native.refreshWecom({ workflowId, installationId, workspaceRoot, botId, targets })`。首次发现可省略 `botId/targets` 查看已登记的所有机器人；已有配置时用中央详情的已选机器人和目标。适配器更新并回读原安装的 `record_checks`，只同步 Bot ID、可读名称、稳定会话指纹、类型、发现时间和安装绑定。指纹根据 CLI 返回的实际不透明会话标识计算；仅凭同名会话不能代替选择。确认目标后保存该渠道设置。尚未指定到本机时用 `probeWecom` 保留本机检查结果，待指定或换机接管后再刷新中央候选。

升级复用原安装、任务 ID、定时和原启停状态。准备或更新时先完成渠道依赖检查和版本回读，按中央现有启用渠道选择检查项。新依赖缺失或需要人工授权时，按检查结果补齐，核对后继续；原邮件与去重记录沿用中央历史。判断成功使用真实业务回执，准备检查只标记 `not_run`。

## 调度、失败和接续（host 模式）

报告期、最终 HTML 和配置版本都从冻结轮次取得。执行 `verify_final` 后保存核验结果与准确最终文件的 SHA-256。调用 `native.deliverWeeklyReport(session, {workspaceRoot, reportPath, verifiedArtifactHash, email})`，其中 `email` 仅在开启邮件时提供实际 Gmail MIME payload。文件位于本轮 `runs/` 下的长期留存目录。无渠道时只需完成本机留存；如果调用适配器也只冻结文件。

适配器刷新当前发现，并分别处理每个企微目标的报告期消息与 HTML 附件。每部分使用独立的中央 intent、当前业务配置／租约检查、原生调用与回执。上传使用同一份已核验 HTML 的私有临时副本，保留文件名和 SHA-256；随后使用该次上传返回的媒体引用派发附件。每次发送重新从实际会话列表匹配稳定指纹和类型。名称变化不扩大范围。单个目标不可达、部分失败、Gmail 缺依赖或丢失回执，其他获准部分仍可执行。不要改走未启用渠道。

成功以官方 CLI 的 `success:true` 为准，工作流会在传回中央前保存绑定此动作的最小确认。CLI 明确拒绝或发送前即失败的部分可以在核对当前企微设置仍允许该目标后恢复。媒体上传成功只表示附件已准备。执行结果为未知时，先查原中央动作和本机发送结果。CLI 1.3.4 的发送回包没有消息 ID，聊天查询没有足以自动将消息或附件归属到原动作的 ID；无法核实时保持未知。由管理员基于企微原会话中准确报告期、发送身份、原动作标记和附件进行审计式人工核对，再从原 `resolve_unknown` 入口提交结论。人工确认从未发送后方可恢复；已发部分不重试。移动电脑不会从中央恢复本机丢失的报告，也不会抹除已有动作和未知状态。

适配器逐目标保存本机投递证据，并把任务停用、目标变更、会话不可达及待核对部分写入本轮中央摘要。可以恢复的未完成部分保留原轮，续轮通过 `resume` 沿用原冻结配置和 HTML。关闭部分完成的轮次前先核对管理员已明确放弃或从配置移除的目标。

## 评价新稿与每日入库通知

按[评价与入库的企微通知规则](business-notifications.md)核对范围及交接时机。

发布前按本轮清单分批调用 `native.handoffReview(session, items)`。每条为 `{storeName, syncActionId, recordId, feedbackId, draft}`，storeName 使用标准门店名，只在宿主校验。单条仍可直接传对象。核对返回的 runId 及有序 recordIds 后保存各批证据，在管理台查看企微回执。
