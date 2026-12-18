(()=>{
const links = Array.from(document.querySelectorAll('nav a'));
const select = () => {
  const active = links.filter(a=>document.getElementById(a.hash.slice(1))?.getBoundingClientRect().top<160).pop() || links[0];
  for(const link of links) if(link===active)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');
};
addEventListener('scroll', select,{passive:true});select();
for(const table of document.querySelectorAll('table')){
 const body=table.tBodies[0];if(!body||body.rows.length<2||table.querySelector('[rowspan],[colspan]'))continue;
 Array.from(table.tHead?.rows[0]?.cells||[]).forEach((cell,i)=>{
  const button=document.createElement('button');button.textContent=cell.textContent;
  button.type='button';button.title='点击排序';cell.replaceChildren(button);
  button.onclick=()=>{
    const desc=cell.getAttribute('aria-sort')!=='descending';
    table.querySelectorAll('th').forEach(th=>th.removeAttribute('aria-sort'));
    cell.setAttribute('aria-sort',desc?'descending':'ascending');
    const val=r=>r.cells[i]?.textContent.trim()||'';
    const n=t=>Number(t.replace(/[¥￥,%元份桌人\s]/g,''));
    Array.from(body.rows).sort((x,y)=>{
      const a=val(x),b=val(y);if(a==='—'||b==='—')return (a==='—')-(b==='—');
      return (desc?-1:1)*(Number.isFinite(n(a))&&Number.isFinite(n(b)) ? n(a)-n(b):a.localeCompare(b,'zh-CN',{numeric:true}));
    }).forEach(row=>body.append(row));
  };
 });
}
let closed=[];addEventListener('beforeprint',()=>{closed=[...document.querySelectorAll('details:not([open])')];closed.forEach(d=>d.open=true)});
addEventListener('afterprint',()=>closed.forEach(d=>d.open=false));
})();
