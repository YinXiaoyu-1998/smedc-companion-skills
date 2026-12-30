"use strict";
const {nodes, rows, highlights, facts} = graph;
const $ = id => document.getElementById(id);
const dialog = document.querySelector("dialog"), stack = [];
const esc = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
const fmt = value => Number(value).toLocaleString("zh-CN", {maximumFractionDigits: 2});
const display = node => node.growth ? fmt(Number(node.value)*100)+"%" : fmt(node.value)+" "+node.unit;
for (const token of document.querySelectorAll(".inline")) token.textContent = display(nodes[token.dataset.key]);
const metric = (key, extra="") => {
  const n = nodes[key];
  return '<button class="metric" data-key="'+esc(key)+'"><span>'+esc(n.label)+'</span><strong>'+esc(display(n))+'</strong>'+extra+'</button>';
};
const buttons = facts.length ? [...new Set([...facts,...highlights.filter(k=>nodes[k].op==="parameter")])] : highlights;
$("summary").innerHTML = buttons.map(k => metric(k, "<small>"+esc(nodes[k].scope)+"</small>")).join("");
const methods = {
  record:"原始记录或授权汇总", hour_sum:"各段秒数合计 ÷ 3,600", sum:"相同范围逐项相加", divide:"分子 ÷ 分母",
  subtract:"第一项 − 第二项", multiply:"数量 × 对应单位值", hours:"实际秒数 ÷ 3,600",
  parameter:"建议参数 · 依据见下方", distinct:"按门店、营业日、渠道和单头去重", round:"按服务金额精度四舍五入"
};
const size = 20;
function pager(element, page, length, go) {
  const pages = Math.ceil(length/size);
  element.innerHTML = pages < 2 ? "" : '<button '+(page===0?"disabled":"")+'>上一页</button><span aria-live="polite">'+
    (page+1)+' / '+pages+'</span><button '+(page+1===pages?"disabled":"")+'>下一页</button>';
  if (pages > 1) {
    element.firstElementChild.onclick = () => go(page-1);
    element.lastElementChild.onclick = () => go(page+1);
  }
}
function paint(page=0) {
  const query = $("filter").value.trim().toLowerCase();
  const filtered = rows.filter(r => r.scope.toLowerCase().includes(query));
  const field = $("sort").value || "day";
  filtered.sort((a,b) => a[field].localeCompare(b[field], "zh-CN"));
  const bars = filtered.map(r => r.metrics.find(k => ["人时营业额", "人时销售额"].includes(nodes[k].label)));
  const max = bars.reduce((best,k) => k ? Math.max(best, Math.abs(Number(nodes[k].value))) : best, 1);
  $("rows").innerHTML = filtered.slice(page*size,page*size+size).map((r,i) => {
    const bar = bars[page*size+i];
    const title = (r.period==="current."?"本期":"对照期")+" · "+r.scope+(r.partial?" · 已核实小计":"");
    const chart = bar ? metric(bar, '<i style="width:'+100*Math.abs(Number(nodes[bar].value))/max+'%"></i>') : "";
    return '<div class="row"><h3>'+esc(title)+'</h3><div class="metrics">'+chart+
      r.metrics.filter(k=>k!==bar).map(k => metric(k)).join("")+'</div></div>';
  }).join("") || "<p>没有匹配的记录，请调整筛选。</p>";
  pager($("pages"),page,filtered.length,next => {paint(next); $("filter").focus();});
}
$("filter").oninput = $("sort").onchange = () => paint();
paint();

function show(restore=false) {
  const state = stack.at(-1), n = nodes[state.key];
  $("back").disabled = stack.length===1;
  const records = (n.records||[]).map(value => "<p>"+esc(value)+"</p>").join("");
  $("detail").innerHTML = '<small>'+esc(n.scope)+'</small><h2 id="heading" tabindex="-1">'+esc(n.label)+
    '</h2><strong class="answer">'+esc(display(n))+'</strong><p>'+methods[n.op]+'</p>'+
    '<small>原值 '+esc(n.value)+" "+esc(n.unit)+'</small>'+records+
    '<p class="source">'+esc(n.source || "")+'</p>'+
    (n.inputs.length>size ? '<input type="search" id="find" aria-label="查找直接组成" placeholder="查找记录、名称、日期" value="'+esc(state.query)+'">' : "")+
    '<p id="subtotal" role="status"></p><div id="children"></div><div id="steps"></div><p class="source">来源版本 · '+esc(n.version)+'</p>';
  function list() {
    const matches = n.inputs.filter(k => [nodes[k].label,nodes[k].source,nodes[k].scope,...(nodes[k].records||[])].join(" ").toLowerCase().includes(state.query.toLowerCase()));
    const items = matches.slice(state.page*size,state.page*size+size);
    $("children").innerHTML = items.map(key => metric(key, "<small>"+esc(nodes[key].scope)+"</small>")).join("");
    const subtotal = n.op==="distinct" ? new Set(items.map(k=>nodes[k].key)).size :
      items.reduce((sum,k)=>sum+Number(nodes[k].value),0);
    $("subtotal").textContent = !matches.length && n.inputs.length ? "没有匹配记录" :
      n.inputs.length>size && ["sum","distinct","hour_sum"].includes(n.op) ?
        "本页 "+fmt(subtotal)+" "+n.unit+" · 完整合计 "+display(n)+" · 筛选命中 "+matches.length+" 条" : "";
    pager($("steps"),state.page,matches.length,next => {
      state.page=next; list(); ($("find") || $("heading")).focus();
    });
  }
  if ($("find")) $("find").oninput = event => {state.query=event.target.value; state.page=0; list();};
  list();
  const previous = restore && [...$("children").children].find(b => b.dataset.key===state.child);
  (previous || $("heading")).focus({preventScroll:true});
  dialog.scrollTop = restore ? state.scroll : 0;
}
let origin;
document.addEventListener("click", event => {
  const button = event.target.closest("[data-key]");
  if (!button) return;
  if (stack.length) Object.assign(stack.at(-1), {scroll:dialog.scrollTop, child:button.dataset.key});
  else { origin=button; dialog.showModal(); }
  stack.push({key:button.dataset.key, page:0, query:""});
  show();
});
$("back").onclick = () => { stack.pop(); show(true); };
$("close").onclick = () => dialog.close();
dialog.onclose = () => { stack.length=0; origin?.focus({preventScroll:true}); };
dialog.oncancel = event => { if (stack.length>1) {event.preventDefault(); $("back").click();} };
