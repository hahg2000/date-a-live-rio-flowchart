// Auto-checkpoint + time-machine overlay. Makes no requests while offline
// (live mode off). Restore only overwrites transfer slot Game_016.dat (#017).
const checkpointApi='http://127.0.0.1:8765';
const checkpointState={items:[],byNode:new Map(),auto:false,ready:false,calibrated:false,
  status:{},error:'',lastAttempt:0,loading:false,busy:false,dialogIds:[]};

function checkpointGame(cp){
  const m=String(cp?.work||cp?.script||'').match(/^([123])/);
  return m?Number(m[1]):0
}
function checkpointScores(cp){
  const prm=cp?.prm||{},game=checkpointGame(cp);
  if(game===1){
    const names=[...firstCast,'凛祢'],keys=[2,3,4,5,6,7];
    return names.map((name,i)=>name+(prm[keys[i]]??'?')).join(' ')
  }
  if(game===2)return secondCast.map((name,i)=>name+(prm[258+i]??'?')).join(' ');
  if(game===3)return '结局计数 A'+(prm[522]??'?')+' B'+(prm[523]??'?');
  return '无角色分'
}
function checkpointTime(cp){
  return cp.saved_at||cp.captured_at||'时间未知'
}
// Checkpoints belong to one exact node id. Never match by script: multiple map
// result cards can share a script, but only the exact target/node owns a badge.
function checkpointTargetId(cp){
  if(!cp)return '';
  if(typeof cp.target_id==='string'&&cp.target_id.trim())return cp.target_id.trim();
  if(typeof cp.node_id==='string'&&cp.node_id.trim())return cp.node_id.trim();
  return ''
}

function checkpointGroups(ids){
  const list=[];
  for(const id of ids){
    for(const cp of checkpointState.byNode.get(id)||[])list.push(cp)
  }
  return list.sort((a,b)=>String(checkpointTime(b)).localeCompare(String(checkpointTime(a))))
}

function applyCheckpointData(data){
  if(!data||!Array.isArray(data.checkpoints))return;
  checkpointState.status=data;
  checkpointState.auto=!!data.auto_enabled;
  checkpointState.ready=!!data.ready;
  checkpointState.calibrated=!!data.calibrated;
  checkpointState.error='';
  checkpointState.items=data.checkpoints.filter(cp=>cp&&typeof cp.id==='string'&&typeof cp.file==='string');
  const by=new Map();
  for(const cp of checkpointState.items){
    const id=checkpointTargetId(cp);
    if(!id)continue;
    if(!by.has(id))by.set(id,[]);
    by.get(id).push(cp)
  }
  for(const rows of by.values())rows.sort((a,b)=>String(checkpointTime(b)).localeCompare(String(checkpointTime(a))));
  checkpointState.byNode=by;
  updateCheckpointBar();
  refreshCheckpointCanvas()
}

async function checkpointRequest(path,options={}){
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),options.timeout??1600);
  try{
    const response=await fetch(checkpointApi+path,{
      method:options.method||'GET',
      headers:options.body?{'Content-Type':'application/json'}:undefined,
      body:options.body?JSON.stringify(options.body):undefined,
      signal:controller.signal,cache:'no-store',credentials:'omit',redirect:'error'
    });
    let data=null;
    try{data=await response.json()}catch{}
    if(!response.ok||!data||data.ok===false)
      throw Error(data?.error||('检查点服务返回 '+response.status))
    return data
  }catch(error){
    if(error.name==='AbortError')throw Error('检查点服务响应超时')
    if(error instanceof TypeError)throw Error('检查点服务未连接，请确认 live_server.py 正在运行')
    throw error
  }finally{clearTimeout(timeout)}
}

async function refreshCheckpoints(force=false){
  if(checkpointState.loading)return;
  if(!live.enabled&&!force)return;
  checkpointState.loading=true;
  checkpointState.lastAttempt=Date.now();
  try{
    const data=await checkpointRequest('/checkpoints');
    applyCheckpointData(data);
  }catch(error){
    checkpointState.error=error.message||'检查点服务未连接';
    checkpointState.ready=false;
    updateCheckpointBar();
    refreshCheckpointCanvas();
  }finally{checkpointState.loading=false}
}

function updateCheckpointBar(){
  const bar=$('checkpointBar');
  if(!bar)return;
  bar.hidden=!live.enabled;
  if(!live.enabled)return;
  const count=checkpointState.items.length;
  const countEl=$('checkpointCount');
  if(countEl)countEl.textContent='已归档 '+count;
  const toggle=$('autoCheckpoint'),manual=$('manualCheckpoint'),note=$('checkpointNotice');
  const status=checkpointState.status||{};
  const available=!!checkpointState.ready&&!checkpointState.busy;
  if(toggle){toggle.checked=!!checkpointState.auto;toggle.disabled=!available}
  if(manual)manual.disabled=!available;
  let text='';
  if(checkpointState.busy)text='正在处理检查点…';
  else if(checkpointState.error)text=checkpointState.error;
  else if(!checkpointState.calibrated)text=status.error||'请先运行 calibrate_checkpoint.py 生成固定键盘宏配置';
  else if(!checkpointState.ready)text=status.error||'自动检查点尚未就绪';
  else if(status.last_skip_reason)text=status.last_skip_reason;
  else if((status.restore_cooldown_remaining||0)>0)text='回溯防抖中 · '+Number(status.restore_cooldown_remaining).toFixed(1)+' 秒';
  if(note){note.textContent=text;note.hidden=!text}
  if(live.enabled&&view==='guide'&&!checkpointState.loading&&Date.now()-checkpointState.lastAttempt>1200)
    refreshCheckpoints()
}

function clearCheckpointBadges(){
  if(typeof world==='undefined'||!world)return;
  world.querySelectorAll('.cp-badge').forEach(e=>e.remove())
}
function refreshCheckpointCanvas(){
  if(typeof plan!=='undefined'&&plan&&view==='guide')paintCheckpoints();
  if($('checkpointDialog')?.open)renderCheckpointDialog()
}
function checkpointBadge(ids,count,kind){
  const label=ids.length===1?nodeName(lookup.get(ids[0])||{chapter:'',title:ids[0]}):ids.map(id=>nodeName(lookup.get(id)||{chapter:'',title:id})).join(' / ');
  const badge=el(kind==='summary'?'button':'span','cp-badge'+(kind==='summary'?' summary-cp':' inline-cp'),'◷ '+count);
  if(kind==='summary')badge.type='button';
  else{badge.setAttribute('role','button');badge.tabIndex=0}
  badge.dataset.nodes=ids.join('|');
  badge.title=label+' · 已有 '+count+' 个检查点，点击查看';
  badge.setAttribute('aria-label',badge.title);
  const open=event=>{event.preventDefault();event.stopPropagation();openCheckpointDialog(ids)};
  badge.onclick=open;
  if(kind!=='summary')badge.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){open(event)}};
  return badge
}
function paintCheckpoints(){
  if(typeof world==='undefined'||!world)return;
  clearCheckpointBadges();
  if(view!=='guide'||typeof plan==='undefined'||!plan||!plan.items)return;
  for(const p of plan.items){
    // Map location result cards are not node cards; only the exact node card
    // (for example 地图 1 · 选择地点) may display the map checkpoint badge.
    if(p.placeCard||!p.ids?.length||!p.el)continue;
    const ids=p.ids.filter(id=>typeof id==='string'&&checkpointState.byNode.has(id));
    if(!ids.length)continue;
    const count=ids.reduce((total,id)=>total+(checkpointState.byNode.get(id)?.length||0),0);
    if(p.inline){
      const head=p.el.querySelector('.in-head');
      if(!head)continue;
      const badge=checkpointBadge(ids,count,'inline');
      head.append(badge)
    }else{
      const badge=checkpointBadge(ids,count,'summary');
      Object.assign(badge.style,{left:(p.x+p.width/2+9)+'px',top:(p.y-p.height/2-9)+'px'});
      world.append(badge)
    }
  }
}

function openCheckpointDialog(ids){
  const dialog=$('checkpointDialog');
  if(!dialog)return;
  checkpointState.dialogIds=[...ids];
  renderCheckpointDialog();
  if(!dialog.open)dialog.showModal()
}
function renderCheckpointDialog(){
  const dialog=$('checkpointDialog');
  if(!dialog)return;
  const ids=checkpointState.dialogIds,rows=checkpointGroups(ids),list=$('checkpointRows');
  const nodes=ids.map(id=>lookup.get(id)).filter(Boolean);
  $('checkpointTitle').textContent=nodes.length===1?nodeName(nodes[0]):'节点检查点';
  const game=nodes[0]?.game;
  $('checkpointSub').textContent=(game?titles[game]+' · ':'')+
    (nodes.length>1?nodes.length+' 个节点 · ':'')+'共 '+rows.length+' 个检查点';
  list.replaceChildren();
  if(!rows.length){list.append(el('p','muted','这些节点还没有归档检查点。'));return}
  for(const cp of rows){
    const row=el('div','cp-row');
    const top=el('div','cp-row-top');
    const time=el('time','cp-time',checkpointTime(cp));
    const source=el('span','cp-source'+(cp.source==='manual'?' manual':''),cp.source==='manual'?'手动':'自动');
    const del=button('删除','quiet cp-delete',()=>deleteCheckpoint(cp));
    del.type='button';del.title='删除这个检查点文件与索引项';
    const restore=button('写入 #017','primary cp-restore',()=>restoreCheckpoint(cp));
    restore.type='button';
    restore.disabled=checkpointState.busy;
    restore.title='把此检查点写入中转槽 #017（Game_016.dat）；原 #017 会先备份，不改普通槽与 System.dat';
    top.append(time,source,del,restore);
    const scores=el('div','cp-scores',checkpointScores(cp));
    row.title=cp.preview?cp.preview:'';
    const cpNode=checkpointTargetId(cp);
    if(ids.length>1&&lookup.has(cpNode))row.append(el('small','cp-node',nodeName(lookup.get(cpNode))));
    row.append(top,scores);
    list.append(row)
  }
}

async function restoreCheckpoint(cp){
  if(checkpointState.busy)return;
  checkpointState.busy=true;
  updateCheckpointBar();renderCheckpointDialog();
  try{
    const data=await checkpointRequest('/checkpoint/restore',{method:'POST',body:{id:cp.id},timeout:4000});
    applyCheckpointData(data);
    notify('已写入中转槽 #017，切回游戏 Load 读取 #017 即可',7000);
    $('checkpointDialog')?.close()
  }catch(error){
    notify(error.message||'写入 #017 失败')
  }finally{
    checkpointState.busy=false;
    updateCheckpointBar();renderCheckpointDialog();
    refreshCheckpoints(true)
  }
}
async function deleteCheckpoint(cp){
  if(checkpointState.busy)return;
  if(!confirm('删除这个检查点？\n'+checkpointTime(cp)+' · '+checkpointScores(cp)))return;
  checkpointState.busy=true;
  updateCheckpointBar();renderCheckpointDialog();
  try{
    const data=await checkpointRequest('/checkpoint/delete',{method:'POST',body:{id:cp.id},timeout:3000});
    applyCheckpointData(data);
    notify('已删除检查点')
  }catch(error){
    notify(error.message||'删除失败')
  }finally{
    checkpointState.busy=false;
    updateCheckpointBar();renderCheckpointDialog()
  }
}

async function toggleAutoCheckpoint(enabled){
  if(checkpointState.busy)return;
  const previous=checkpointState.auto;
  checkpointState.auto=enabled;
  checkpointState.busy=true;
  updateCheckpointBar();
  try{
    const data=await checkpointRequest('/checkpoint/toggle',{method:'POST',body:{enabled},timeout:2500});
    applyCheckpointData(data);
    notify(enabled?'已开启自动检查点：到达触发点时用普通 Save 存档到 #017 并归档':'已关闭自动检查点')
  }catch(error){
    checkpointState.auto=previous;
    notify(error.message||'无法切换自动检查点');
    await refreshCheckpoints(true)
  }finally{
    checkpointState.busy=false;
    updateCheckpointBar()
  }
}
async function manualCheckpoint(){
  if(checkpointState.busy)return;
  checkpointState.busy=true;
  updateCheckpointBar();
  notify('正在抓拍当前进度（保存到 #017）…',3000);
  try{
    const data=await checkpointRequest('/checkpoint/manual',{method:'POST',body:{},timeout:12000});
    applyCheckpointData(data);
    notify('已抓拍并归档到检查点 · 已归档 '+checkpointState.items.length+' 个')
  }catch(error){
    notify(error.message||'抓拍失败');
    await refreshCheckpoints(true)
  }finally{
    checkpointState.busy=false;
    updateCheckpointBar()
  }
}

$('autoCheckpoint').onchange=event=>toggleAutoCheckpoint(event.target.checked);
$('manualCheckpoint').onclick=manualCheckpoint;
setInterval(()=>{
  if(live.enabled&&view==='guide'&&!document.hidden)refreshCheckpoints()
},1500);
window.addEventListener('focus',()=>{if(live.enabled&&view==='guide')refreshCheckpoints()});
