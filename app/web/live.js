// Session-only overlay. A poll never adds a slot, persists a bookmark or
// changes the save used for fallback. The default page makes no HTTP calls.
const liveUrl='http://127.0.0.1:8765/live';
const sessionHeaders=data.session?{'X-Live-Session':data.session}:{};
const liveStartHint=data.session?'在启动器中点击「启动实时服务」':'双击「启动实时服务.bat」';
const hexOffset=n=>'0x'+n.toString(16).toUpperCase();
const liveOffset=r=>r.updated_at.slice(11,19)+' · code_off '+hexOffset(r.code_off);

function updateLiveNotice(){
  const notice=$('liveNotice'),fallback=savedRow();
  const message={
    connecting:'正在连接本机实时服务…',
    disconnected:'实时未连接 · '+(fallback?'暂用存档 #'+slotLabel(fallback):'等待游戏或服务启动'),
    idle:'标题 / 读档过渡中'+(live.row?' · 保留上次位置':''),
    active:'实时跟随中 · 仅读取游戏状态'
  }[live.state]||'';
  notice.hidden=!live.enabled;
  notice.title=liveStartHint+'。选择普通存档即可停止跟随。';
  if(notice.textContent!==message)notice.textContent=message
}

function followLiveNode(id,force=false){
  if(!lookup.has(id))return;
  if(plan?.game!==lookup.get(id).game)$('toc').replaceChildren();
  current=id;
  if(force)full=true;
  $('query').value='';onlyBooks=false;
  if(plan)plan.chosen=null;
  render({keepZoom:force});
  if(!force&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
    world.classList.add('live-pan');
    clearTimeout(live.panTimer);
    live.panTimer=setTimeout(()=>world.classList.remove('live-pan'),200)
  }
  locate(force||autoView,{keepZoom:force})
}

function liveFrame(frame){
  if(!frame||typeof frame.script!=='string'||!Number.isInteger(frame.code_off)||frame.code_off<0||
     !Array.isArray(frame.flags_8100)||!Array.isArray(frame.flags_8200)||
     !Object.keys(data.params).every(i=>Number.isInteger(frame.prm?.[i])))return null;
  const pc=frame.code_off+0x3c;
  const path=scriptPath(frame.script);
  const anchor=Number.isInteger(frame.anchor?.offset)?frame.anchor:{kind:'ScriptStart',offset:pc};
  let n=lookup.get(frame.nodeId);
  if(!n){
    const menus=nodes.filter(n=>scriptPath(n.id.split('#')[0])===path);
    const offset=anchor.offset??pc;
    n=(anchor.kind==='SetChoice'?menus.find(m=>m.menuOffset>=offset):
      menus.filter(m=>m.menuOffset<=offset).at(-1))||menus[0]
  }
  const nearby=!n||scriptPath(n.id.split('#')[0])!==path;
  const kind=anchor.kind||'ScriptStart';
  const label=({Mes:'台词',MapPlace:'地图地点',MapStart:'地图',MapInit:'地图',
    SetChoice:'选项',ShowChoices:'选项菜单',Ending:'结局'})[kind]||'剧本切换中';
  return dagPosition({live:true,script:frame.script,prm:frame.prm,flags_8100:frame.flags_8100,
    flags_8200:frame.flags_8200,refs:frame.refs,checks:frame.checks,anchor,code_off:frame.code_off,
    updated_at:frame.updated_at||new Date().toISOString(),lineOffset:hexOffset(pc),
    nodeId:n?.id??null,chapter:n?.chapter,confidence:nearby?'中':'高',
    method:nearby?(frame.method||'附近节点'):label,preview:anchor.text||''})
}

function receiveLive(payload){
  const idle=payload?.state==='idle';
  const r=liveFrame(idle?payload.last_valid:payload?.state==='active'?payload:null);
  if(idle&&!r){
    live.state='idle';live.pending=null;updateLiveNotice();return
  }
  if(!r){
    if(live.state==='disconnected')return;
    const hadFrame=!!live.row;
    Object.assign(live,{state:'disconnected',row:null,pending:null,signature:''});
    if(hadFrame){
      renderStatus();
      followLiveNode(savedRow()?.nodeId||live.returnNode)
    }else updateLiveNotice();
    return
  }
  live.state=idle?'idle':'active';
  const previous=live.row, moved=previous?.nodeId!==r.nodeId;
  // Do not pan on a transient script start, FileJump or one sample of a
  // different scene. A stable map/menu can be followed immediately.
  if(!idle&&previous&&moved&&!['ShowChoices','MapPlace','MapStart'].includes(r.anchor.kind)){
    const key=r.script+'|'+r.nodeId;
    if(live.pending!==key){live.pending=key;return}
  }
  live.pending=null;
  const signature=JSON.stringify([r.script,r.nodeId,r.anchor.offset,r.anchor.kind,r.prm,
    r.flags_8100,r.flags_8200,Object.values(displayChecks(r)).map(grade)]);
  live.row=r;
  if(signature===live.signature){
    updateLiveNotice();
    const offset=$('statusBody').querySelector('.live-offset');
    if(offset&&offset.textContent!==liveOffset(r))offset.textContent=liveOffset(r);
    return
  }
  live.signature=signature;
  renderStatus();
  if(moved&&r.nodeId)followLiveNode(r.nodeId);
  else render()
}

async function pollLive(epoch){
  if(epoch!==live.epoch)return;
  const controller=new AbortController();
  live.request=controller;
  const timeout=setTimeout(()=>controller.abort(),1500);
  let payload=null;
  try{
    const response=await fetch(liveUrl,{headers:sessionHeaders,signal:controller.signal,cache:'no-store',credentials:'omit',redirect:'error'});
    if(response.ok)payload=await response.json()
  }catch{/* Missing service, browser permission or game exit: stay on saves. */}
  finally{clearTimeout(timeout)}
  if(epoch!==live.epoch)return;
  live.request=null;
  receiveLive(payload);
  live.timer=setTimeout(()=>pollLive(epoch),live.state==='disconnected'?2200:250)
}

function syncLiveLoop(){
  ++live.epoch;
  clearTimeout(live.timer);
  live.request?.abort();
  live.pending=null;
  if(live.enabled&&view==='guide')pollLive(live.epoch)
}
function startLive(){
  live.enabled=true;live.returnNode=current;live.state='connecting';
  renderStatus();syncLiveLoop()
}
function stopLive(){
  if(!live.enabled)return;
  Object.assign(live,{enabled:false,row:null,state:'off',returnNode:null,signature:''});
  syncLiveLoop()
}
