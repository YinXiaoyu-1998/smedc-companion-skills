> **WorkBuddy 宿主优先级（browser-skill profile）**：本文件涉及浏览器选择、登录态、
> 下载等待、宿主工具与定时任务的段落，一律以 `workbuddy/references/browser-skill.md`、`workbuddy/HOST_MAP.md`、
> `workbuddy/WORKFLOWS.md` 以及 SKILL.md 顶部的优先级章节为准。业务筛选、原件校验、
> 证据与清理门槛不变。此文件由 `workbuddy/bsk/build.py` 生成，请勿手工编辑。

# 读取与核验

日结要求文本工号、姓名、部门完整路径（表头可为「部门」）、考勤日期、班次时间、有效打卡数据、实际出勤时长（小时）。定时日结还必须选择「考勤部门」，可取得时加班次、公休、排班工时、应出勤时长、当日最终考勤结果、锁定状态、员工考勤确认、用工类型。独立下载可核验旧表。小时借调使用所在部门、借调部门和借调时段，核对考勤部门及普通日结是否重复包含借调。有考勤部门时必须与核实的借调店一致，字段为空时采用已核实的借调部门。涉及借调时，每条非零记录的核定秒数都须与本条成对有效打卡总秒数相等，避免普通日结已包含借调。无法对平、未知格式、重叠或不能证明实际工作店时暂停相关店日，不能重复加班段。不可根据部门名推断标准部门。

使用完整年份日期。时间单元格可含 `10:00-12:00 | 17:00-19:00`、`21:00-02:00` 和 `11:30:01- | -18:30:02`。缺端点保持空值。不能将空白时长、明确零和无结果混用。日结实际工时不依靠两次卡点相减生成。

同批提供部门与日结时，清单 departmentChecks 逐个路径、日期输出 matched、difference 或 unverified。部门对账按序号、部门、日出勤项、逐个完整日期、合计读取。在私有目录的 `department.json` 按路径、项目、日期核对同范围「实际出勤时长」，对比日结清单各店日 `actualSeconds / 3600`。店本级直属与子部门分别核对，带汇总标识的行单列，不能同时累加父级汇总和明细。路径层级或项目口径不清时不报相符。班段数不能当人数。

### 标准选列与触发前校验

定时日结需要清空默认勾选，只选择以下字段和页面可见的补充字段。标准字段包括工号、姓名、部门、考勤日期、考勤部门、班次时间、有效打卡数据、实际出勤时长_小时、应出勤时长_小时、排班工时、当日最终考勤结果、状态、员工考勤确认、班次。页面可见时还必须选择用工类型、公休、收档状态、锁定状态。小时借调按所在部门、借调部门、考勤部门、借调时段替代部门与班次时间，其余同标准清单。

选列后把页面勾选与可见列回读为 JSON：`{"kind":"daily","selected":[...],"visible":[...]}`，在私有目录运行 `python3 scripts/collect.py columns COLUMNS_JSON PRIVATE_DIR`。不勾选无关列，允许系统自带的序号。退出 0 表示齐备，1 表示 `missing` 有缺列，2 表示回读无效。新定时日结的 `preflight`/`reserve` 输入顶层必须带同一 `columns` 回读；`preflight` 有则校验，`reserve` 在返回 `trigger` 前强制校验并把选列写入 `.request` 审计。旧 `.request` 没有选列字段时，`recover` 仍按原规则恢复一次，不要求补选列。

日结/借调表头归一后允许重名列（如职位），也允许核心别名归一后同名。无关同名列的值全部保留在本机分片比对中。核心同名列逐行必须类型和值都相同才合并，任何一行冲突即拒收为 `header_conflict`，不静默覆盖。合并审计写入清单 `originals[].duplicateHeaders`（name、count、原始表头），并进入分片事实比较，确保跨分片只合并事实与审计一致的记录。

## 本地命令

在技能目录调用，输入与产物均放在工作流本轮或独立下载的新私有目录（仅当前用户可读写）。每个分片的 `query.json` 形如下。字段由代理从服务读回及本机页面取得，用户无需填写。编码与路径按相同顺序一一对应，旧配置没有编码则按完整路径核对，不比较历史 accountRef。日期为示意，`rowCount` 取网页全量总数，不含合计。

```json
{
  "scope": {
    "companyRef": "lc-01", "companyName": "集团",
    "window": {"startDate": "2026-12-28", "endDate": "2027-01-03"},
    "stores": [{"storeId": "11111111-1111-4111-8111-111111111111", "storeName": "甲店", "paths": ["集团/甲店"], "orgCodes": ["001"], "fromDay": "2026-12-28"}]
  },
  "kind": "daily",
  "requestedAt": "2027-01-04T08:00:00+08:00",
  "before": {
    "companyRef": "lc-01", "companyName": "集团",
    "window": {"startDate": "2026-12-28", "endDate": "2027-01-03"},
    "paths": ["集团/甲店"], "orgCodes": ["001"], "rowCount": 21
  }
}
```

### 预检后登记导出

定时日结在上面的输入中增加 `"workflow":true`。每次读取网页全量筛选后，先运行 `python3 scripts/collect.py preflight QUERY_JSON PRIVATE_DIR`。预检不登记、不触发下载。根据 action 继续。

- `reserve` 表示可按原查询登记。页面没有收档字段时省略 `closed` 和 `closures`。保留真实的锁定与员工确认值，未锁定、待确认的普通日结仍可采用来源的核定工时。页面明确提供收档字段时，整段已收档记录 `closed:true`。页面区分各节点各日时，按完整路径在 before、after 分别记录 `closures`，每项只写一次，覆盖本次查询的每个根路径和每一天。凡明确存在收档字段的店日，使用前后均明确已收档且原件没有未收档标记的记录。借调表仍要覆盖全部相关店日，防止遗漏借入或借出一侧。
- `split` 表示先别导出。对每个 queries 项按给定 paths、orgCodes 和 window 重新筛选，只查询并记录真实返回的条数与收档信息，分别再做预检。若 03:45 七天合查只有整段未收档标志，先单查前六天，再查昨天。前六天已收档就只登记这六天的合并范围。仍不确定的区间继续拆到单日，再按节点二分。漏项与未知同样拆查，不能从整段 false 推断哪天已收档。各次查询仍限本轮待办，不得通过拆分重导已登记范围。
- `defer` 表示单一节点单日明确未收档或已提供的收档证据不能相互核验。保留两次真实回读，在 reports 记录 `{kind:"daily",before,after,deferred:true}`，不登记、不导出、不附文件。不得以此认定零条。若已经触发合并导出，只核对原请求和文件，不拆分重导。

### 登记和核验

- `python3 scripts/collect.py reserve QUERY_JSON PRIVATE_DIR` 按报表、企业、门店和日期独占登记。已有请求先查原任务。仅在重新核实所有项为否后，给同一输入增添 `"reconciled":{"inFlight":false,"downloadFound":false,"dialogOpen":false,"originalTaskFound":false}`，在同目录运行一次 `recover` 替代 `reserve`。未知项不能记为否。`recover` 的防重规则不变。
- `python3 scripts/collect.py verify INPUT_JSON PRIVATE_DIR` 使用 `{scope,observedAt,reports}`。每个分片写 `{kind,before,after,file}`，kind 为 `daily`、`loan` 或 `department`。file 用完整本机路径，页面明确零条才可省略。observedAt 为本轮实际观测时刻，带时区；续跑保留原值。独立下载不设 workflow。定时任务加 `"workflow":true`，日结与小时借调两类齐备才生成标准化文件。给 `previousLinks` 传入同来源企业前轮已确认清单的 `links`，更正普通跨店或撤销借调仍需关联两端。网页无收档字段时，必须有前后稳定的筛选和条数以及完整的日结原件。按来源实际回读记录闭档字段，禁止根据锁定、员工确认或下载成功推断收档。
- 定时 `verify` 对日结/借调文件错误按静态安全 gap 码记录：`missing_header`（缺必要列/表头）、`header_conflict`（同名合并冲突）、`invalid_header`（空表头或表头/行结构、日期时间等确定格式无效）、`hours_mismatch`（工时值或合计不符）、`count_mismatch`（解析行数与页面回读不符）；文件不存在、损坏、无法读取及其他未确定错误仍为 `incomplete_export`。
- 普通日结 `row.path` 保留所属部门全路径，`row.attendancePath` 写核实后的实际考勤部门全路径。若两店不同，`row.homeStoreId` 写档案店 UUID，批次中的 `day.storeId` 写实际工作店。简称查同企业组织树，将所有同名全路径放在 `attendanceDepartmentPaths`，例如 `{"前厅":["集团/甲店/前厅","集团/乙店/前厅"]}`。仅唯一对应时解析。无法判断实际工作店时保留受影响店日。合查优先，分片查询产生的同工号同日记录仅在所有来源事实相同且分属不同查询分片时合并。矛盾记录留在本机待核。
- 缺必要列的原件经 `verify` 确认为 `missing_header` 后，若本人明确授权、原请求同范围同查询、无在途导出/下载/下载临时文件，且原件仍可校验为缺列，可在私有目录运行 `python3 scripts/collect.py reexport INPUT_JSON PRIVATE_DIR` 受控重导一次。必须同目录有该请求对应的 .missing-header.json 核验证据，旧版缺失证据或已认领写入时不可重导。输入沿用 `reserve` 字段并带有效 `columns` 回读，另加 `"reauthorization":{"authorized":true,"gap":"missing_header","inFlight":false,"dialogOpen":false,"downloadInProgress":false,"originalFile":"完整本机路径","originalSha256":"原核验留存的 SHA-256"}`。命令校验原 `.request` 的请求键、筛选与 `scope` 摘要完全一致、无其他重叠请求、原件与缺列核验摘要一致，把原件原样另存为 `<key>.original.xlsx` 并写入 `<key>.reissue` 后返回 `trigger`/`reissue`。同一请求只能重导一次；它不创建或修改 `.retry`，不改变原 `recover` 的一次防重。旧 `.request` 没有 `scopeHash` 时仍可 `recover`，但不能证明同范围，故不允许重导。
- 清单逐个实际工作节点、日期分列 daily 与 loan 行数。任一日结节点缺行时，按同一企业、编码与路径单选该节点和一天，只核对查询。确认已收档且全量为零时，给 verify 输入追加 `zeroChecks:[{kind:"daily",before,after}]`，两次读回都必须有单节点、单日、`closed:true` 和 `rowCount:0`。原查询本就是该单节点单日且满足这些条件时不用重复核对。若复查有行，先处理原导出缺口，禁止写零或拼接部分表。借调不能替代普通日结。即使整店为零，也要有每个节点的证据和借调查询结果。
- 退出 0 表示已通过本地检查，1 存在缺口，仅清单中无缺口的批次可继续，2 需先核对原请求或文件。输出 `manifest` 对应 `<摘要>.manifest.json`，含逐日明细行数、原件摘要和行号引用。只有 `batches` 中的 `<sourceHash>.json` 可交给指定工作流的官方 launcher。每批仅一个日期，独立门店分别提交，当前与前轮普通跨店及借调关联组整体提交。规范文件的 coverage 按根路径记录含借调行的总行数，普通日结确认零行的节点另带 zeroConfirmed。单批超过 100 店、单店 1000 行或 768 KiB 时仍交同一文件，由官方 launcher 分块传输。超过 1000 店、单店 20000 行或 16 MiB 时保留缺口和原件，不能拆散跨店关联组。
- `python3 tests/fixture.py NEW_DIRECTORY` 仅生成合成工作簿及标准文件，不调用网页或入库。可用 `--corrected` 验证补卡。
