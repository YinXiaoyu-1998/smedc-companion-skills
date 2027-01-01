"use strict";
const {nodes, rows, highlights, facts, review} = JSON.parse(document.getElementById("data").textContent);
const stores = new Map((review?.stores || []).map(s=>[s.store,s.name]));
const $ = id => document.getElementById(id);
const dialog = document.querySelector("dialog"), stack = [];
const esc = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
const formatter = new Intl.NumberFormat("zh-CN",{maximumFractionDigits:2});
const fmt = value => formatter.format(value);
const display = node => node.growth ? fmt(Number(node.value)*100)+"%" : fmt(node.value)+(node.unit==="%" ? "%" : " "+node.unit);
for (const token of document.querySelectorAll(".inline")) token.textContent = display(nodes[token.dataset.key]);
const metric = (key, extra="") => {
  const n = nodes[key];
  return '<button class="metric" data-key="'+esc(key)+'"><span>'+esc(n.label)+'</span><strong>'+esc(display(n))+'</strong>'+extra+'</button>';
};
const buttons = facts.length ? [...new Set([...facts,...highlights.filter(k=>nodes[k].op==="parameter")])] : highlights;
$("summary").innerHTML = buttons.map(k => metric(k, "<small>"+esc(nodes[k].scope)+"</small>")).join("");
const methods = {
  count:"逐行计数，含零金额行", percent:"所选品项金额 ÷ 全部品项净销售 × 100%",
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
  if (trialView) return departments(page);
  const query = $("filter").value.trim().toLowerCase();
  const filtered = rows.filter(r => (!review || selected(r)) && r.scope.toLowerCase().includes(query));
  const field = $("sort").value || "day";
  filtered.sort((a,b) => a[field].localeCompare(b[field], "zh-CN"));
  const singleScope = new Set(filtered.map(r=>r.store+"."+r.dept)).size===1;
  const bars = filtered.map(r => singleScope && !r.partial ? r.bar : null);
  const max = bars.reduce((best,k) => k ? Math.max(best, Math.abs(Number(nodes[k].value))) : best, 1);
  $("rows").innerHTML = filtered.slice(page*size,page*size+size).map((r,i) => {
    const bar = bars[page*size+i];
    const title = (r.period==="current."?"本期":"对照期")+" · "+r.scope+(r.partial?" · 已核实小计":"");
    const chart = bar ? metric(bar, '<i style="width:'+100*Math.abs(Number(nodes[bar].value))/max+'%"></i>') : "";
    return '<div class="row"><h3>'+esc(title)+'</h3>'+(r.note ? '<p class="source">'+esc(r.note)+'</p>' : "")+'<div class="metrics">'+chart+
      r.metrics.filter(k=>k!==bar).map(k => metric(k)).join("")+'</div></div>';
  }).join("") || "<p>没有匹配的记录，请调整筛选。</p>";
  pager($("pages"),page,filtered.length,next => {paint(next); $("filter").focus();});
}
$("filter").oninput = $("sort").onchange = () => paint();
const inline = k => nodes[k] ? '<button class="value" data-key="'+esc(k)+'" aria-label="'+
  esc(nodes[k].scope+" · "+nodes[k].label+" "+display(nodes[k]))+'">'+esc(display(nodes[k]))+'</button>' : "—";
const states = {formal:"正式归属", accepted:"本期采纳", blocked:"阻断", conflict:"判断冲突", excluded:"单列", unresolved:"未解"};
const stages = {paired:"正工时", unpaired:"未配正工时", pending:"待核单", excluded:"费用或排除", unresolved:"未解"};
function outcome(r) {
  const state = states[r.state], stage = stages[r.stage];
  return [...new Set([state,stage,r.pending && "待核单"].filter(Boolean))].join(" · ");
}
function options(id, title, pairs) {
  const select = $(id);
  select.add(new Option(title,""));
  for (const [value,label] of new Map(pairs)) if (value) select.add(new Option(label,value));
  if (id==="bucket" && select.length<=2) select.hidden=true;
}
function table(columns, lines) {
  if (!lines.length) return "<p>没有匹配的记录，请调整筛选。</p>";
  return "<table><thead><tr>"+columns.map(c=>"<th scope='col'>"+c+"</th>").join("")+
    "</tr></thead><tbody>"+lines.map(line=>"<tr>"+line.map((v,i)=>'<td data-label="'+columns[i]+'">'+v+"</td>").join("")+"</tr>").join("")+"</tbody></table>";
}
function summary(review) {
  const fields = ["formal","candidate","verified","paired"];
  $("funnel").innerHTML = '<div class="base">品项净销售 '+inline("coverage.total")+" · "+inline("coverage.total.rows")+
    (nodes["coverage.hours"] ? "　已核工时 "+inline("coverage.hours") : "")+
    (Number(nodes["coverage.total.negative"].value)<0 ? "　正向 "+inline("coverage.total.positive")+"　冲销 "+inline("coverage.total.negative") : "")+
    '</div><div class="funnel">'+fields.map(field=>{
      const key="coverage."+field, percent=key+".percent";
      const share=Number(nodes[percent]?.value);
      const bar=share>=0 && share<=100 ? '<i style="width:'+share+'%"></i>' : "";
      return '<div><strong>'+esc(nodes[key].label)+'</strong>'+inline(percent)+bar+inline(key)+inline(key+".rows")+'</div>';
    }).join("")+"</div>";
  $("funnel").insertAdjacentHTML("beforeend",'<div class="breakdown">未解 '+inline("coverage.unresolved")+
    '　候选待核单 '+inline("coverage.pending")+'　待归属余额 '+inline("coverage.balance")+
    '　费用及排除 '+inline("coverage.excluded")+'　未配正工时 '+inline("coverage.unpaired")+'</div>');
  $("stores").innerHTML = table(["门店","已核工时","品项净额","正式归属","含本期判断","核单后","配正工时"],
    review.stores.map(s=>['<button class="jump" data-store="'+esc(s.store)+'">'+esc(s.name)+" ›</button>",inline(s.hours),
      ...["total",...fields].map(f=>inline(s.base+"."+f))]));
  const scenario=review.scenario;
  if (scenario) $("scenario").innerHTML='<h3>撤回影响金额最大的一组本期判断</h3><p>'+esc(scenario.title)+
    '</p><p>撤回「'+esc(scenario.product)+'」的 '+inline(scenario.effect)+' 后，该部门核单销售从 '+inline(scenario.after)+
    ' 变为 '+inline(scenario.without)+'。工时不变。'+esc(scenario.action)+'</p>';
}
function reviewRows(page=0) {
  const query=$("item").value.trim().toLowerCase(), status=$("status").value;
  const matches=review.lines.filter(k=>{
    const n=nodes[k], r=n.review;
    if (($("lineStore").value && $("lineStore").value!==r.store) || ($("channel").value && $("channel").value!==n.channel)) return false;
    if (status==="pending" && !r.pending) return false;
    if (status==="conflict" && !r.blocked && !["blocked","conflict"].includes(r.state)) return false;
    if (status==="formal" && !r.formal) return false;
    if (status && !["pending","conflict","formal",r.state,r.stage].includes(status)) return false;
    return !query || [n.label,n.source,n.scope,r.after,...n.records].join(" ").toLowerCase().includes(query);
  });
  $("matches").innerHTML=table(["品项与原行","门店与营业日","正式归属","本期判断","处置","品项销售"],
    matches.slice(page*size,page*size+size).map(k=>{
      const n=nodes[k], r=n.review;
      return [esc(n.label)+"<small>"+esc([n.code,n.sourceDepartment,"原行 "+n.source.split("#").at(-1)].filter(Boolean).join(" · "))+"</small>",
        esc(stores.get(r.store))+"<small>"+esc(r.day+(r.bucket==="day"?"":" · "+r.bucket))+"</small>",
        esc(r.before),esc(r.after),esc(outcome(r)),inline(k)];
    }));
  pager($("linePages"),page,matches.length,next=>{reviewRows(next);$("item").focus();});
}
let trialView = Boolean(review);
function selected(r) {
  return ["store","dept","day","bucket"].every(id=>!$(id).value || r[id]===$(id).value);
}
function departments(page=0) {
  const cells=review.departments.filter(selected);
  const full=!$("day").value && !$("bucket").value;
  const zero=cells.filter(c=>c.unpaired);
  const columns=["门店与部门","正式销售","新增","单列","待核单","核单后","实际工时","元/工时"];
  const fields=["before","added","removed","pending","after","hours","rate"];
  $("periods").innerHTML=(full && cells.length ? '<h3>期间合计</h3><p class="source">人时销售只合并全期可比的部门记录。选择营业日可查看单日核算条件。</p>'+
    table(columns,review.periods.filter(selected).map(r=>[esc(r.name)+"<small>"+esc(r.department)+"</small>",...fields.map(k=>inline(r[k]))])) : "")+
    (zero.length ? '<h3>先核对出品与支援</h3>'+zero.map(r=>'<p>'+esc(r.scope)+'　'+inline(r.after)+' · '+
      (r.hours ? inline(r.hours) : "工时缺失")+'</p>').join("")+
      '<p class="source">由店长在下次排班前对照出品记录、借调分配和当日日结。销售留在原组，暂停人效比较。</p>' : "")+
    "<h3>逐日核算</h3>";
  if (!review.departments.length) {
    $("rows").innerHTML="<p>没有可核实的部门组，请查看正式原值与归属复核明细。</p>";
    return;
  }
  const labels={after:"核单后试算销售",hours:"实际投入",rate:"试算人时销售额",orders:"试算涉及订单",orderRate:"试算人时单量"};
  $("rows").innerHTML=cells.slice(page*size,page*size+size).map(r=>'<div class="row"><h3>'+esc(r.scope)+'</h3>'+
    (r.note ? '<p class="source">'+esc(r.note)+'</p>' : "")+
    '<div class="metrics">'+Object.keys(labels).map(k=>r[k] ? metric(r[k]) : '<div class="empty"><span>'+labels[k]+'</span><strong>—</strong></div>').join("")+
    '</div><div class="breakdown">正式 '+inline(r.before)+'　新增 '+inline(r.added)+'　单列 '+inline(r.removed)+
    '　另有候选待核单 '+inline(r.pending)+'</div></div>').join("") || "<p>没有匹配的记录，请重置筛选。</p>";
  pager($("pages"),page,cells.length,next=>{departments(next);$("rows").focus();});
}
function view(useTrial) {
  trialView=useTrial;
  $("listTools").hidden=useTrial;
  $("periods").hidden=!useTrial;
  for (const b of $("views").children) b.setAttribute("aria-pressed",String(useTrial===(b.dataset.view==="trial")));
  paint();
}
function setup() {
  summary(review);
  const all=[...rows,...review.departments];
  options("store","全部门店",stores);
  options("lineStore","全部门店",stores);
  options("day","全部营业日",all.map(r=>[r.day,r.day]).sort());
  options("dept","全部部门",all.map(r=>[r.dept,r.department]));
  options("bucket","全部时段",all.map(r=>[r.bucket,r.bucket==="day"?"全天":r.bucket]));
  options("channel","全部渠道",review.lines.map(k=>[nodes[k].channel,nodes[k].channel]));
  $("rows").tabIndex=-1;
  for (const id of ["store","day","dept","bucket"]) $(id).onchange=()=>paint();
  for (const id of ["lineStore","channel","status","item"]) $(id).oninput=()=>reviewRows();
  for (const button of $("views").children) button.onclick=()=>view(button.dataset.view==="trial");
  function clear() {
    for (const id of ["store","day","dept","bucket","filter","sort"]) $(id).value="";
  }
  for (const button of document.querySelectorAll("[data-store]")) button.onclick=()=>{
    clear(); $("store").value=button.dataset.store; view(true); $("store").focus(); $("analysis").scrollIntoView();
  };
  $("reset").onclick=()=>{clear();paint();};
  view(true);
  reviewRows();
}

if (review) setup(); else paint();

function show(restore=false) {
  const state = stack.at(-1), n = nodes[state.key];
  $("back").disabled = stack.length===1;
  const records = (n.records||[]).map(value => "<p>"+esc(value).replace(/([a-f0-9]{64})/g, '<small class="ref">$1</small>')+"</p>").join("");
  $("detail").innerHTML = '<small>'+esc(n.scope)+'</small><h2 id="heading" tabindex="-1">'+esc(n.label)+
    '</h2><strong class="answer">'+esc(display(n))+'</strong><p>'+methods[n.op]+'</p>'+
    '<small>原值 '+esc(n.value)+" "+esc(n.unit)+'</small>'+records+
    (n.review ? '<p>'+esc(n.review.before+" → "+n.review.after+" · "+outcome(n.review))+'</p>' : "")+
    (n.source ? '<p class="source">'+esc(n.source)+'</p>' : "")+
    (n.key ? '<p class="source">去重标识 · '+esc(n.key)+'</p>' : "")+
    (n.related ? '<h3>'+(n.review ? "对照原行" : "同范围核对")+'</h3><div class="metrics">'+
      n.related.map(k=>metric(k)).join("")+'</div>'+(n.inputs.length ? '<h3>原始组成</h3>' : "") : "")+
    (n.inputs.length>size ? '<input type="search" id="find" aria-label="查找直接组成" placeholder="查找记录、名称、日期" value="'+esc(state.query)+'">' : "")+
    '<p id="subtotal" role="status"></p><div id="children"></div><div id="steps"></div><p class="source">来源版本 · '+esc(n.version)+'</p>';
  function list() {
    const matches = !state.query ? n.inputs : n.inputs.filter(k => [nodes[k].label,nodes[k].source,nodes[k].scope,...(nodes[k].records||[])].join(" ").toLowerCase().includes(state.query.toLowerCase()));
    const items = matches.slice(state.page*size,state.page*size+size);
    $("children").innerHTML = items.map(key => metric(key, "<small>"+esc(nodes[key].scope)+"</small>")).join("");
    $("subtotal").textContent = !matches.length && n.inputs.length ? "没有匹配记录" :
      n.inputs.length>size ? "筛选命中 "+matches.length+" 条 · 完整合计 "+display(n)+"（筛选不改变合计）" : "";
    pager($("steps"),state.page,matches.length,next => {
      state.page=next; list(); ($("find") || $("heading")).focus();
    });
  }
  if ($("find")) $("find").oninput = event => {state.query=event.target.value; state.page=0; list();};
  list();
  const previous = restore && [...$("detail").querySelectorAll("[data-key]")].find(b => b.dataset.key===state.child);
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
