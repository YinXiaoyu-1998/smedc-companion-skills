// Enforce the read-only boundary after matching a node, including nodes passed
// directly by callers. A time permit alone says nothing about business intent.
const queryNames = new Set(["查询", "search 查询"]);
const buttons = new Set([
  ...queryNames, "导出", "download 导出", "下载", "下载清单", "下载清单记录",
  "批量导出单据明细", "全量数据", "全量菜品", "门店选择", "门店", "高级",
  "展开筛选", "double-down 展开筛选", "收起筛选", "double-up 收起筛选",
  "全选", "清空", "确定", "取消", "下一页", "上一页", "报表中心", "自助取数",
  "自助营业取数", "自助菜品取数", "菜品主题分析", "营业报表", "店内订单明细",
  "平台外卖订单明细", "套餐销售统计", "供应链", "门店收货单", "品项销售明细",
  "团购核销明细", "门店数据导出", "门店成本卡设置", "有效订单",
]);
const inputs = new Set(["AXTextField", "AXComboBox", "AXDateField", "AXSearchField"]);
const choices = new Set(["AXCheckBox", "AXRadioButton", "AXMenuItem", "AXPopUpButton"]);
const clean = (s) => String(s ?? "").normalize("NFKC").replace(/[\s\u200b-\u200f\ufeff]+/gu, " ").trim();

export function queryButton(node) {
  return node.role === "AXButton" && queryNames.has(clean(node.name)) && node.enabled !== false;
}

export function allowedControl(node, { nativeSave = false } = {}) {
  const name = clean(node.name);
  const label = [name, node.value, node.attrs?.help, node.attrs?.description, node.attrs?.placeholder]
    .map(clean).join("").replaceAll(" ", "");
  if (/方案|设为默认|更新|提交|删除|覆盖|替换|确认收货|撤销收货|批量收货|返货|发布|发送|上传|管理|新建|创建|修改|启用|停用|同步|授权|update|publish|submit|overwrite|delete|replace/i.test(label))
    return false;
  if (nativeSave && node.role === "AXButton" && ["存储", "保存", "Save"].includes(name))
    return true;
  if (/保存|存储|save/i.test(name) && !inputs.has(node.role)) return false;
  if (name.includes("查询") && !queryButton(node)) return false;
  if (inputs.has(node.role)) return true;
  if (choices.has(node.role)) return !!name && !["收货", "确认", "同意"].includes(name);
  return buttons.has(name) && ["AXButton", "AXLink", "AXStaticText", "AXMenuButton"].includes(node.role);
}
