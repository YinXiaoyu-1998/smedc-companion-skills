"use strict";
// All markup here is constructed exclusively from internal labels and validated numbers.
function renderResults(model, p, r, full) {
  const n = (v) =>
    v === Infinity
      ? "无解"
      : model.present(v)
        ? v.toLocaleString("zh-CN", { maximumFractionDigits: 2 })
        : "—";
  const metric = (name, v, unit = "元") =>
    v == null
      ? ""
      : `<div><dt>${name}</dt><dd>${n(v)}<small>${v === Infinity ? "" : unit}</small></dd></div>`;
  const flow = r.flow;
  const values = [
    metric("首年正常月租", r.due),
    metric("租金占收入", r.rentRatio, "%"),
    metric("保本月收入", r.be),
    metric("月经营结余", r.profit),
    metric("目标月收入", r.goal),
    metric("达标月租上限", r.cap),
    metric("保本日均单量", r.beOrders, "单"),
    metric("达标日均单量", r.goalOrders, "单"),
    metric("预计日均单量", r.orders, "单"),
    metric("指定餐段还需增加", r.more, "单/次"),
    metric("安全边际率", r.safety, "%"),
    metric("租前结余覆盖月租", r.coverage, "倍"),
    metric("保本所需贡献率", r.neededMargin, "%"),
    metric("保本可用非租固定开支", r.fixedLimit),
    metric("企业月增量", r.increment),
    metric("资金占用峰值", flow?.need),
    metric("租期累计净现金流", flow?.end),
    metric("累计回本", flow?.payback, "个月")
  ].join("");
  const hints = [...r.warnings];
  if (r.aboveFloor) hints.push("扣点高于保底，单降底租不会减少本情景租金。");
  if (r.due == null && r.base > 0) hints.push("正常月份最低租金 " + n(r.base) + " 元，另核实扣点。");
  if (r.due == null) hints.push("计租依据不全，先核对计租面积、报价、扣点和对应收入。");
  if (r.be == null) hints.push("成本或租约口径未齐，暂不出保本值。可在试算区补入假设。");
  if (r.profit == null && r.be != null) hints.push("先用保本门槛核对客流和出餐能力，再判断可实现收入。");
  if (r.rateCap >= 0 && r.rateCap != null && r.rateCap <= 100) {
    const rule = {
      higher: "底租也须不高于月租上限，扣点",
      share: "扣点",
      plus: "维持本情景底租时，另加扣点"
    }[p.mode];
    hints.push(`要达到目标，${rule}不高于 ${n(Math.floor(r.rateCap * 100 + 1e-8) / 100)}%。`);
  }
  if (r.rateCap < 0 && r.cap >= 0) hints.push("现有底租已超过上限，单降扣点无法达标。");
  const notes = hints.length ? `<ul class="flags">${hints.map((t) => `<li>${t}</li>`).join("")}</ul>` : "";
  const metrics = values ? `<dl class="metrics">${values}</dl>` : "";
  const section = metrics + notes + sensitivity(model, p, r, n);
  if (!flow) return section;
  const high = Math.max(0, ...flow.balances),
    low = Math.min(0, ...flow.balances);
  const y = (v) => 140 - ((v - low) / (high - low || 1)) * 125;
  const points = flow.balances.map((v, i) => `${10 + (640 * i) / p.months},${y(v)}`).join(" ");
  const table = full
    ? `<details><summary>核对逐月现金流（元）</summary><div class="scroll" tabindex="0"><table>
    <thead><tr><th>租约月</th><th>收入</th><th>实付租金</th><th>经营净流入</th><th>期末回收</th><th>累计余额</th></tr></thead>
    <tbody>${flow.rows
      .map(
        (row) =>
          `<tr>${Object.values(row)
            .map((v) => `<td>${n(v)}</td>`)
            .join("")}</tr>`
      )
      .join("")}</tbody>
    </table></div></details>`
    : "";
  return (
    section +
    `<figure class="curve"><figcaption>累计净现金流 · 元 <small>虚线为收支平衡线</small></figcaption>
    <svg viewBox="0 0 660 150" role="img" aria-label="逐月累计净现金流"><path d="M10 ${y(0)}H650" stroke="#81796b" stroke-dasharray="5 5"/>
    <polyline points="${points}" stroke="#126756" stroke-width="3" fill="none" stroke-linejoin="round"/></svg>
    <div class="ends"><span>签约 ${n(flow.balances[0])}</span><span>第 ${p.months} 月 ${n(flow.end)}</span></div></figure>` +
    table
  );
}
if (typeof module !== "undefined") module.exports = renderResults;
function sensitivity(model, p, r, n) {
  if (!model.present(r.profit) || !p.sales || p.sales > 9e8) return "";
  const key = r.aboveFloor || !r.base ? "rate" : "quote";
  if (!p[key] || p[key] > 9e8 || (key === "rate" && p.rate > 90) || r.base > 9e8) return "";
  const vary = (v) => [0.9, 1, 1.1].map((x) => Math.round(v * x * 100) / 100);
  const prices = vary(p[key]);
  const head = prices.map((v) => `<th>${n(v)}${key === "rate" ? "%" : ""}</th>`).join("");
  const rows = vary(p.sales)
    .map((sales) => {
      const values = prices.map((price) => {
        const value = model.run({ ...p, [key]: price, sales, ramp: null }).profit;
        const state = value < 0 ? "loss" : model.present(p.target) && value < p.target ? "below" : "surplus";
        return `<td class="${state}">${n(value)}</td>`;
      });
      return `<tr><th scope="row">${n(sales)}</th>${values.join("")}</tr>`;
    })
    .join("");
  return `<h3>收入和${key === "rate" ? "扣点" : "租金报价"}变动后的月结余</h3>
    <p class="sub">上下浮动 10% 观察敏感性，其他参数不变。红色为亏损，琥珀色为未达目标。仅作压力测试。</p>
    <div class="scroll" tabindex="0"><table class="stress"><thead>
    <tr><th>月收入 / ${key === "rate" ? "扣点" : model.units[p.unit]}</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
}
