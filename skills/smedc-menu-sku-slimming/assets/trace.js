// Keys describe source relationships, never displayed amounts.
const $=id=>document.getElementById(id), dialog=$('trace-panel'), view=$('trace-view'), stack=[];
const e=v=>String(v??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const fmt=(v,dp=2)=>v==null?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:dp});
const yuan=v=>v==null?'—':Number(v).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:6})+' 元';
const pct=v=>v==null?'—':fmt(v*100,3)+'%';
const row=(k,t,v,h='')=>'<button type="button" class="step" data-go="'+e(k)+'"><span>'+e(t)+(h?'<small>'+e(h)+'</small>':'')+'</span><b>'+e(v)+' ›</b></button>';
const line=(t,v)=>'<div class="datum"><span>'+e(t)+'</span><b>'+e(v)+'</b></div>';
const note=t=>'<p>'+e(t)+'</p>';
const title=(t,v='',h='')=>'<h2 tabindex="-1">'+e(t)+'</h2><div class="result">'+e(v)+'</div>'+(h?note(h):'');
const origin=v=>({store:'门店',headquarters:'总部',group_store:'集团指定门店',group:'集团通用'}[v]||'门店');
const {orders,lines,excluded,cards,hashes}=data._trace;
const s=data.summary,ps=data.products,byId=new Map(ps.map((p,i)=>[p.id,i])),decision=data._decision||{};
const prod=ps.map(()=>[]),ticket=orders.map(()=>[]);
lines.forEach(([p,o],i)=>{prod[p].push(i);if(o!=null)ticket[o].push(i)});
const seq=a=>a.map((_,i)=>i),all=seq(ps),heads=seq(orders),sales=seq(lines);
const sum=(a,f)=>a.reduce((acc,x)=>acc+Number(f(x)||0),0);
const unit=(v,u)=>v==null?'—':fmt(v,6)+' '+(u||'');
const ref=x=>{const [i,n]=String(x).split('#');return n&&hashes[i]?hashes[i]+' #'+n:x};
const source=x=>String(x||'').split('#').at(-1);
const product=(i,field='product',amt)=>row(field+':'+i,ps[i].label,amt??yuan(ps[i].revenue),'SKU '+ps[i].sku+' · '+unit(ps[i].qty,ps[i].unit));
const lookup=new Map(), count=ids=>new Set(ids.map(i=>lines[i][1]).filter(x=>x!=null));
const make=(k,t,ids,kind='sale',v=null,desc='')=>{lookup.set(k,{t,ids,kind,desc});return row(k,t,v??fmt(ids.length)+(kind==='order'?' 桌':kind==='product'?' 个':' 行'),desc)};
let refreshList;
const list=(a,ids,fn,day,search)=>{
 if(!ids.length)return note('当前范围暂无记录。');
 const days=day?[...new Set(ids.map(day).filter(Boolean))].sort():[];
 let html='';
 if(days.length>1)html+='<label>营业日　<select id="trace-day"><option value="">整期</option>'+days.map(d=>'<option '+(d===a.day?'selected':'')+'>'+e(d)+'</option>').join('')+'</select></label>';
 if(search)html+='<input type="search" id="trace-query" placeholder="搜索品名、规格或编码" aria-label="搜索品名、规格或编码" value="'+e(a.query)+'">';
 const results=()=>{
  const query=a.query.trim().toLowerCase();
  const items=ids.filter(i=>(!a.day||day(i)===a.day)&&(!query||search(i).toLowerCase().includes(query)));
  const pages=Math.ceil(items.length/20);
  const label=items.length?'共 '+items.length+' 条':'没有匹配的记录';
  let body='<div class="pg"><small role="status">'+label+'</small>';
  if(a.query||a.day)body+='<button type="button" id="trace-reset">清除筛选</button>';
  body+='</div>'+items.slice(a.page*20,a.page*20+20).map(i=>fn(i)).join('');
  if(pages>1)body+='<div class="pg">'+(a.page?'<button data-page="-1">上一页</button>':'<span></span>')+'<small>'+(a.page+1)+' / '+pages+'</small>'+(a.page+1<pages?'<button data-page="1">下一页</button>':'')+'</div>';
  return body;
 };
 // Leave native inputs mounted throughout Chinese composition and caret changes.
 refreshList=()=>{a.page=0; $('trace-results').innerHTML=results()};
 return html+'<div id="trace-results">'+results()+'</div>';
};
const skuList=(a,ids)=>list(a,ids,i=>product(i),null,i=>[ps[i].label,ps[i].sku,ps[i].section].join(' '));
const salesList=(a,ids)=>list(a,ids,i=>{const [p,o,d,r,q,v]=lines[i];return row('sale:'+i,d+' · '+ps[p].label,yuan(v),'来源行 '+source(r)+' · '+unit(q,ps[p].unit))},i=>lines[i][2],i=>ps[lines[i][0]].label+' '+ps[lines[i][0]].sku);
const orderList=(a,ids)=>list(a,ids,i=>row('order:'+i,orders[i][0]+' · 头单记录 '+source(orders[i][1]),ticket[i].length+' 行', [...new Set(ticket[i].map(j=>ps[lines[j][0]].label))].join('、')||'无入选品项'),i=>orders[i][0]);
const filters=[['revenue','结构营业额',yuan(s.revenue)],['profit','配方毛利额',yuan(s.profit)],['margin','毛利率',pct(s.margin)],['coverage','成本覆盖',pct(s.coverage)],['orders','有效桌数',unit(s.orders,'桌')],['perPerson','人均消费',yuan(s.perPerson)],['rows','入选明细',unit(lines.length,'行')],['skuCount','全部规格',ps.length],['abc','双维 ABC',ps.filter(p=>p.abc).length],['pairs','同桌搭配', '查两道菜'],['meals','餐段与八人桌','按板块'],['excluded','排除记录',excluded.length],['unknown','人数待核',s.unverifiedPeopleOrders]];
function recipeEvidence(info){
 if(!info)return '';
 const c=info.rejectedCard;
 return (info.candidateName?line('有冲突的菜单候选，仅备查',[info.candidateName,info.candidateSpec].filter(Boolean).join(' · ')):'')+
 (info.evidence ? line(info.period?'本期换算依据':'换算来源',info.evidence)+
   line('适用范围',data.store+' · '+data.start+' 至 '+data.end)+line('计量', (info.fromUnit||'—')+' → '+(info.toUnit||'—')):'')+
   (c?line('已拒配方，仅备查',[c.dishName,c.spec,c.version,c.sourceRef].filter(Boolean).join(' · ')):'');
}
const netProducts = [...ps,...(data.netOnlyProducts||[])];
function netBridge(a,i){
 const p=netProducts[i], b=p||s;
 const ids=p?(prod[i]||[]):sales;
 const adjustments=seq(excluded).filter(j=>excluded[j][9]&&(!p||excluded[j][9].product===i));
 return title((p?p.label:'堂食单点')+' · 净收入',yuan(b.netIncome),'净销售额加上折扣等收入调节。退菜是否退料无法从收银记录确认，以下为两种配方成本试算。')+
 line('净销量（不含赠送）',b.netQty==null?'按单位分列或待核':unit(b.netQty,b.netUnit))+
 line('退菜数量与收入',unit(b.returnQty,b.netUnit)+' · '+yuan(b.returnIncome))+
 line('赠送数量与收入',unit(b.giftQty,b.netUnit)+' · '+yuan(b.giftIncome))+
 line('净销售额',yuan(b.netRevenue))+line('折扣等收入调节',yuan(b.incomeAdjustment))+
 line('退菜冲减成本时贡献',yuan(b.netIncome)+' − '+yuan(b.netExpense)+' = '+yuan(b.netProfit))+
 line('退菜不退料时贡献',yuan(b.netIncome)+' − '+yuan(b.retainedExpense)+' = '+yuan(b.retainedProfit))+
 (!p?line('已归属商品净收入',yuan(s.assignedIncome))+line('待归属销售',yuan(s.unassignedSaleIncome))+
 line('待归属退菜及退款',yuan(s.unassignedReturnIncome))+line('明确费用',yuan(s.feeIncome))+
 line('其他已分类项目',yuan(s.classifiedIncome))+line('未解释差额',yuan(s.reconciliationDifference))+
 (data.unreconciledOrders||[]).map(o=>line(o.day+' · '+o.ref,yuan(o.difference))).join('')+
 row('orders','订单菜品收入',yuan(s.orderIncome),'菜品净收入 + 明确费用 + 其他已分类项目 + 未解释差额')+row('netSkus','逐规格核对','查看'):'')+
 make('net-sales-'+i,'正价销售明细',ids,'sale',yuan(b.revenue))+
 note('以下退赠及其他调节行不计入正价结构。')+
 list(a,adjustments,j=>{const [d,r,,name,,,,income,,x]=excluded[j];return row('out:'+j,({pending:'待归属 · ',fee:'费用 · ',other:'其他 · '}[x.category]||'')+x.event+' · '+name,yuan(income),d+' · 原行 '+source(r))},j=>excluded[j][0]);
}
function screen(a){
 const [k,id,sub]=a.id.split(':'), i=Number(id),p=ps[i];
 if(k==='net')return netBridge(a,i);
 if(k==='netSkus')return title('逐规格净收入',yuan(s.assignedIncome),'待归属冲销仅计入菜品净收入。')+
 list(a,seq(netProducts).filter(j=>netProducts[j].netIncome!=null),j=>row('net:'+j,netProducts[j].label,yuan(netProducts[j].netIncome),'SKU '+netProducts[j].sku),null,j=>netProducts[j].label+' '+netProducts[j].sku);
 if(lookup.has(a.id)){
  const {t,ids,kind,desc}=lookup.get(a.id);
  return title(t,'',desc)+(kind==='order'?orderList(a,ids):kind==='product'?skuList(a,ids):salesList(a,ids))
 }
 if(k==='index')return title('核对指标与原件')+filters.filter(f=>f[2]!=null&&f[2]!=='—').map(f=>row(...f)).join('')+(decision.title?row('decision',decision.title,'查看依据'):'');
 if(k==='skuCount'||k==='recognitionCount')return title('规格与认知菜',ps.length+' 个规格',s.recognitionCount!=null?'按同款规格归并为 '+s.recognitionCount+' 道认知菜。':'')+skuList(a,all);
 if(k==='rows')return title('入选销售明细',lines.length+' 行')+salesList(a,sales);
 if(k==='orders')return title('有效桌数',unit(s.orders,'桌'),'同店按营业日和订单去重，桌内多行只计一桌。')+orderList(a,heads);
 if(k==='unknown')return title('人数待核')+orderList(a,heads.filter(j=>orders[j][3]==null));
 if(k==='perPerson'||k==='avgDishes'){
  const keys=heads.filter(j=>orders[j][3]!=null&&orders[j][4]!=null);
  return k==='perPerson'?title('人均消费',yuan(s.perPerson),yuan(s.peopleIncome)+' ÷ '+sum(keys,j=>orders[j][3])+' 人')+make('personscope','同一组头单收入与人数',keys,'order')+row('unknown','另核人数',s.unverifiedPeopleOrders+' 桌'):
   title('桌均道数',fmt(s.avgDishes,4),sum(ticket,ids=>new Set(ids.map(j=>lines[j][0])).size)+' 个桌内去重规格 ÷ '+s.orders+' 桌')+row('orders','逐桌明细',s.orders);
 }
 if(k==='margin'||k==='profit'||k==='coverage'){
  const base=row('covered','可核销售额',yuan(s.coveredRevenue));
  if(k==='coverage')return title('成本覆盖率',pct(s.coverage),'有成本的折前金额 ÷ 结构营业额')+base+row('revenue','结构营业额',yuan(s.revenue))+make('missing','未能核算成本的品项',sales.filter(j=>lines[j][6]==null));
  return k==='profit'?title('毛利额',yuan(s.profit),'可核销售额 − 对应成本')+base+row('expense','对应成本',yuan(s.expense)):
   title('毛利率',pct(s.margin),'毛利额 ÷ 可核销售额')+row('profit','毛利额',yuan(s.profit))+base;
 }
 if(['revenue','expense','covered'].includes(k)){
  const field={revenue:'revenue',expense:'expense',covered:'coveredRevenue'}[k];
  const ids=all.filter(j=>ps[j][field]!=null&&ps[j].qty>0).sort((x,y)=>ps[y][field]-ps[x][field]);
  return title({revenue:'结构营业额',expense:'成本合计',covered:'可核销售额'}[k],yuan(s[field]),'按规格汇总，点开查看对应销售与配方。')+list(a,ids,j=>product(j,k==='expense'?'cost':k==='covered'?'eligible':'amount',yuan(ps[j][field])),null,j=>ps[j].label+' '+ps[j].sku)
 }
 if(k==='product'){
  const ids=prod[i],other=all.filter(j=>j!==i&&p.recognitionId&&ps[j].recognitionId===p.recognitionId);
  return title(p.label,'SKU '+p.sku,'SPU '+(p.spu||'—')+' · '+p.section+' · '+(p.saleState||''))+
  (p.netIncome!=null?row('net:'+i,'净收入与退赠调节',yuan(p.netIncome)):'')+
  row('amount:'+i,'折前销售额',yuan(p.revenue))+row('qty:'+i,'销售数量',unit(p.qty,p.unit))+row('daily:'+i,'日均销量',unit(p.daily,p.unit))+
  row('click:'+i,'点单桌数与点击率',unit(p.orders,'桌')+' · '+pct(p.penetration))+
  row('earn:'+i,'毛利额与毛利率',yuan(p.profit)+' · '+pct(p.margin))+row('cost:'+i,'配方成本',yuan(p.expense))+row('grade:'+i,'双维 ABC',p.abc||'查看依据')+
  (p.roleBasis?line('经营角色',p.roleBasis==='operator'?'经营者指定':'Agent 判断'):'')+
  (other.length?note('同一道认知菜的其他规格')+other.map(j=>product(j)).join(''):'');
 }
 if(['amount','qty','daily','click','eligible','cost','earn','grade'].includes(k)){
  const ids=prod[i],positive=ids.filter(j=>lines[j][4]>0),hit=[...count(positive)],valid=ids.filter(j=>lines[j][6]!=null);
  const related=row('product:'+i,'查看该规格全部指标',p.label);
  if(k==='daily')return title(p.label+' · 日均销售',unit(p.daily,p.unit),'销量 ÷ 已核营业日')+row('qty:'+i,'销量',unit(p.qty,p.unit))+line('已核营业日',s.observedDays)+related;
  if(k==='click')return title(p.label+' · 点击率',pct(p.penetration),unit(p.orders,'桌')+' ÷ '+unit(s.orders,'桌'))+make('hit-'+i,'去重后点单桌',hit,'order')+row('orders','全部有效桌',s.orders)+related;
  if(k==='earn')return title(p.label+' · 毛利',yuan(p.profit),'可核销售额减对应成本，除以可核销售额得毛利率 '+pct(p.margin))+row('eligible:'+i,'可核销售额',yuan(p.coveredRevenue))+row('cost:'+i,'配方成本',yuan(p.expense))+related;
  if(k==='grade')return title(p.label,p.abc||'未分档','营业额占比 '+pct(p.abcRevenueShare)+' · 毛利额占比 '+pct(p.profitShare))+row('amount:'+i,'营业额',yuan(p.revenue))+row('earn:'+i,'毛利额',yuan(p.profit))+row('abc','分档阈值与参评范围','核对')+related;
  if(k==='cost'){
   const groups=new Map();for(const j of valid){const key=lines[j][8]+'|'+lines[j][12];if(!groups.has(key))groups.set(key,[]);groups.get(key).push(j)}
   return title(p.label+' · 成本',yuan(p.expense),'按成本版本分组，销量 × 每销售单位成本')+[...groups.values()].map(g=>{const j=g[0],c=lines[j][8];return make('batch-'+j,'对应销量',g,'sale',unit(sum(g,l=>lines[l][4]),p.unit))+(c==null?line('来源单位成本',yuan(lines[j][12])):row('card:'+c,'原始成本卡',yuan(lines[j][12]),'本组成本 '+yuan(sum(g,l=>lines[l][6]))))}).join('')+
   (valid.length!==ids.length?make('no-'+i,'缺成本的销售行',ids.filter(j=>lines[j][6]==null)):'')+related
  }
  return title(p.label,k==='qty'?unit(p.qty,p.unit):yuan(k==='eligible'?p.coveredRevenue:p.revenue))+related+salesList(a,k==='eligible'?valid:ids);
 }
 if(k==='sale'){
  const [j,o,d,r,q,v,c,income,card,reason,name,spec,cost,kind,menuRow,info]=lines[i];
  const menu=info?.menu;
  const provenance=info?(menu?line('菜单来源',origin(menu.source)+' · '+(menu.day||'当前'))+line('菜单菜名',info.menuName)+line('菜单版本',menu.version)+line('菜单原行',menu.sourceRef)+line('距营业日（天）',info.menuDelta):'')+
    (info.lineCost!=null?line(info.period?'销量 × 本期换算 × 单位成本':'销量 × 换算 × 单位成本',q+' × '+info.conversion+' × '+cards[card].unitCost)+line('行成本原值',info.lineCost):''):line('门店菜单原行',menuRow);
  return title(name+' · '+(spec||'标准'),yuan(v),d+' · '+(kind||'品项'))+line('原始记录',ref(r))+line('数量',unit(q,ps[j].unit))+line('品项收入',yuan(income))+line('成本',yuan(c))+provenance+recipeEvidence(info)+row('product:'+j,'对应规格',ps[j].label)+
  (o!=null?row('order:'+o,'所在头单',source(orders[o][1])):'')+(card!=null?row('card:'+card,origin(cards[card].source)+'卡 · 每销售单位',yuan(cost),info?.costDelta!=null?'距营业日 '+info.costDelta+' 天':''):line('来源单位成本',yuan(cost)))+(reason?note(reason):'')
 }
 if(k==='order'){
  const [d,r,seg,n,c,why,raw]=orders[i];
  return title('头单记录 '+source(r),d+' · '+(seg||'全天'))+line('头单来源',ref(r))+line('记录人数',raw)+line('核算人数',n)+line('菜品收入',yuan(c))+(why?note(why):'')+note('本桌入选 '+ticket[i].length+' 行，去重后 '+new Set(ticket[i].map(j=>lines[j][0])).size+' 个规格。')+salesList(a,ticket[i])
 }
 if(k==='card'){
  const c=cards[i];
  return title(origin(c.source)+'成本卡',yuan(c.unitCost),data.costDate?'模拟快照 '+data.costDate:c.day||'按营业日选用的配方')+(c.source?line('配方依据',c.sourceRef)+line('卡片菜名',c.dishName)+line('卡片规格',c.spec)+line('配方名称',c.recipe)+line('单位成本原值',c.unitCost):'')+line('来源版本',c.version)+line('首行',c.sourceRow)+line('批次合计',yuan(c.total))+line('加工份数',c.portions)+line('其他成本',yuan(c.other))+(c.ingredients||[]).map((x,j)=>row('ingredient:'+i+':'+j,x.name,yuan(x.amount),x.sourceRow?'原行 '+x.sourceRow+' · 净料 '+unit(x.quantity,x.unit):'配方主料')).join('')
 }
 if(k==='ingredient'){
  const x=cards[i].ingredients[Number(sub)];
  return title(x.name,x.code)+line('成本卡原行',x.sourceRow)+line('净料',unit(x.quantity,x.unit))+line('毛料',unit(x.gross,x.unit))+line('基准单位毛料',unit(x.baseGross,x.baseUnit))+line('消耗金额',yuan(x.amount))+line('来源摘要',cards[i].version)
 }
 if(k==='excluded'){
  const reasons=[...new Set(excluded.map(x=>x[2]))];
  if(!id)return title('排除品项',excluded.length+' 行','按销售行首次命中的原因列示。')+reasons.map((v,j)=>{const g=excluded.filter(x=>x[2]===v);return row('excluded:'+j,v,g.length+' 行','销售金额 '+yuan(sum(g,x=>x[6]))) }).join('');
  return title(reasons[i])+list(a,seq(excluded).filter(j=>excluded[j][2]===reasons[i]),j=>{const [d,r,why,name,q,u,v]=excluded[j];return row('out:'+j,name,yuan(v),d+' · '+unit(q,u)+' · 原行 '+source(r))},j=>excluded[j][0],j=>excluded[j][3]+' '+excluded[j][8]);
 }
 if(k==='out'){
  const [d,r,why,name,q,u,v,inc,sku,x]=excluded[i];
  return title(name,yuan(v),why)+line('营业日',d)+line('来源记录',ref(r))+line('规格编码',sku)+line('销售数量',unit(q,u))+line('品项收入',yuan(inc))+
   (x?recipeEvidence(x)+line('实物数量',unit(x.quantity,u))+line('净销售额',yuan(x.sales))+line('换算倍数',x.conversion)+line('配方行成本',yuan(x.cost))+line('单头引用',x.orderRef)+
    (x.card!=null?row('card:'+x.card,'配方原件',yuan(cards[x.card].unitCost)):'')+
    (x.order!=null?row('order:'+x.order,'所在头单','查看'):''):'')
 }
 if(k==='abc'||k==='cc'){
  const ids=all.filter(j=>k==='cc'?ps[j].abc==='CC':!!ps[j].abc);
  return title('双维 ABC · '+(k==='cc'?'CC 规格':'参评规格'),ids.length+' 个','原占比达到 10% 的单品剔出求线样本，按原占比归档。')+['revenue','profit'].map((field,j)=>{
   const cut=data.abc?.[field]||{};
   return line(j?'毛利额基数':'营业额基数',yuan(cut.base))+line('A 线 / B 线',pct(cut.a)+' / '+pct(cut.b))+line('求线样本数',cut.n)+line('A 线 · 前 K 项合计 ÷ K ÷ 样本金额', [yuan(cut.h),cut.k??'—',yuan(cut.total)].join(' / '))+line('B 线','1 ÷ '+(cut.n||'—'))
  }).join('')+list(a,ids,j=>product(j,'product',ps[j].abc),null,j=>ps[j].label+' '+ps[j].sku)
 }
 if(k==='meals'){
  return title('餐段与板块')+list(a,seq(data.sectionSamples||[]).filter(j=>data.sectionSamples[j].demandOrders||data.sectionSamples[j].available),j=>{
   const m=data.sectionSamples[j];return row('meal:'+j,m.name,pct(m.penetration),(m.segment||'全天')+' · '+m.demandOrders+' / '+m.orders+' 桌')},null,j=>data.sectionSamples[j].name+' '+data.sectionSamples[j].segment);
 }
 if(k==='meal'){
  const m=data.sectionSamples[i],eligible=heads.filter(h=>!m.segment||orders[h][2]===m.segment),hits=eligible.filter(h=>ticket[h].some(j=>ps[lines[j][0]].section===m.name&&lines[j][4]>0));
  return title(m.name+' · '+(m.segment||'全天'),pct(m.penetration),m.demandOrders+' 桌 ÷ '+m.orders+' 桌')+make('segment-hit-'+i,'点过本板块',hits,'order')+make('segment-'+i,'同餐段有效桌',eligible,'order')+make('eight-'+i,'同餐段八人桌',eligible.filter(h=>Number(orders[h][3])===8),'order')+line('完整可售名册',m.rosterCount)+line('建议道数',m.recommendation)+line('去掉一桌后的范围',m.minimum==null?'—':m.minimum+' 至 '+m.maximum)
 }
 if(k==='section'||k==='band'){
  const item=(k==='section'?data.sections:data.bands)[i];
  const ids=all.filter(j=>ps[j].qty>0&&(k==='section'?ps[j].section===item.name:ps[j].price>0?item.name.startsWith((Math.ceil(ps[j].price/10)-1)*10+'–'):item.name.includes('零')));
  return title(item.name,yuan(item.revenue),'可核销量占比 '+pct(s.coveredQty?item.coveredQty/s.coveredQty:null)+' · 毛利贡献 '+pct(s.profit?item.profit/s.profit:null))+line('可核销售额',yuan(item.coveredRevenue))+line('毛利额',yuan(item.profit))+line('点单桌数',item.orders)+skuList(a,ids)
 }
 if(k==='pairs'){
  if(!id)return title('同桌搭配','选择一种规格')+list(a,all,j=>product(j,'pairs',unit(ps[j].orders,'桌')),null,j=>ps[j].label+' '+ps[j].sku);
  const hit=count(prod[i].filter(j=>lines[j][4]>0));
  const mates=new Map();for(const h of hit){for(const j of new Set(ticket[h].filter(l=>lines[l][4]>0).map(l=>lines[l][0]))){if(j!==i)mates.set(j,(mates.get(j)||[]).concat(h))}}
  if(sub)return title(p.label+' × '+ps[Number(sub)].label,unit(mates.get(Number(sub))?.length||0,'桌'))+orderList(a,mates.get(Number(sub))||[]);
  return title(p.label,unit(hit.size,'桌'),'同一桌重复下单只计一次。')+list(a,[...mates.keys()].sort((x,y)=>mates.get(y).length-mates.get(x).length),j=>row('pairs:'+i+':'+j,ps[j].label,mates.get(j).length+' 桌',pct(mates.get(j).length/hit.size)),null,j=>ps[j].label)
 }
 if(k==='team'){
  const t=decision.teams[i],inScope=group=>[...new Set(group.flatMap(id=>prod[byId.get(id)]||[]))].filter(j=>lines[j][4]>0);
  const leader=count(inScope(t.hero)),others=count(inScope(t.rest)),both=[...leader].filter(h=>others.has(h));
  if(t.both!=null&&t.both!==both.length)throw Error('方案桌数校验失败');
  return title(t.name+' · 联动',s.orders&&t.both!=null?pct(both.length/s.orders):'—',t.why)+
   make('co-'+i,'同点帅与至少一将',both,'order')+row('orders','全店有效桌',s.orders)+make('leader-'+i,'点过帅', [...leader],'order')+
   make('side-'+i,'只点将、未点帅',[...others].filter(h=>!leader.has(h)),'order')+
   make('alone-'+i,'点帅未点将',[...leader].filter(h=>!others.has(h)),'order')+make('neither-'+i,'两者均未点',heads.filter(h=>!leader.has(h)&&!others.has(h)),'order')+
   line('组合毛利率',pct(t.margin))+line('组合营业额占比',pct(t.share))+note('按认知菜归并，展开可核对各规格的销售与毛利。')+skuList(a,[...t.hero,...t.rest].map(id=>byId.get(id)));
 }
 if(k==='decision'){
  let html=title(decision.title||'业务依据','',decision.note);
  for(const [j,t] of (decision.teams||[]).entries())html+=row('team:'+j,t.name,pct(t.link),t.why);
  for(const [name,v] of (decision.fields||[]))html+=line(name,v);
  for(const [name,ids] of (decision.groups||[]).entries())html+=make('decision-'+name,ids[0],ids[1].map(x=>byId.get(x)).filter(x=>x!=null),'product');
  for(const [name,v] of Object.entries(data._targets||{}))html+=line(name,v);
  return html+row('meals','核对餐段与样本','查看')+row('skuCount','逐规格复核',ps.length)
 }
 if(k==='group'){
  const g=decision.products[i];return title(g.label,unit(g.orders,'桌'),'同一认知菜取各规格点单桌的并集。')+make('t-'+i,'去重桌次',[...count(g.members.flatMap(x=>prod[byId.get(x)]).filter(j=>lines[j][4]>0))],'order')+skuList(a,g.members.map(x=>byId.get(x)))
 }
 if(k==='review'){
  const rec=decision.reasons[id]||[];
  return title(p.label,'',rec.join(' · ')||'按本轮名单复核')+product(i)+row('decision','查看本次取舍','核对')+row('meals','餐段及需求','核对')
 }
 return title('当前范围暂无此项记录')
}
function render(back=false){
 refreshList=null;
 const a=stack.at(-1);view.innerHTML='<small>'+e(data.store)+'　·　'+e(data.start)+' 至 '+e(data.end)+'</small>'+screen(a);
 $('trace-back').hidden=stack.length<2;
 const target=back?view.querySelectorAll('button,input,select')[a.focus]:null;
 (target||view.querySelector('h2'))?.focus({preventScroll:true});view.scrollTop=back?a.top:0;
}
function show(id){
 const prev=stack.at(-1);if(prev){prev.top=view.scrollTop;prev.focus=[...view.querySelectorAll('button,input,select')].indexOf(document.activeElement)}
 else dialog.showModal();
 stack.push({id,day:'',page:0,query:''});render();
}
document.addEventListener('click',ev=>{
 const el=ev.target.closest('button');if(!el)return;
 const id=el.dataset.trace||el.dataset.go;if(id)show(id);
 if(el.dataset.page){stack.at(-1).page+=Number(el.dataset.page);render()}
});
view.addEventListener('input',ev=>{
 if(ev.target.id!=='trace-query'||ev.isComposing)return;
 stack.at(-1).query=ev.target.value;
 refreshList();
});
view.addEventListener('change',ev=>{
 if(ev.target.id!=='trace-day')return;
 stack.at(-1).day=ev.target.value;
 refreshList();
});
view.addEventListener('click',ev=>{
 if(ev.target.id!=='trace-reset')return;
 const a=stack.at(-1),query=$('trace-query'),day=$('trace-day');
 a.query=a.day='';
 if(query)query.value='';
 if(day)day.value='';
 refreshList();
 (query||day).focus();
});
$('trace-back').onclick=()=>{stack.pop();render(true)};
$('trace-close').onclick=()=>dialog.close();
dialog.onclose=()=>{refreshList=null;stack.length=0;lookup.clear();view.replaceChildren()};
