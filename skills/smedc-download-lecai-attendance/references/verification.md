# 读取与核验

日结要求文本工号、姓名、部门完整路径（表头可为「部门」）、考勤日期、班次时间、有效打卡数据、实际出勤时长（小时）。可取得时加考勤部门、班次、公休、排班工时、应出勤时长、当日最终考勤结果、锁定状态、员工考勤确认、用工类型。小时借调使用所在部门、借调部门和借调时段，核对考勤部门及普通日结是否重复包含借调。涉及借调时，每条非零记录的核定秒数都须与本条成对有效打卡总秒数相等，避免普通日结已包含借调。无法对平、未知格式、重叠或不能证明实际工作店时暂停相关店日，不能重复加班段。不可根据部门名推断标准部门。

使用完整年份日期。时间单元格可含 `10:00-12:00 | 17:00-19:00`、`21:00-02:00` 和 `11:30:01- | -18:30:02`。缺端点保持空值。不能将空白时长、明确零和无结果混用。日结实际工时不依靠两次卡点相减生成。

同批提供部门与日结时，清单 departmentChecks 逐个路径、日期输出 matched、difference 或 unverified。部门对账按序号、部门、日出勤项、逐个完整日期、合计读取。在私有目录的 `department.json` 按路径、项目、日期核对同范围「实际出勤时长」，对比日结清单各店日 `actualSeconds / 3600`。店本级直属与子部门分别核对，带汇总标识的行单列，不能同时累加父级汇总和明细。路径层级或项目口径不清时不报相符。班段数不能当人数。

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
    "paths": ["集团/甲店"], "orgCodes": ["001"], "rowCount": 21, "closed": true
  }
}
```

### 先查收档，再登记导出

定时日结在上面的输入中增加 `"workflow":true`。每次读取网页全量筛选后，先运行 `python3 scripts/collect.py preflight QUERY_JSON PRIVATE_DIR`。预检不登记、不触发下载。根据 action 继续。

- `reserve` 表示可按原查询登记。整段全部确认收档时沿用 `closed:true`。页面明确区分各节点各日时，按完整路径在 before、after 分别记录 `closures`，如 `[{"path":"集团/甲店","day":"2027-01-02","closed":true},{"path":"集团/甲店","day":"2027-01-03","closed":false}]`。每项只写一次，覆盖本次查询的每个根路径和每一天。仅前后两次均为 true 且原件无未收档标记的节点可用。借调表仍要覆盖全部相关店日，防止遗漏借入或借出一侧。
- `split` 表示先别导出。对每个 queries 项按给定 paths、orgCodes 和 window 重新筛选，只查询并记录真实返回的条数与收档信息，分别再做预检。若 03:45 七天合查只有整段未收档标志，先单查前六天，再查昨天。前六天已收档就只登记这六天的合并范围。仍不确定的区间继续拆到单日，再按节点二分。漏项与未知同样拆查，不能从整段 false 推断哪天已收档。各次查询仍限本轮待办，不得通过拆分重导已登记范围。
- `defer` 表示单一节点单日仍未确认收档。保留两次真实回读，在 reports 记录 `{kind:"daily",before,after,deferred:true}`，不登记、不导出、不附文件。不得以此认定零条。若已经触发合并导出，只核对原请求和文件，不拆分重导。

### 登记和核验

- `python3 scripts/collect.py reserve QUERY_JSON PRIVATE_DIR` 按报表、企业、门店和日期独占登记。已有请求先查原任务。仅在重新核实所有项为否后，给同一输入增添 `"reconciled":{"inFlight":false,"downloadFound":false,"dialogOpen":false,"originalTaskFound":false}`，在同目录运行一次 `recover` 替代 `reserve`。未知项不能记为否。
- `python3 scripts/collect.py verify INPUT_JSON PRIVATE_DIR` 使用 `{scope,observedAt,reports}`。每个分片写 `{kind,before,after,file}`，kind 为 `daily`、`loan` 或 `department`。file 用完整本机路径，页面明确零条才可省略。observedAt 为本轮实际观测时刻，带时区；续跑保留原值。独立下载不设 workflow。定时任务加 `"workflow":true`，日结与小时借调两类齐备才生成标准化文件。给 `previousLinks` 传入同来源企业前轮已确认清单的 `links`，撤销借调仍需关联两端。定时任务对日结查询前后分别记录 closed。只有从来源确认本次全部节点及日期已收档时才记 true。尚未收档或不能证明的范围单独列为缺口，禁止根据锁定、员工确认或下载成功推断收档。
- 清单逐个节点、日期分列 daily 与 loan 行数。任一日结节点缺行时，按同一企业、编码与路径单选该节点和一天，只核对查询。确认已收档且全量为零时，给 verify 输入追加 `zeroChecks:[{kind:"daily",before,after}]`，两次读回都必须有单节点、单日、`closed:true` 和 `rowCount:0`。原查询本就是该单节点单日且满足这些条件时不用重复核对。若复查有行，先处理原导出缺口，禁止写零或拼接部分表。借调不能替代普通日结。即使整店为零，也要有每个节点的证据和借调查询结果。
- 退出 0 表示已通过本地检查，1 存在缺口，仅清单中无缺口的批次可继续，2 需先核对原请求或文件。输出 `manifest` 对应 `<摘要>.manifest.json`，含逐日明细行数、原件摘要和行号引用。只有 `batches` 中的 `<sourceHash>.json` 可交给指定工作流的官方 launcher。每批仅一个日期，独立门店分别提交，当前与前轮借调关联组整体提交。规范文件的 coverage 按根路径记录含借调行的总行数，普通日结确认零行的节点另带 zeroConfirmed。单批超过 100 店、单店 1000 行或 768 KiB 时仍交同一文件，由官方 launcher 分块传输。超过 1000 店、单店 20000 行或 16 MiB 时保留缺口和原件，不能拆散借调组。
- `python3 tests/fixture.py NEW_DIRECTORY` 仅生成合成工作簿及标准文件，不调用网页或入库。可用 `--corrected` 验证补卡。
