#!/usr/bin/env node
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const finance = require("../assets/finance.js");
const results = require("../assets/results.js");
const { present, labels, modes, units } = finance;
const asset = (name) => fs.readFileSync(path.join(__dirname, "../assets", name), "utf8");
const json = (file) => JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const fmt = (n) =>
  present(n) ? n.toLocaleString("zh-CN", { maximumFractionDigits: 2 }) : n === Infinity ? "无解" : "—";
function check(ok, msg) {
  if (!ok) throw Error(msg);
}
function text(s) {
  check(
    typeof s === "string" && s.trim() && !/(?:X-Amz-|OSSAccessKeyId=|x-oss-signature=|file:\/\/)/i.test(s),
    "请核对空白文本、签名链接或本地路径"
  );
  return esc(s);
}
function image(file) {
  const info = fs.lstatSync(file);
  check(info.isFile() && info.size <= 16 * 1024 * 1024, "图片须为本地普通文件，单张不超过 16 MiB");
  const b = fs.readFileSync(file);
  const mime =
    b.subarray(0, 3).toString("hex") === "ffd8ff"
      ? "jpeg"
      : b.subarray(0, 8).toString("hex") === "89504e470d0a1a0a"
        ? "png"
        : b.toString("ascii", 0, 4) === "RIFF" && b.toString("ascii", 8, 12) === "WEBP"
          ? "webp"
          : null;
  check(mime, "仅内嵌可识别的 JPEG、PNG、WebP 图片");
  return `data:image/${mime};base64,${b.toString("base64")}`;
}
function table(headers, rows) {
  return `<div class="scroll" tabindex="0"><table><thead><tr>${headers.map((h) => `<th scope="col">${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((row) => `<tr>${row.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function peerView(file, enterprise, p) {
  const data = json(file);
  check(data.enterprise === enterprise, "可比店企业与本次评估不符");
  if (!data.peers.length) return "<p>本次营业数据范围内没有可比记录。</p>";
  const rows = data.peers.map((d) => {
    const comparable =
      present(d.daily, p.days) && d.daily > 0 ? finance.run({ ...p, sales: d.daily * p.days }) : null;
    return [
      text(d.store),
      fmt(d.days),
      fmt(d.daily),
      fmt(d.orders),
      fmt(d.ticket),
      fmt(d.weekday),
      fmt(d.weekend),
      fmt(d.delivery),
      fmt(comparable?.rentRatio)
    ];
  });
  return (
    `<p class="sub">${text(data.start)} 至 ${text(data.end)} · 按各店有记录的营业日汇总。横线代表无可用值。</p>` +
    table(
      [
        "门店",
        "记录天数",
        "日均收入",
        "日均正向单",
        "折后单均",
        "周一至五日均",
        "周末日均",
        "外卖占比 %",
        "新址月租压力 %"
      ],
      rows
    ) +
    `<p class="sub">租金压力按参照店日均收入乘以拟营业天数，再套用新址租约计算租售比，仅用于比较量级。节假日按星期归组。</p>
    <details><summary>各店餐段日均收入</summary>${data.peers
      .map(
        (d) =>
          `<p><b>${text(d.store)}</b>　${Object.entries(d.meals)
            .map(([k, v]) => text(k) + " " + fmt(v))
            .join("　")}</p>`
      )
      .join("")}</details>`
  );
}
function simulator(p) {
  const keys = [
    "sales",
    "quote",
    "rate",
    "area",
    "fees",
    "margin",
    "labor",
    "overhead",
    "target",
    "days",
    "ticket",
    "outlay",
    "free",
    "step",
    "deposit",
    "months",
    "prepay",
    "exit"
  ];
  const fields = keys.filter(
    (k) =>
      !(
        (k === "rate" && p.mode === "fixed") ||
        (k === "quote" && p.mode === "share") ||
        (k === "area" && !p.unit.startsWith("sqm")) ||
        (["outlay", "free", "step", "deposit", "months", "prepay", "exit"].includes(k) && p.ramp == null)
      )
  );
  return `<p class="sub">金额单位为元，百分数填 8 表示 8%。空白为未知。仅在此页临时试算，不会改写评估。</p>
    <form><div class="fields">${fields
      .map(
        (k) => `<label>${labels[k]}${k === "quote" ? " · " + units[p.unit] : ""}
    <input name="${k}" type="number" step="any" inputmode="decimal" value="${p[k] ?? ""}"></label>`
      )
      .join("")}</div>
    <div class="tools"><button type="reset">恢复原评估</button><span role="status" id="sim-status"></span></div></form>
    <div id="sim-result" aria-live="polite"></div><noscript>启用浏览器脚本后可试算，原评估可直接阅读。</noscript>`;
}

function inputs(d) {
  if (d.channels == null) return d.params;
  check(d.params.sales == null && d.params.margin == null, "按渠道计算时请勿重复给出收入或贡献率");
  return { ...d.params, ...finance.mix(d.channels) };
}
function build(file) {
  const d = json(file);
  const dir = path.dirname(file);
  const peers = d.peers ? path.resolve(dir, d.peers) : null;
  const p = inputs(d),
    r = finance.run(p);
  const kinds = {
    user: "提供材料",
    smedc: "企业经营记录",
    public: "公开核验",
    visit: "现场观察",
    assumption: "情景假设"
  };
  const checks = { blocked: "已确认无法满足", unknown: "签约前待核实", clear: "已核实" };
  const decisions = {
    stop: "放弃当前方案",
    hold: "暂缓签约",
    negotiate: "调整商务条件",
    review: "进入投资复核"
  };
  const sources = d.sources;
  check(Array.isArray(sources) && sources.length, "缺少证据来源");
  const evidence = sources
    .map((s, i) => {
      check(typeof s.kind === "string" && Object.hasOwn(kinds, s.kind), "来源类别不明");
      let url = "";
      if (s.kind === "public") {
        const u = new URL(s.url);
        check(
          /^https?:$/.test(u.protocol) && !u.username && !u.password && !u.search,
          "仅用去除敏感参数的公开原文网址"
        );
        url = ` <a href="${text(u.href)}" rel="noreferrer noopener" target="_blank">查看原文 ↗</a>`;
      }
      return `<li id="s${i + 1}"><b>${kinds[s.kind]}</b>　${text(s.note)}${url}</li>`;
    })
    .join("");
  const refs = (ids) => {
    check(
      Array.isArray(ids) &&
        ids.length &&
        ids.every((i) => Number.isInteger(i) && i > 0 && i <= sources.length),
      "请核对非空来源序号"
    );
    return ids.map((i) => `<a class="ref" href="#s${i}" aria-label="来源 ${i}">[${i}]</a>`).join("");
  };
  const money = {
    rent: r.due,
    profit: r.profit,
    cap: r.cap,
    breakEven: r.be,
    goal: r.goal,
    more: r.more,
    orders: r.orders,
    beOrders: r.beOrders,
    goalOrders: r.goalOrders,
    need: r.flow?.need,
    payback: r.flow?.payback
  };
  const prose = (s) =>
    text(s).replace(/\[\[(\w+)\]\]/g, (_, k) => {
      check(present(money[k]), "没有可核实的指标 " + k);
      return `<strong>${fmt(money[k])}</strong>`;
    });
  check(
    Array.isArray(d.checks) &&
      d.checks.length &&
      d.checks.every((c) => typeof c.status === "string" && Object.hasOwn(checks, c.status)),
    "必须核对开业约束"
  );
  check(typeof d.decision === "string" && Object.hasOwn(decisions, d.decision), "请选择评估动作");
  const block = d.checks.some((c) => c.status === "blocked");
  const unknown = d.checks.some((c) => c.status === "unknown");
  const decision = d.decision;
  check(!block || d.decision === "stop", "存在开业硬伤，请改为 stop 并重新核对行动建议");
  if (decision === "review")
    check(
      !unknown &&
        !r.warnings.length &&
        present(r.profit, p.target, r.goal) &&
        r.profit >= p.target &&
        r.flow &&
        d.cases?.some((c) => {
          const alt = finance.run({ ...p, ...c.changes });
          return present(alt.profit) && alt.profit < r.profit;
        }) &&
        peers &&
        json(peers).peers?.some((s) => s.daily > 0),
      "有待核条件、经营风险或缺少压力测试，不能进入投资复核"
    );
  check(d.findings?.length && d.actions?.length, "请补充经营判断与验证动作");
  const limitations = unknown ? "关键条件待核实，先不签约。" : "";
  const cards = [
    [r.due == null ? "月租下限" : "月租", r.due ?? (r.base > 0 ? r.base : null), "元"],
    ["使用面积月租", r.perArea, "元/㎡"],
    ["面积使用率", r.usableRate, "%"],
    ["保本月收入", r.be, "元"],
    ["月经营结余", r.profit, "元"],
    ["达标租金上限", r.cap, "元"]
  ].filter(([, v]) => v != null);
  const sections = [];
  const section = (id, title, body) => sections.push({ id, title, body });
  section(
    "decision",
    "选址判断",
    `<div class="decision ${block ? "stop" : ""}">
    <h2>${decisions[decision]}</h2><p class="lead">${prose(d.reason)} ${refs(d.refs)}</p>
    ${block ? "<b>开业条件已确认不满足，以下测算仅供评估替代方案。</b>" : limitations ? `<b>${limitations}</b>` : ""}</div>
    <dl class="metrics">${cards.map(([h, v, u]) => `<div><dt>${h}</dt><dd>${fmt(v)}<small>${present(v) ? u : ""}</small></dd></div>`).join("")}</dl>
    <h3>下一步</h3><ol class="actions">${d.actions.map((a) => `<li>${prose(a)}</li>`).join("")}</ol>`
  );
  section(
    "checks",
    "开业条件",
    d.checks
      .map(
        (c) =>
          `<article><h3>${text(c.item)} <span class="${c.status}">${checks[c.status]}</span></h3><p>${prose(c.note)} ${refs(c.refs)}</p></article>`
      )
      .join("")
  );
  if (d.photos?.length)
    section(
      "visual",
      "现场与动线",
      `<div class="gallery">${d.photos
        .map(
          (ph) =>
            `<figure><img loading="lazy" alt="${text(ph.caption)}" src="${image(path.resolve(dir, ph.path))}"><figcaption>${text(ph.caption)} ${refs(ph.refs)}</figcaption></figure>`
        )
        .join("")}</div>`
    );
  section(
    "analysis",
    "经营与选址依据",
    d.findings
      .map(
        (f) => `<article><h3>${text(f.title)}</h3>
    <p>${prose(f.observation)} ${refs(f.refs)}</p><p class="judgment">${prose(f.impact)}</p></article>`
      )
      .join("") + `<h3>什么会改变判断</h3><p>${prose(d.challenge)}</p>`
  );
  if (peers) section("peers", "可比门店", peerView(peers, d.enterprise, p));
  const params = Object.keys(labels)
    .filter((k) => p[k] != null)
    .map((k) => `<div><dt>${labels[k]}</dt><dd>${fmt(p[k])}</dd></div>`)
    .join("");
  section(
    "terms",
    "报价与测算依据",
    `<h3>${modes[p.mode]} · ${units[p.unit]}</h3><p>${text(d.basis)} ${refs(d.basisRefs)}</p>
    ${
      d.channels
        ? table(
            ["渠道", "月收入", "月变动成本"],
            d.channels.map((c) => [text(c.name), fmt(c.sales), fmt(c.volumeCost)])
          )
        : ""
    }
    <dl class="params">${params}</dl>${p.ramp ? `<p>逐月收入相对正常月（%）　${p.ramp.map(fmt).join(" / ") || "首月即稳定"}，余月按 100% 计算。</p>` : ""}`
  );
  section(
    "model",
    "经营门槛与回收",
    results(finance, p, r, true) +
      `<p class="sub">正常付租月按首年价格。若未提供完整现金流条件，仅展示有依据的门槛。经营结余为收入扣变动成本、固定人工、其他固定费用、物业及租金后的金额，未计折旧、融资及所得税。</p>`
  );
  for (const c of d.cases ?? []) check(c.changes && Object.keys(c.changes).length, "缺少情景调整参数");
  const cases = [
    { name: "原评估", reason: "上列测算依据", refs: d.basisRefs, changes: {} },
    ...(d.cases ?? [])
  ];
  if (cases.length > 1)
    section(
      "compare",
      "备选条件与压力测试",
      table(
        ["情景（元）", "月收入", "月租", "保本月收入", "月结余", "资金峰值", "回本月"],
        cases.map((c) => {
          const q = { ...p, ...c.changes },
            v = finance.run(q);
          return [
            text(c.name),
            fmt(q.sales),
            fmt(v.due),
            fmt(v.be),
            fmt(v.profit),
            fmt(v.flow?.need),
            v.flow && v.flow.payback === null ? "租期内未回收" : fmt(v.flow?.payback)
          ];
        })
      ) +
        cases
          .slice(1)
          .map((c) => `<p><b>${text(c.name)}</b>　${text(c.reason)} ${refs(c.refs)}</p>`)
          .join("")
    );
  section("sim", "调整假设", simulator(p));
  section(
    "sources",
    "证据与口径",
    `<ol class="sources">${evidence}</ol><details><summary>查看计算口径</summary>
    <p>月租按合同模式计算，平方米日租按计租面积 × 365 ÷ 12 折算。租金上限为租前结余减目标，负值代表免租也不达标。扣点按同口径月收入计算。</p>
    <p>先从收入中扣除随销量变化的成本，贡献毛益再覆盖固定支出与租金。保底取高同时满足两条门槛。日均单量按折后单均与营业天数向上取整。安全边际为收入高于保本线的差额占收入比例。</p>
    <p>现金流以签约为起点，开办投入和押金先支出。全免租期仍付物业及固定成本。底租按租约周年复利调整，按约定周期期初付，超额扣点当月结清。收入与其他成本按月结算。末月收回押金及期末净额。回本为累计月末余额转为非负且后续月末不再转负的月份。未折现，未计融资及所得税。企业增量另扣老店贡献损失和新增总部支出。</p></details>`
  );
  const nav = sections
    .map((s, i) => `<a href="#${s.id}"><small>${String(i + 1).padStart(2, "0")}</small>${s.title}</a>`)
    .join("");
  const logo = image(path.join(__dirname, "../assets/smedc-seahorse.png"));
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <title>${text(d.site)} · 选址报告</title><style>${asset("brand.css")}${asset("report.css")}</style></head>
    <body><aside><div class="brand"><img alt="" src="${logo}">企业智脑 <small>SMEDC</small></div><nav>${nav}</nav></aside><main>
    <header><div class="meta">${text(d.enterprise)}　 /　餐饮选址报告　 /　${text(d.date)}</div><h1>${text(d.site)}</h1><p>${text(d.address)}</p></header>
    ${sections.map((s) => `<section id="${s.id}">${s.id === "decision" ? "" : `<h2>${s.title}</h2>`}${s.body}</section>`).join("")}</main>
    <script type="application/json" id="params">${JSON.stringify(p).replaceAll("<", "\\u003c")}</script>
    <script>${asset("finance.js")}\n${asset("results.js")}\n${asset("simulator.js")}</script></body></html>`;
  return { html, decision, r };
}
if (require.main === module) {
  try {
    const [file, out] = process.argv.slice(2);
    check(file && out, "用法 node scripts/report.cjs 输入.json 输出.html 或 --check");
    if (out === "--check") {
      const d = json(file),
        p = inputs(d);
      const assessment = finance.run(p);
      assessment.cases = (d.cases ?? []).map((c) => ({
        name: c.name,
        ...finance.run({ ...p, ...c.changes })
      }));
      console.log(JSON.stringify(assessment, (k, v) => (v === Infinity ? "无解" : v), 2));
    } else {
      const { html, decision } = build(file);
      check(path.extname(out).toLowerCase() === ".html", "请生成 HTML");
      fs.writeFileSync(out, html, { flag: "wx", mode: 0o600 });
      console.log(decision, out);
    }
  } catch (e) {
    console.error(e.message);
    process.exitCode = 1;
  }
}
module.exports = build;
