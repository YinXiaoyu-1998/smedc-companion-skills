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
    const n=r=>Number(r.cells[i]?.dataset.value);
    Array.from(body.rows).sort((x,y)=>{
      const a=val(x),b=val(y);if(a==='—'||b==='—')return (a==='—')-(b==='—');
      return (desc?-1:1)*(Number.isFinite(n(x))&&Number.isFinite(n(y)) ? n(x)-n(y):a.localeCompare(b,'zh-CN',{numeric:true}));
    }).forEach(row=>body.append(row));
  };
 });
}
})();
