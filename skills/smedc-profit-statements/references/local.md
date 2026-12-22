# 本地读表和校验

从技能根目录执行。使用 Python 3.11+ 和私有虚拟环境。缺包时先安装 `python -m pip install -r requirements.txt`，或在已有依赖缓存时使用 `uv run --offline --with-requirements requirements.txt python` 代替 python。Windows 可用虚拟环境的 `Scripts\python.exe`。下列路径替换为用户私密目录中的绝对路径，输出目录必须不存在。

```sh
python scripts/prepare.py inspect --out SCAN FILE1 FILE2
python scripts/prepare.py build --config RECIPE.json --out READY
python scripts/prepare.py check --payload READY/batch-001.json --receipt RECEIPT.json --result RESULT.json
```

仅用户给了兜底年份才在 inspect 加 `--fallback-year YYYY`，在配置的每个对应文件上填同一个数字 `fallbackYear`。当文件和表头冲突时，核实正确月份和年度后才能在对应 block 设 `confirmedPeriod:true`。读表按签名识别 XLS、XLSX。上限 16 MiB/文件，100 张工作表，25 万个有效单元格，XLSX 解压总量 48 MiB。禁止执行宏和外部链接。读表失败、超限、加密或不支持的文件应先取得可核对的本地导出，避免绕过限制。

## 识别与映射

`SCAN/local-NNN.json` 按输入顺序列出工作表、隐藏标识、合并区域、有效单元格、XLSX 有缓存公式及错误位置。仅供本机读取。`suggestedBlocks` 只提议简单月表。逐页清点，确认所有明确的月报均已选中，尤其关注多组「本月」、无工作表年月、合并标题和巨大的空白区。年、月冲突先确认。有两套本月列时对照独立汇总定位正确列，不自动挑第一套。XLSX 中 Excel 数字日期需结合日期基准和样式核实；不能从普通数字推定月份。XLS 不能逐格区分公式缓存。核对独立来源或让财务在可信环境重算并保存。错误、缺缓存或可疑缓存不得作为零或忽略。

在配置根字段 `equations` 复制服务端当前勾稽规则，程序对适用且各项齐全的等式执行校验。取当前目录及分页面的 `metrics[].code` 和 `policies[].policyId` 联集。按实际返回值建立配置。下列仅为合成示例，不能用于真实提交。

```json
{
  "enterpriseKey": "demo-catering",
  "directory": {
    "enterpriseKey": "demo-catering",
    "stores": [{"storeId":"7aa90abb-fbac-4b06-b018-b8ea086c75fe","status":"confirmed","version":"4","name":"示例店"}]
  },
  "dictionaryVersion": "1.0",
  "policyIds": ["standard-v1"],
  "metricCodes": ["total_revenue", "net_profit"],
  "map": {"收入":"total_revenue","净利润":"net_profit","净利率":"@rate"},
  "files": [{
    "path":"ABSOLUTE_FILE",
    "storeId":"7aa90abb-fbac-4b06-b018-b8ea086c75fe",
    "unit":"元",
    "accountingBasis":"accrual",
    "policyId":"standard-v1",
    "blocks":[{"sheet":"1月","period":"2026-01","label":"A","value":"B","first":3}]
  }]
}
```

- 每个 block 是一家店一个月的**完整**数据。label 为科目列，value 为当月金额列，first 和可选 last 是包含端点的 Excel 行号。横向多月逐列指定，纵向多店逐块限行。block 可覆盖文件的 storeId、unit、accountingBasis、policyId。同店同月只允许一次。多个来源需先在本地对照并选定权威完整版本，不能静默合并。
- `map` 按全局、文件、block 覆盖。键去掉空白和开头的「一、」「1、」「（一）」编号。相同名称含义不同、无标签或有重复行时优先指定 block 的 `byCell`，如 `{"B14":"store_rent","B15":"@duplicate"}`。按业务定义决定正负方向，需反向的金额在编码前加减号，如 `-sales_discount`。只允许确认后的排除原因 `@rate`、`@subtotal`、`@duplicate`、`@comparison`、`@header`，不能借此丢弃未理解的明细。核对 `local-trace.json` 的每一项跳过原因，不发送该文件。
- 只接收人民币元、千元、万元。正常收入、成本、折扣为正，冲回为负，利润保留符号。保留零，空值不传。禁止把百分比或错误值当金额。超出精度时核实原始计算，禁止自动舍入。accountingBasis 取 accrual、cash 或 unknown。XLS 和使用公式缓存的 XLSX 在核实后才可设文件 `verifiedCaches:true`。
- 可在文件或 block 添加本地等式 `"check":[{"total":"net_profit","terms":["total_profit","-income_tax_expense"]}]`。只用于已确认穷尽且互斥的公式，差额超过 0.01 元时阻断。不得普遍套用示例公式。
- 新建默认版本为字符串 0。整月修订需在 block 指定当前 `expectedVersion` 字符串和 `confirmedReplace:true`。流程遇到未决项先排除该店月，记录原因单独处理。修订请求生成后先核对是否遗漏现有指标。
- 每个 batch 最多 12 店月、2000 行、512 KiB。check 使用单批已提交回执及对应的完整查询结果，按店月逐一取数，核验各页均来自同一企业，合并恰好这批的完整 `items` 到 `{"enterpriseKey":"…","items":[...],"nextCursor":null}`。有下一页、缺项、重复店月、额外店月、口径、版本或金额不一致都要重新核实。

离线演练可额外安装 openpyxl 3.1+，执行 `python tests/offline_example.py NEW_DIR`，将 NEW_DIR 下的 sample.xlsx 和 recipe.json 分别交给 inspect 和 build。不要把演练数据发给服务。
