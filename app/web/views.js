// Hash routes keep the existing file:// storage for both notes and simulations.
const lastNode=new Map();
let currentView=null;
function switchView(){
  const name=location.hash.slice(1);
  const next=['trial','guide'].includes(name)?name:assistant?'copies':'guide';
  if(currentView===next)return;
  if(currentView)lastNode.set(currentView,current);
  view=next;
  const trial=view==='trial';
  const manage=view==='copies';
  current=lastNode.get(view)||current;
  if(view==='guide'&&isLocated(activeSave()))current=activeSave().nodeId;
  document.querySelectorAll('dialog[open]').forEach(d=>d.close());
  for(const a of $('views').children){
    if(a.hash==='#'+view)a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current')
  }
  $('saveActions').hidden=trial;
  $('trialPanel').hidden=!trial;
  $('legend').textContent=trial?'● 本轮选择　 灰色 · 已排除':'✓ 点击选项标记走过';
  $('legend').classList.toggle('donekey',!trial);
  $('query').value='';$('actor').value='';onlyBooks=false;
  $('toc').replaceChildren();
  document.body.dataset.view=view;
  document.title=assistant?'约战 · 存档助手':trial?'约战 · 路线推演':'约战 · 分支手册';
  if(!assistant)$('modeLabel').textContent=trial?'独立推演':'本地手册 · 存档只读';
  showStatus(statusVisible);
  assistant?.show(manage);
  plan=null;full=true;
  render();
  if(currentView||current!==initial)locate(true);
  currentView=view;
}
window.addEventListener('hashchange',switchView);
// A separate trial tab can still export records. Keep its notes and marks current.
window.addEventListener('storage',event=>{
  if(event.key!==key||!event.newValue)return;
  const node=current;
  try{
    restore(JSON.parse(event.newValue),false);
    current=node;
    $('spoiler').checked=spoiler;
    renderStatus();render()
  }catch{notify('未能同步另一页面的记录。')}
});
