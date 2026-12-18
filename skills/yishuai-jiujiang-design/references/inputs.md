# 可选回答文件

JSON 对象仅保留本轮已知项。下列值只演示格式，不能用于真实门店默认值。所有产品标识必须逐字取自当前事实的 products[].id，名称不替代标识。可附带 enterprise、store、start、end、fingerprint 绑定本轮范围，值必须与事实一致。

```json
{
  "threshold": 0.63,
  "growth": 0.05,
  "champion": "p1",
  "generals": ["p2", "p3"],
  "generalSlots": 9,
  "targetPerPerson": 80,
  "groups": {"同款两种份量": ["p2", "p4"]},
  "attributes": {"p1": {"ingredient": "禽", "function": "主菜", "flavor": "咸鲜"}},
  "selling": {"p1": {"type": "工艺", "source": "本轮厨房记录", "line": "当日慢火煨制"}},
  "testAssumptions": true
}
```

- threshold 与 growth 用小数比例。0.05 表示增长 5%，0 表示明确持平。现有帅未知时省略 champion，明确没有填 null。generals 为已给出的完整原将名单，不要用计划名单填入。generalSlots 为下一组合的配将席位数，默认 9，可为 0。targetPerPerson 只用于超人均检查。
- groups 只接收已核实的认知归并。把同一产品各规格的 ID 列入一次，名单引用其中一个 ID。不提供时按原规格分别比较。每组跨规格以订单并集计桌，售价按销量加权。原料类别、味型与功能须先核实，不按名称推断。
- selling 需真实依据和顾客可读的短句。类型为原料、工艺、份量、场景、故事、视觉、限定之一，每类最多两条，每条不超过 20 字，不得包含内部指标。未核实就省略。
- testAssumptions 只在明确获准做参数试算时设为 true。测试假设不会修改事实，资料缺失仍按缺失处理。只有当前配方时，先在数据准备阶段取得明确许可并区分模拟与历史。
