"use strict";
const session=/*local-session*/null;
const nodes=/*nodes*/[], byId=new Map(nodes.map(n=>[n.id,n]));
const $=id=>document.getElementById(id);
function el(tag,cls='',text=''){
  const item=document.createElement(tag);
  item.className=cls; item.textContent=text;
  return item
}
function button(label,fn,cls=''){
  const b=el('button',cls,label); b.type='button'; b.onclick=fn; return b
}
const paths={
  refresh:'M20 10a8 8 0 1 0-2 7 M20 4v6h-6',
  scan:'M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5M3 12h18',
  archive:'M3 4h18v5H3zM5 9v11h14V9m-9 4h4',
  history:'M4 11a8 8 0 1 1 2 7M4 5v6h6m2-4v6l3 2',
  search:'M17 10a7 7 0 1 0-14 0 7 7 0 0 0 14 0m-2 5 6 6',
  next:'m9 6 6 6-6 6',
  menu:'M5 4v16m0-8h8m-1-5 5 5-5 5M5 4h4m-4 16h4',
  map:'m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15M15 6v15',
  scene:'M4 5h16v12H9l-5 4zM8 9h8m-8 4h5'
};
function icon(name){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('width',18); svg.setAttribute('height',18);
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
  svg.innerHTML='<path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="'+paths[name]+'"/>';
  return svg
}
for(const span of document.querySelectorAll('[data-icon]'))span.append(icon(span.dataset.icon));
const slot=s=>'#'+String(s.slotNumber).padStart(2,'0');
const when=s=>s.savedAt||new Date(s.time).toLocaleString('zh-CN');
const chapterLabel=s=>s.replace(/(\d+) 月 (\d+) 日/,'$1/$2');
const title=n=>n.title.startsWith(n.chapter)?n.title:chapterLabel(n.chapter)+' · '+n.title;
const preview=s=>(s.preview||'无预览文字').replace(/[\r\n]+/g,'\n').trim();
const label=id=>byId.has(id)?title(byId.get(id)):id||'未定位';
const badge=(text,cls='')=>el('span','badge '+cls,text);
const digest=s=>s.digest||s.version.split('-').pop();
const key=s=>s.copyId?'copy:'+s.copyId:s.name+'@'+s.version;
const ref=s=>s.copyId?{copyId:s.copyId,digest:s.digest}:{name:s.name,version:s.version};
let state=null, chapter='', current='', busy=false, timer, last='', sources=[], selectedKey='';
let library=new Map(), review=[], connected=false;
const game=()=>Number($('game').value);
const work=()=>nodes.filter(n=>n.game===game());
const copies=id=>library.get(id)||[];
const covered=n=>copies(n.id).length>0;
const count=arr=>arr.filter(covered).length;
const decisions=arr=>arr.filter(n=>n.kind!=='scene');
const ordinary=s=>s.slotNumber!==17;
function available(id){
  return state.slots.filter(s=>ordinary(s)&&s.target===id)
}
function notice(message){
  clearTimeout(timer);$('notice').textContent=message;$('notice').hidden=!message;
  timer=setTimeout(()=>$('notice').hidden=true,4500)
}
async function request(action,params={}){
  const r=await fetch('/saves',{method:'POST',headers:{'Content-Type':'application/json','X-Guide-Session':session},
    body:JSON.stringify({action,...params}),signal:AbortSignal.timeout(12000)});
  if(!r.ok)throw Error('助手会话已失效，请刷新页面。');
  const data=await r.json();
  if(data.error)throw Error(data.error);
  return data
}
function update(data){
  const sig=JSON.stringify(data);
  if(sig===last&&connected)return;
  last=sig;state=data;connected=true;
  state.slots.sort((a,b)=>b.time-a.time);
  library=new Map();
  for(const c of state.copies)if(c.valid){
    if(!library.has(c.id))library.set(c.id,[]);
    copies(c.id).push(c)
  }
  review=state.copies.filter(c=>!c.valid&&c.kind!=='rollback'&&
    !c.candidates?.some(id=>copies(id).some(t=>t.digest===c.digest)));
  const unresolved=state.slots.filter(s=>ordinary(s)&&!s.target&&
    !state.copies.some(c=>digest(s)===c.digest));
  review.push(...unresolved);
  $('review').textContent='待核对 · '+review.length;
  $('capture').setAttribute('aria-pressed',String(state.capturing));
  $('capture').querySelector('span').textContent=state.capturing?'停止捕获':'连续捕获';
  $('connection').textContent='本机存档 · '+state.slots.length+' 份'+(state.skipped.length?' · '+state.skipped.length+' 份暂不可读':'');
  $('hotkey').textContent=state.hotkey==='ready'?'F10 切换窗口':state.hotkey==='busy'?'F10 被占用，可用 Alt+Tab':'';
  const event=state.events[0];
  $('history').lastChild.textContent='捕获记录'+(state.events.length?' · '+state.events.length:'');
  $('footnote').textContent=state.captureTarget?'等待下一次普通保存 · '+label(state.captureTarget):
    (state.capturing?'正在捕获 · ':'')+(event?eventText(event):state.capturing?
    '在游戏中正常保存，跳过中转槽 #017。':'归档只写入本机模板库，不修改游戏存档。');
  render()
}
function eventText(e){
  return [e.slot&&'#'+String(e.slot).padStart(2,'0'),e.id?label(e.id):e.script,e.result].filter(Boolean).join(' · ')
}
async function sync(action='status',params={},manual=false){
  if(busy)return;
  busy=true;
  try{
    const result=await request(action,params);
    const message=result.message;
    delete result.message;
    if(action==='archive'){
      $('note').value='';selectedKey='';
      if($('missing').checked)$('missing').checked=false
    }
    if(action!=='status')last='';
    update(result);
    if(message||manual)notice(message||'已重新读取本机存档和模板库。')
  }catch(e){
    if(action==='status'||e.name==='TypeError'||e.name==='TimeoutError'){
      connected=false;
      $('connection').textContent='连接中断，请检查助手窗口并刷新页面。';
      $('save').disabled=true
    }
    if(action!=='status'||manual)notice(e.message)
  }finally{busy=false}
}
function change(id){
  if(current!==id){current=id;selectedKey='';$('note').value='';document.querySelector('.inspector').scrollTop=0}
}
function choose(id,source){
  const n=byId.get(id);
  $('game').value=String(n.game);chapter=n.chapter;
  $('query').value='';$('missing').checked=false;
  change(id);selectedKey=source?key(source):'';
  render();$('list').querySelector('[aria-current=true]')?.scrollIntoView({block:'center'});
  if(matchMedia('(max-width:720px)').matches)document.querySelector('.inspector').scrollIntoView()
}
function render(){
  if(!state)return;
  const all=work(), targets=decisions(all), done=count(targets);
  $('total').textContent=done+' / '+targets.length;
  $('progress').max=targets.length;$('progress').value=done;
  $('missingCount').textContent='尚缺 '+(targets.length-done)+' 个菜单或地图';
  $('chapters').replaceChildren();
  for(const ch of ['',...new Set(all.map(n=>n.chapter))]){
    const list=ch?targets.filter(n=>n.chapter===ch):targets;
    const b=button(ch||'全部节点',()=>{chapter=ch;$('query').value='';filter()});
    b.append(el('small','',count(list)+' / '+list.length));
    b.setAttribute('aria-current',String(ch===chapter));$('chapters').append(b)
  }
  const q=$('query').value.trim().toLowerCase();
  const subset=all.filter(n=>(!chapter||n.chapter===chapter)&&
    (!$('missing').checked||(n.kind!=='scene'&&!covered(n)))&&
    (!q||[title(n),n.id,...n.options].some(t=>t.toLowerCase().includes(q))));
  $('sectionTitle').textContent=chapter||'全部节点';
  $('results').textContent=subset.length+' 个节点';
  if(!subset.some(n=>n.id===current))change(subset.find(n=>!covered(n)&&available(n.id).length)?.id||subset[0]?.id||'');
  const list=$('list'),top=list.scrollTop;
  list.replaceChildren();
  if(!subset.length)list.append(el('p','empty',$('missing').checked&&!q?'本范围的菜单和地图都已有模板。':'没有匹配的节点。'));
  let group='';
  for(const n of subset){
    if(group!==n.chapter){
      group=n.chapter;list.append(el('div','group',group))
    }
    const b=button('',()=>{
      change(n.id);list.querySelector('[aria-current=true]')?.setAttribute('aria-current','false');
      b.setAttribute('aria-current','true');detail();
      if(matchMedia('(max-width:720px)').matches)document.querySelector('.inspector').scrollIntoView()
    },'node '+n.kind);
    b.dataset.id=n.id;b.setAttribute('aria-current',String(n.id===current));
    const glyph=el('span','glyph'),caption=el('span');
    glyph.append(icon(n.kind));caption.append(el('b','',n.kind==='map'?title(n):n.title),el('code','',n.id));
    const best=available(n.id)[0],qty=copies(n.id).length;
    const status=qty?badge('已归档'+(qty>1?' · '+qty:''),'ok'):
      n.kind==='scene'?badge('剧情副本'):best?badge('可归档 · '+slot(best),'ready'):
      review.some(s=>s.candidates?.includes(n.id))?badge('待核对','ready'):badge('缺模板');
    b.append(glyph,caption,status,icon('next'));list.append(b)
  }
  list.scrollTop=top;
  detail()
}
function filter(){change('');render();$('list').scrollTop=0}
$('game').onchange=()=>{chapter='';$('query').value='';filter()};
$('query').oninput=()=>{chapter='';filter()};
$('missing').onchange=filter;
function detail(){
  const n=byId.get(current),top=$('details'),stored=$('stored');
  top.replaceChildren();stored.replaceChildren();$('editor').hidden=!n;
  if(!n){top.append(el('p','empty','请选择节点查看存档。'));return}
  const scene=n.kind==='scene';
  const meta=el('div','between');
  meta.append(badge(({scene:'剧情副本',menu:'选项菜单',map:'地图选择'})[n.kind]),
    el('small','',n.offset?'菜单偏移 0x'+n.offset.toString(16).toUpperCase():n.chapter));
  top.append(meta,el('h2','',title(n)),el('code','',n.id));
  if(n.options.length){
    const d=el('details'),ol=el('ol');
    for(const opt of n.options)ol.append(el('li','',opt));
    d.append(el('summary','',n.kind==='map'?'核对地点 · '+n.options.length:'核对选项 · '+n.options.length),ol);
    top.append(d)
  }
  const archived=copies(n.id),has=s=>archived.some(c=>c.digest===digest(s));
  sources=[...state.slots,...review.filter(c=>c.copyId)].filter(s=>s.candidates?.includes(n.id))
    .sort((a,b)=>score(a)-score(b));
  function score(s){return (has(s)?20:0)+(ordinary(s)?0:10)+(s.target===n.id?0:5)+(s.copyId?1:0)}
  const select=$('source');
  select.replaceChildren(new Option(sources.length?'请选择来源':'没有与此节点匹配的存档',''));
  for(const s of sources){
    const text=(s.copyId?'副本 '+s.copyId+' · ':'')+slot(s)+' · '+when(s);
    select.add(new Option(text+(has(s)?' · 已归档':s.target!==n.id?' · 待核对':''),key(s)))
  }
  if(!selectedKey&&sources.length)selectedKey=key(sources[0]);
  select.value=selectedKey;
  if(select.selectedIndex<0)select.selectedIndex=0;
  select.disabled=!sources.length;
  $('save').textContent=scene?'保存剧情副本':'保存为节点模板';
  $('once').hidden=state.capturing;
  showSource();
  stored.append(el('h3','', (scene?'剧情副本':'已归档')+' · '+archived.length+' 份'));
  if(scene)stored.append(el('small','','剧情副本可供恢复，不计入菜单和地图的覆盖率。'));
  for(const c of archived)stored.append(copyCard(c))
}
function showSource(){
  const s=sources.find(s=>key(s)===$('source').value),box=$('evidence');
  const duplicate=s&&copies(current).some(c=>c.digest===digest(s));
  box.replaceChildren();
  if(s){
    box.append(el('small','',[s.script,s.method,s.lineOffset].filter(Boolean).join(' · ')),
      el('div','preview',preview(s)));
    if(!s.target)box.append(badge('需手动核对','ready'))
  }
  $('save').disabled=!connected||!s||duplicate;
  $('saveHint').textContent=duplicate?'已有相同副本，可继续复用原槽。':s?
    s.copyId?'从已保留的副本另存，原副本仍会保留。':!ordinary(s)?'中转槽 #017 可能来自推演，请确认来源。':'仅复制当前版本，原槽可继续使用。':
    sources.length?'来源已变化，请重新选择并核对。':'可开启连续捕获，再到对应节点用普通槽保存。'
}
$('source').onchange=()=>{selectedKey=$('source').value;showSource()};
$('once').onclick=()=>sync('capture',{enabled:true,id:current,note:$('note').value.trim()});
$('save').onclick=()=>{
  const s=sources.find(s=>key(s)===$('source').value);
  if(!s||busy)return;
  if((!s.target||!ordinary(s)||s.copyId)&&!confirm('请核对预览和目标节点。\n'+slot(s)+' · '+s.script+'\n→ '+label(current)+'\n'+current+'\n确认在模板库另存一份？'))return;
  sync('archive',{...ref(s),id:current,note:$('note').value.trim(),confirm:true})
};
function copyCard(c){
  const box=el('div','record');
  if(c.kind==='checkpoint'){
    box.append(el('b','','旧检查点 · #017'),el('small','',c.savedAt||c.name))
  }else{
    const inSlot=state.slots.some(s=>s.name===c.name&&digest(s)===c.digest);
    box.append(el('b','',(c.slotNumber?slot(c):c.name)+' · '+(c.slotNumber?when(c):'校验异常')),
      el('small','',[inSlot?'槽内已有':'独立副本','副本 '+c.copyId,c.note].filter(Boolean).join(' · ')))
  }
  if(c.script)box.append(el('code','',c.script));
  return box
}

const dialog=$('dialog'),body=$('dialogBody'),foot=$('dialogFoot');
function openDialog(name,hint){
  $('dialogTitle').textContent=name;
  body.replaceChildren(el('p','',hint));foot.replaceChildren();dialog.showModal();body.scrollTop=0
}
$('close').onclick=()=>dialog.close();
$('refresh').onclick=()=>sync('status',{},true);
$('capture').onclick=()=>{
  if(!state||busy)return;
  if(state.capturing){sync('capture',{enabled:false});return}
  openDialog('连续捕获','开启后，助手会复制新保存的普通存档，跳过现有内容和中转槽 #017。无法唯一识别的存档留在「待核对」，不会自动用作模板。');
  body.append(el('p','','请等助手显示已归档或待核对后再覆盖同一槽。关闭页面后后台仍在运行，点「停止捕获」或关闭助手命令窗口即可停止。'));
  foot.append(el('small','','捕获不会操作游戏或写回原槽。'),button('开启连续捕获',()=>{
    dialog.close();sync('capture',{enabled:true})
  },'primary'))
};
$('history').onclick=()=>{
  if(!state)return;
  openDialog('捕获记录','最近一次开启以来的 20 条记录。需要确认的副本会保留在「待核对」。');
  if(!state.events.length)body.append(el('p','empty','暂无记录'));
  for(const event of state.events)body.append(el('div','record',eventText(event)))
};
$('scan').onclick=async()=>{
  if(busy)return;
  await sync();
  if(!connected)return;
  openDialog('批量扫描 · '+$('game').selectedOptions[0].text,
    '仅列出当前作品中能唯一定位的菜单和地图。默认每个缺失节点选一份，优先选菜单或地图画面。中转槽 #017、剧情副本及待核对项不参与。');
  const seen=new Set(),entries=[];
  const candidates=state.slots.filter(s=>ordinary(s)&&s.target&&byId.get(s.target)?.game===game()&&
    byId.get(s.target).kind!=='scene'&&!copies(s.target).some(c=>c.digest===digest(s)))
    .sort((a,b)=>Number(!!a.lineOffset)-Number(!!b.lineOffset));
  const submit=button('归档所选',()=>{
    const items=entries.filter(x=>x.check.checked).map(x=>({...ref(x.s),id:x.s.target}));
    dialog.close();sync('batch',{items})
  },'primary');
  const status=el('small');
  function refresh(){
    const num=entries.filter(x=>x.check.checked).length;
    status.textContent='已选 '+num+' / '+entries.length+' 份';
    submit.disabled=!num
  }
  for(const s of candidates){
    const row=el('label','record'),check=el('input','check'),text=el('div');
    check.type='checkbox';check.checked=!copies(s.target).length&&!seen.has(s.target);
    check.onchange=refresh;seen.add(s.target);
    text.append(el('b','',slot(s)+' · '+label(s.target)),el('code','',s.target),el('small','',when(s)+' · '+s.method));
    row.append(check,text,copies(s.target).length?badge('已有模板','ok'):badge('可归档','ready'));
    body.append(row);entries.push({s,check})
  }
  if(!entries.length)body.append(el('p','empty','暂无新模板可批量归档。'));
  foot.append(status,submit);refresh()
};
$('review').onclick=()=>{
  if(!state)return;
  openDialog('待核对','只在确认位置后另存。旧副本保留原样，核对后的新副本可供推演使用。');
  if(!review.length)body.append(el('p','empty','没有需要核对的记录。'));
  for(const s of review){
    const row=el('div','record');
    const name=s.copyId?'副本 '+s.copyId:s.kind==='checkpoint'?'旧检查点':slot(s)+' · 槽内存档';
    row.append(el('b','',name+(s.id?' · 原登记为 '+label(s.id):'')),
      el('small','',(s.script||s.name)+' · '+s.method));
    if(s.preview)row.append(el('div','preview',preview(s)));
    const actions=el('div','actions');
    if(s.kind!=='checkpoint')for(const id of s.candidates||[]){
      actions.append(button('核对 · '+label(id),()=>{dialog.close();choose(id,s)}))
    }
    if(!actions.children.length)row.append(el('small','','无法确认对应节点，请在菜单或地图画面重新保存。'));
    row.append(actions);body.append(row)
  }
};
function downloadRecords(data,name){
  const blob=new Blob([JSON.stringify(data)],{type:'application/json'});
  const a=el('a');a.href=URL.createObjectURL(blob);a.download=name+'.json';
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
async function exportTrial(c){
  try{
    const {trial}=await request('trial',{id:c.id,copyId:c.copyId});
    downloadRecords({version:1,marks:[],books:[],trial},'副本'+c.copyId+'-推演记录')
  }catch(e){dialog.close();notice(e.message)}
}
$('advanced').onclick=()=>{
  if(!state)return;
  openDialog('副本与恢复','恢复会先备份原槽，再覆盖同一槽位。请先停止捕获、完全退出游戏并等待 Steam 云同步完成。旧检查点仍由实时服务管理。');
  // Existing sessions on this port may still contain records from the old combined page.
  try{
    const saved=JSON.parse(localStorage.getItem('dal-guide-1'));
    const trial=JSON.parse(localStorage.getItem('dal-trial-v1'));
    if(saved||trial)foot.append(el('small','','可在普通流程图中导入旧记录。'),
      button('导出旧版助手记录',()=>downloadRecords({version:1,marks:[],books:[],...saved,trial},'旧版助手记录')))
  }catch{ /* Browser storage is optional. */ }
  const records=state.copies.filter(c=>c.copyId);
  if(!records.length)body.append(el('p','empty','暂无本机副本。'));
  for(const c of records){
    const row=copyCard(c),s=state.slots.find(s=>s.name===c.name);
    row.prepend(el('small','',c.kind==='rollback'?'恢复前自动备份':c.valid?label(c.id):'待核对'));
    if(c.preview){
      const d=el('details');d.append(el('summary','','查看原文'),el('div','preview',preview(c)));row.append(d)
    }
    const actions=el('div','actions');
    if(c.hasTrial)actions.append(button('导出推演记录',()=>exportTrial(c)));
    if(!s||digest(s)!==c.digest){
      const restore=button('恢复到原槽位',()=>{
        if(!confirm('将覆盖 '+s.name+'\n原槽保存时间　'+when(s)+'\n副本保存时间　'+when(c)+
          '\n请确认游戏已退出且云同步完成。助手会先备份现有内容。确认恢复？'))return;
        dialog.close();sync('restore',{id:c.id,version:s.version,copyId:c.copyId,confirm:true})
      });
      restore.disabled=!s||!c.intact||state.running!==false||state.capturing;
      actions.append(restore);
      if(restore.disabled)actions.append(el('small','',!s?'未找到原槽':!c.intact?'副本校验失败':
        state.capturing?'请先停止捕获':'游戏运行中或状态未知'))
    }
    if(actions.children.length)row.append(actions);
    body.append(row)
  }
};
sync();
window.addEventListener('focus',()=>{if(!dialog.open)sync()});
setInterval(()=>{if(!document.hidden&&!dialog.open)sync()},1800);
