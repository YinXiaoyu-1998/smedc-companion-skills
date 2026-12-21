// Identical arithmetic for the original assessment and the offline simulator.
// Currency is yuan. Round each contractual payment to fen. Keep unknowns null.
"use strict";

const finance = (() => {
  const round = (x) => (Math.sign(x) * Math.round((Math.abs(x) + Number.EPSILON) * 100)) / 100;
  const present = (...args) => args.every(Number.isFinite);
  const units = { month: "元/月", year: "元/年", sqmMonth: "元/㎡·月", sqmDay: "元/㎡·日" };
  const modes = { fixed: "固定租金", share: "纯扣点", higher: "保底与扣点取高", plus: "底租另加扣点" };
  const labels = {
    gross: "建筑面积 ㎡",
    usable: "使用面积 ㎡",
    area: "计租面积 ㎡",
    quote: "租金报价",
    rate: "营业额扣点 %",
    fees: "每月物业等费用",
    sales: "月营业收入",
    margin: "租前贡献毛益率 %",
    labor: "月固定人工",
    overhead: "其他月固定成本",
    target: "目标月经营结余",
    days: "月营业天数",
    ticket: "折后单均",
    capacity: "日均可承接单量上限",
    lost: "老店月贡献损失及新增总部支出",
    months: "租约月数",
    free: "起租后全免租月数",
    step: "底租年递增 %",
    outlay: "一次性开办投入",
    deposit: "可退押金",
    prepay: "底租预付周期（月）",
    exit: "期末净回收（不含押金）",
    budget: "可用资金",
    extraDays: "增量餐段每月营业天数",
    extraTicket: "增量单均",
    extraMargin: "增量贡献毛益率 %",
    extraCapacity: "每个增量餐段可多接单数"
  };
  function validate(p) {
    if (
      typeof p.mode !== "string" ||
      typeof p.unit !== "string" ||
      !Object.hasOwn(modes, p.mode) ||
      !Object.hasOwn(units, p.unit)
    )
      throw Error("请明确报价类型和单位");
    const integers = { days: 31, months: 360, free: 360, prepay: 36, extraDays: 31 };
    for (const [k, v] of Object.entries(p)) {
      if (["mode", "unit", "ramp"].includes(k)) continue;
      if (!Object.hasOwn(labels, k)) throw Error("未识别的测算参数 " + k);
      if (v == null) continue;
      const min = ["exit", "margin", "extraMargin"].includes(k) ? -1e9 : 0;
      const max = ["margin", "rate", "step", "extraMargin"].includes(k) ? 100 : (integers[k] ?? 1e9);
      if (
        !Number.isFinite(v) ||
        v < min ||
        v > max ||
        (integers[k] && !Number.isInteger(v)) ||
        ([
          "area",
          "gross",
          "usable",
          "ticket",
          "extraTicket",
          "days",
          "extraDays",
          "months",
          "prepay"
        ].includes(k) &&
          !v)
      )
        throw Error(labels[k] + " 数值超出范围");
    }
    if (p.usable > p.gross && present(p.usable, p.gross)) throw Error("请复核使用面积与建筑面积");
    if (p.free > p.months && present(p.free, p.months)) throw Error("免租期超过租约");
    if (p.extraDays > p.days && present(p.extraDays, p.days)) throw Error("增量营业天数超过全月");
    if ((p.mode === "fixed" && p.rate) || (p.mode === "share" && p.quote))
      throw Error("报价类型与底租或扣点冲突");
    if (
      p.ramp != null &&
      (!Array.isArray(p.ramp) ||
        p.ramp.length > (p.months ?? 360) ||
        p.ramp.some((v) => !Number.isFinite(v) || v < 0 || v > 500))
    )
      throw Error("逐月收入比例无效");
  }
  function monthly(p) {
    if (p.mode === "share") return 0;
    if (!present(p.quote) || (p.unit.startsWith("sqm") && !present(p.area))) return null;
    const monthlyQuote =
      p.quote * { month: 1, year: 1 / 12, sqmMonth: p.area, sqmDay: (p.area * 365) / 12 }[p.unit];
    if (monthlyQuote > 1e9) throw Error("请核对租金单位和计租面积");
    return round(monthlyQuote);
  }
  function rent(mode, base, rate, sales) {
    if (!present(base, rate) || (rate && !present(sales))) return null;
    const percentageRent = rate ? round((sales * rate) / 100) : 0;
    return mode === "higher" ? Math.max(base, percentageRent) : round(base + percentageRent);
  }
  // Both inequalities must hold for a minimum-guarantee lease. Do not add the guarantee twice.
  function threshold(p, base, rate, cost, goal, at = 0, margin = p.margin) {
    if (!present(base, rate, cost, goal, margin)) return null;
    const need = cost + goal;
    const solve = (fixed, pct) => {
      const gap = need + fixed - (at * (p.margin - pct)) / 100;
      if (gap <= 0) return 0;
      if (margin <= pct) return Infinity;
      return Math.ceil((gap * 10000) / (margin - pct) - 1e-6) / 100;
    };
    return p.mode === "higher" ? Math.max(solve(base, 0), solve(0, rate)) : solve(base, rate);
  }
  function cash(p, base, rate, cost) {
    if (
      !present(
        base,
        rate,
        cost,
        p.sales,
        p.margin,
        p.outlay,
        p.deposit,
        p.months,
        p.free,
        p.step,
        p.prepay,
        p.exit
      ) ||
      !Array.isArray(p.ramp)
    )
      return null;
    const floor = (m) => (m < p.free ? 0 : round(base * (1 + p.step / 100) ** Math.floor(m / 12)));
    let balance = -round(p.outlay + p.deposit),
      low = balance;
    const balances = [balance],
      rows = [];
    for (let i = 0; i < p.months; i++) {
      const sales = round((p.sales * (p.ramp[i] ?? 100)) / 100);
      const accrued = i < p.free ? 0 : rent(p.mode, floor(i), rate, sales);
      // Advance floor at the start of a paid cycle. Settle only the excess in the trading month.
      let advance = 0;
      if (i >= p.free && (i - p.free) % p.prepay === 0) {
        for (let j = i; j < Math.min(i + p.prepay, p.months); j++) advance += floor(j);
      }
      low = Math.min(low, round(balance - advance));
      const paid = round(advance + accrued - floor(i));
      const operating = round((sales * p.margin) / 100 - cost - paid);
      const recovery = i === p.months - 1 ? p.deposit + p.exit : 0;
      balance = round(balance + operating);
      low = Math.min(low, balance);
      balance = round(balance + recovery);
      low = Math.min(low, balance);
      if (!Number.isFinite(balance) || Math.abs(balance) > Number.MAX_SAFE_INTEGER / 100)
        throw Error("累计金额超出精度范围");
      balances.push(balance);
      rows.push({ month: i + 1, sales, paid, operating, recovery: round(recovery), balance });
    }
    let lastNegative = balances.length - 1;
    while (lastNegative >= 0 && balances[lastNegative] >= 0) lastNegative--;
    return {
      balances,
      rows,
      need: -low,
      end: balance,
      payback: lastNegative === p.months ? null : lastNegative + 1
    };
  }
  function run(p) {
    validate(p);
    const base = monthly(p),
      rate = p.mode === "fixed" ? 0 : p.rate;
    const cost = present(p.fees, p.labor, p.overhead) ? round(p.fees + p.labor + p.overhead) : null;
    const due = rent(p.mode, base, rate, p.sales);
    const before = present(cost, p.sales, p.margin) ? round((p.sales * p.margin) / 100 - cost) : null;
    const profit = present(due, before) ? round(before - due) : null;
    const cap = present(before, p.target) ? round(before - p.target) : null;
    const be = threshold(p, base, rate, cost, 0),
      goal = threshold(p, base, rate, cost, p.target);
    const orders = (x) => (present(x, p.ticket, p.days) ? Math.ceil(x / (p.ticket * p.days) - 1e-10) : null);
    const extra = present(cost, p.target, p.margin, p.extraDays, p.extraTicket, p.extraMargin, p.sales)
      ? threshold(p, base, rate, cost, p.target, p.sales, p.extraMargin)
      : null;
    const more = present(extra) ? Math.ceil(extra / (p.extraDays * p.extraTicket) - 1e-10) : null;
    const flow = cash(p, base, rate, cost);
    const warnings = [];
    const fixedLimit = present(due, p.sales, p.margin) ? round((p.sales * p.margin) / 100 - due) : null;
    const neededMargin =
      present(cost, due, p.sales) && p.sales > 0
        ? Math.ceil(((cost + due) * 10000) / p.sales - 1e-8) / 100
        : null;
    if (be === Infinity || goal === Infinity)
      warnings.push("当前贡献率和扣点下没有可达的经营门槛，先重谈条款或调整产品组合。");
    const aboveFloor = p.mode === "higher" && present(base, due) && due > base;
    if (present(cap, due) && due > cap)
      warnings.push(
        cap < 0
          ? "即使免租仍达不到目标，需核实收入和固定成本。"
          : "实际月租超过目标租金上限，需调整报价或验证新增需求。"
      );
    if (present(profit) && profit < 0) warnings.push("正常付租月经营亏损。");
    if (
      present(p.capacity) &&
      [orders(p.sales), orders(goal), orders(be)].some((n) => n != null && n > p.capacity)
    )
      warnings.push("预计或所需单量超过可承接上限，须重算容量与人工。");
    if (extra === Infinity || (present(more, p.extraCapacity) && more > p.extraCapacity))
      warnings.push("指定餐段无法补足目标差额。");
    if (flow && flow.end < 0) warnings.push("按模拟现金流，租约结束仍未收回投入。");
    if (flow && present(p.budget) && flow.need > p.budget) warnings.push("资金占用峰值超过预算。");
    if (present(profit, p.lost) && profit < p.lost) warnings.push("计入老店分流及新增支出后，企业增量为负。");
    return {
      base,
      due,
      aboveFloor,
      cost,
      before,
      profit,
      cap,
      be,
      goal,
      fixedLimit,
      neededMargin,
      beOrders: orders(be),
      goalOrders: orders(goal),
      orders: orders(p.sales),
      more,
      flow,
      warnings,
      rateCap:
        present(cap, p.sales) && p.sales > 0 && p.mode !== "fixed" && (p.mode !== "plus" || present(base))
          ? ((cap - (p.mode === "plus" ? base : 0)) * 100) / p.sales
          : null,
      increment: present(profit, p.lost) ? round(profit - p.lost) : null,
      safety: present(be, p.sales) && p.sales > 0 ? (1 - be / p.sales) * 100 : null,
      rentRatio: present(due, p.sales) && p.sales > 0 ? (100 * due) / p.sales : null,
      coverage: present(due, before) && due > 0 ? before / due : null,
      usableRate: present(p.gross, p.usable) ? (p.usable * 100) / p.gross : null,
      perArea: present(due, p.usable) ? due / p.usable : null
    };
  }
  // Channel costs must exclude items already netted from the corresponding sales column.
  function mix(channels) {
    if (!Array.isArray(channels) || !channels.length) throw Error("缺少渠道依据");
    let sales = 0,
      volumeCost = 0;
    for (const c of channels) {
      if (!present(c.sales, c.volumeCost) || c.sales < 0 || c.volumeCost < 0 || !c.name?.trim())
        throw Error("请核对各渠道收入和变动成本");
      sales += c.sales;
      volumeCost += c.volumeCost;
    }
    if (!sales) throw Error("渠道收入合计为零，无法推算贡献率");
    return { sales: round(sales), margin: (1 - volumeCost / sales) * 100 };
  }
  return { run, labels, units, modes, present, mix };
})();
if (typeof module !== "undefined") module.exports = finance;
