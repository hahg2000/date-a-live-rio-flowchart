// Exported game positions stay separate from bookmarks, backup copies and route simulations.
let exportedPositions=[], newestLocation=null, locationError='', previewSlot=null;
let positionsById=new Map(), lastSnapshot='', fetchingPositions=false, touchedChart=false;
const slotLabel=r=>String(r.slot).padStart(2,'0');
const locationsFor=id=>positionsById.get(id)||[];
const isLocated=r=>r?.nodeId&&lookup.has(r.nodeId);
const locationName=r=>isLocated(r)?nodeName(lookup.get(r.nodeId)):'待核对';
const previewTitle=r=>'存档 '+slotLabel(r)+'　'+r.saved_at+'\n'+r.preview;

function openPreview(r){
  if(activeSave()!==r)selectStatus(r);
  previewSlot=r.slot;
  $('previewTitle').textContent='存档 '+slotLabel(r)+(r===newestLocation?' · 最新':'');
  $('previewTime').textContent=r.saved_at+'　'+r.file;
  $('previewNode').textContent=isLocated(r)?[titles[lookup.get(r.nodeId).game],r.chapter,locationName(r)].join(' · '):'未能唯一定位';
  $('previewBody').textContent=r.preview;
  const line=r.lineNumber?'第 '+r.lineNumber+' 条台词 @ '+r.lineOffset:'';
  $('previewInfo').textContent=[r.script,line,r.method,'置信度 '+r.confidence].filter(Boolean).join('　·　');
  $('previewLocate').disabled=!isLocated(r);
  $('previewLocate').onclick=()=>focusLocation(r,true);
  if(!$('previewDialog').open)$('previewDialog').showModal()
}

function focusLocation(r,keepPin=false){
  if(!isLocated(r))return;
  if(r.live){followLiveNode(r.nodeId,true);return}
  stopLive();
  if(!keepPin)pinnedSlot=r===newestLocation?null:r.slot;
  renderStatus();
  for(const id of ['previewDialog','saveOverview'])if($(id).open)$(id).close();
  $('actor').value='';$('query').value='';onlyBooks=false;
  jumpOnAtlas(r.nodeId);
}

// A single position marker follows the selected version, even for shared nodes.
function markCurrentSave(){
  world.querySelectorAll('.save-position').forEach(e=>e.remove());
  world.querySelectorAll('.current-save').forEach(e=>e.classList.remove('current-save'));
  const r=activeSave();
  if(!isLocated(r))return;
  const p=positionOf(r.nodeId);
  if(!p?.el)return;
  p.el.classList.add('current-save');
  if(r.live){
    const badge=el('span','save-position live-badge'+(p.inline?'':' summary-chip'),'实时'+(r.confidence==='高'?'':' · 附近'));
    if(p.inline&&p.y-p.height/2<35)badge.classList.add('at-start');
    badge.title=r.script+' · '+r.method;
    p.el.append(badge);
    return
  }
  const label='存档 '+slotLabel(r)+(r.confidence==='高'?'':' · 附近');
  const badge=p.inline?button('','save-position slot-chip',()=>openPreview(r)):
    el('span','save-position summary-chip',label);
  if(p.inline){
    badge.append(el('b','',label),el('time','',r.saved_at.slice(11)));
    if(r===newestLocation)badge.append(el('span','latest-tag','最新'))
  }
  badge.dataset.slot=r.slot;
  if(p.inline&&p.y-p.height/2<35)badge.classList.add('at-start');
  badge.title=previewTitle(r);
  badge.setAttribute('aria-label',badge.title);
  p.el.append(badge)
}

function applyLocations(records,warning=''){
  if(!Array.isArray(records))throw Error('存档预览格式错误');
  const state=JSON.stringify([records,warning]);
  if(state===lastSnapshot)return;
  const first=!lastSnapshot;
  const previous=activeSave();
  const previousPin=pinnedSlot;
  lastSnapshot=state;locationError=warning;
  exportedPositions=[...records].sort((a,b)=>b.saved_at.localeCompare(a.saved_at)||b.slot-a.slot);
  newestLocation=exportedPositions[0]||null;
  if(!exportedPositions.some(r=>r.slot===pinnedSlot))pinnedSlot=null;
  if(!assistant&&records.every(r=>Number.isSafeInteger(r.mtime_ms))){
    slots=records.map(r=>({name:r.file,slotNumber:r.slot,savedAt:r.saved_at,time:r.mtime_ms}));
    asOf='本地只读快照';
  }
  positionsById=new Map();
  for(const r of exportedPositions){
    if(!isLocated(r))continue;
    if(!positionsById.has(r.nodeId))positionsById.set(r.nodeId,[]);
    positionsById.get(r.nodeId).push(r)
  }
  const jump=$('latestSave');
  jump.hidden=!newestLocation;
  if(newestLocation){
    jump.textContent='最新 #'+slotLabel(newestLocation)+(isLocated(newestLocation)?' ↗':' · 待核对');
    jump.title=locationName(newestLocation)+'\n'+previewTitle(newestLocation);
    jump.onclick=()=>isLocated(newestLocation)?focusLocation(newestLocation):openPreview(newestLocation)
  }
  $('saveList').textContent='本机存档'+(warning?' !':records.length?' ('+records.length+')':'');
  $('saveList').title=warning||'查看存档时间、剧情预览和节点位置';
  const row=activeSave();
  const changed=previous?.file!==row?.file||previous?.saved_at!==row?.saved_at||previous?.nodeId!==row?.nodeId;
  const center=view==='guide'&&!live.row&&(first?!touchedChart:changed||previousPin!==pinnedSlot)&&
    isLocated(row)&&!document.querySelector('dialog[open]');
  renderStatus();
  if(center){
    current=row.nodeId;full=true;$('actor').value='';render();locate(true)
  }else if(view!=='trial')render();
  else {renderList();updateBaseMenu()}
  if($('saveOverview').open)showSaveRows();
  if($('previewDialog').open){
    const row=exportedPositions.find(r=>r.slot===previewSlot);
    if(row)openPreview(row);else $('previewDialog').close()
  }
}

function loadOfflinePositions(){
  // The offline page loads the generated preview script relative to its own URL.
  return new Promise((resolve,reject)=>{
    const tag=document.createElement('script');
    tag.src=data.previewScript+'?refresh='+Date.now();
    tag.onload=()=>{tag.remove();resolve({records:window.SAVES_DATA})};
    tag.onerror=()=>{tag.remove();reject(Error('缺少 '+data.previewScript+'，请双击“更新并打开.cmd”。'))};
    document.head.append(tag)
  })
}

async function refreshLocations(){
  if(fetchingPositions)return;
  fetchingPositions=true;
  try{
    const result=await (assistant?assistant.previews():loadOfflinePositions());
    applyLocations(result.records,result.warning)
  }catch(e){
    locationError=assistant?'存档预览同步中断，请检查助手窗口。':e.message;
    $('saveList').textContent='本机存档 !';$('saveList').title=locationError;
    lastSnapshot='';
    if($('saveOverview').open)showSaveRows()
  }finally{fetchingPositions=false}
}

function startLocations(){
  for(const key of ['pointerdown','keydown','wheel'])
    document.addEventListener(key,()=>{touchedChart=true},{once:true,passive:true});
  refreshLocations();
  setInterval(()=>{if(!document.hidden)refreshLocations()},1500);
  window.addEventListener('focus',refreshLocations);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshLocations()})
}
