(()=>{
const links = Array.from(document.querySelectorAll('nav a'));
const select = () => {
  const active = links.filter(a=>document.getElementById(a.hash.slice(1))?.getBoundingClientRect().top<160).pop() || links[0];
  for(const link of links) if(link===active)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');
};
addEventListener('scroll', select,{passive:true});select();
for(const table of document.querySelectorAll('table')){
 const body=table.tBodies[0];if(!body||body.rows.length<2||table.querySelector('[rowspan],[colspan]'))continue;
 const original=Array.from(body.rows);
 const update=cell=>{
  const state=cell.getAttribute('aria-sort'),button=cell.firstElementChild;
  button.title=state==='ascending'?'恢复原顺序':state==='descending'?'按升序排列':'按降序排列';
  button.setAttribute('aria-label',cell.textContent+'，'+button.title);
 };
 Array.from(table.tHead?.rows[0]?.cells||[]).forEach((cell,i)=>{
  const button=document.createElement('button');button.textContent=cell.textContent;
  button.type='button';
  cell.replaceChildren(button);
  update(cell);
  button.onclick=()=>{
    const state=cell.getAttribute('aria-sort');
    const prior=table.querySelector('th[aria-sort]');
    if(prior){
      prior.removeAttribute('aria-sort');
      update(prior);
    }
    if(state==='ascending'){
      original.forEach(row=>body.append(row));
      return;
    }
    const desc=!state;
    cell.setAttribute('aria-sort',desc?'descending':'ascending');
    update(cell);
    const val=r=>r.cells[i]?.textContent.trim()||'';
    const n=r=>Number(r.cells[i]?.dataset.value);
    original.slice().sort((x,y)=>{
      const a=val(x),b=val(y);if(a==='—'||b==='—')return (a==='—')-(b==='—');
      return (desc?-1:1)*(Number.isFinite(n(x))&&Number.isFinite(n(y)) ? n(x)-n(y):a.localeCompare(b,'zh-CN',{numeric:true}));
    }).forEach(row=>body.append(row));
  };
 });
}
})();
