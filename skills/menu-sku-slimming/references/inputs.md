# 本次分析的可选回答

提供 JSON 对象，省略未回答项。所有标识取自本店本期的 products[].id。大小份按规格分别配置，保护一整道产品时列出对应全部 ID。必须附带与本次事实相同的 enterprise、store、start、end、fingerprint，以下仅举业务字段。下例仅演示输入格式。

```json
{
  "threshold": 0.65,
  "protected": ["p1", "p2"],
  "observe": ["p3"],
  "champion": "p1",
  "generals": ["p2"],
  "attributes": {"p5": {"ingredient": "鸡腿肉", "flavor": "咸鲜", "function": "下饭", "station": "热菜", "minutes": 8}},
  "testAssumptions": true
}
```

- protected 未提供时不能推定没有保护菜。只有经营者明确表示无保护菜时才给空数组。observe 只放尚在观察期的新品，不可与保护名单重叠。缺少产品 ID 时，先核实身份，不模糊匹配。
- threshold 用 0 到 1 之间的小数。缺少理论线时只在成本覆盖完整时使用本期加权毛利率作替代线，明确标注。champion 和 generals 都提供才计算完整帅将占比。它们表达现有结构，不能用未来目标替代。
- attributes 为本轮已核实资料。ingredient 为主料，flavor 为味型，function 为顾客用途，station 为档口，minutes 为出餐分钟数。不能以菜名推测值替代厨房证据。无同质或承接证据时不猜。
- testAssumptions 仅在获准试算时为 true，相关经营条件会标成测试假设。成本模拟仍须在数据准备阶段另获确认，不能用本开关替代。
