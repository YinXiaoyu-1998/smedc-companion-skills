# 企业微信投递（WorkBuddy）

## 评价新稿与每日入库通知

按[评价与入库的企微通知规则](business-notifications.md)核对范围及交接时机。

通过原生 `manage_workflow_run` 续租，按本轮新稿清单分批调用同工具。首条使用 `{workflowId, operation: {kind:"handoff_review", installationId, runId, assignmentEpoch, controlVersion, syncActionId, recordId, feedbackId, draft}}`。同批其余最多 19 条按原顺序放入 `operation.additionalDrafts` 数组，每条仅含 `{syncActionId, recordId, feedbackId, draft}`，单条交接时省略该数组。确认返回的 workflowId 与 runId 一致并记录每批原始行 ID。不要调用 Codex 的本地适配器。

## 周报投递

自然周驾驶舱支持企业微信单聊和群聊。WorkBuddy 支持 `wecomDelivery.mode=server` 的企业智脑服务端接管；旧 `host` 模式依赖 Codex 原生定时运行入口，在 WorkBuddy 不执行，配置打开该模式时请在企业智脑的「自动任务」页把工作流指定给已验证的 Codex 安装。两种模式随冻结轮次快照，不能互改；Gmail 与企微仍相互独立。

服务端周报从工作流包 1.2.0、launcher 0.34.0 开始支持。新安装按 manifest 核对包版本及最低 launcher 版本。1.2.0 旧轮仍用冻结的模式。须核对服务 `capability.serverWecom === true`，且冻结窗口起始日不早于配置的 `effectiveFrom`（周一）。管理员在「管理设置 → 第三方接入」管理机器人和会话，绑定不选择门店。在「自动任务 → 企业全景驾驶舱（自然周）」选择整份报告的接收会话。工作流详情的 `serverWecomDiscovery`（installationId 为 server）只是候选，不写入本机 wecomDiscovery。此模式不检查本机 wecom_cli、wecom_identity、wecom_targets，不调用 wecom-cli、prepareWecomBot、probeWecom 或 refreshWecom，也不创建 `wecom` 动作。

`verify_final` 后仍由本机保存唯一最终 HTML 和它的 SHA-256。调用原生 `mcp__smedc__manage_workflow_run` 前先读 `get_workflow_status` 的 `runs[].wecomHandoff`：同摘要已接管就复用，不再上传。仅当原轮明确为无摘要的 pending 且仍有权执行时调用以下操作。

`{workflowId, operation: {kind:"handoff_weekly", installationId, runId, assignmentEpoch, controlVersion, artifactHash, filePath}}`

`filePath` 是长期留存目录中最终 HTML 的绝对路径。返回 `{runId, wecomHandoff}`，其中 state 为 pending|accepted|confirmed|partial|unknown|blocked，parts 逐目标列出 message 与 attachment 的状态。只有摘要与最终 HTML 一致且状态为 accepted、confirmed、partial、unknown 或 blocked，才表示服务端已接管，后续逐部分发送与核对由服务端负责；不要调用本地企微。

响应丢失时按原 runId 读回 `wecomHandoff`：满足上一步条件即已接管，不得重传；确认未接管且原轮仍有效才可重试同一摘要。已有不同摘要要报 WORKFLOW_VERSION_CONFLICT。接管后正常关轮；服务端可能显示 partial（等待发送或确认），这不是宿主失败，不轮询等待、不另开同窗口新轮。已结束但服务端仍交付中的轮次，`recoverRun` 返回 alreadyCompleted:true、serverDeliveryPending:true 和 wecomHandoff。

WorkBuddy 的邮件阶段仍按原规则记录 blocked 并本地交付；不要为启用企微而伪造邮件成功。
