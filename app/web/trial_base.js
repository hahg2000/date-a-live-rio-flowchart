// Route trial can start from baseline initial state or an existing save.
// A selected save supplies its scores/flags and inferred past choices, but
// never locks nodes above it: every route node stays freely selectable.
const trialBases={}, baseStates={};
const baseParams=[[],[2,3,4,5,6,7,8,10,14,15,16,17,18,19,20,21,26,27],
  [258,259,260,261,262,263,264,266,267,268,269,270,271,272,277],[522,523]];
function baseSnapshot(r,g){
  if(!r||lookup.get(r.nodeId)?.game!==g||typeof r.script!=='string'||saveGame(r)!==g||
      !Number.isInteger(r.slot)||r.slot<1||typeof r.saved_at!=='string'||r.flags_8100?.[0]===1)return null;
  const prm={};
  const fields=g===1?[...baseParams[g],...(data.transitionDag?.prmFields||[])]:baseParams[g];
  for(const i of fields)if(Number.isSafeInteger(r.prm?.[i]))prm[i]=r.prm[i];
  const scores=g===1?5:g===2?7:2;
  if(baseParams[g].slice(0,scores).some(i=>prm[i]==null))return null;
  const flags_8100=Array.isArray(r.flags_8100)?r.flags_8100.slice(0,g===1?164:1).map(x=>x===1?1:0):[];
  // The last map reuses some 6/29 scenes. Their earlier dialogue menu
  // must not reopen the 6/29 maps for a 6/30 save.
  const replay=g===1&&prm[10]===5&&scriptPath(r.script).startsWith('1st/day04_')&&
    lookup.get(map5).items.some(v=>scriptPath(v.event)===scriptPath(r.script));
  return {slot:r.slot,file:r.file,saved_at:r.saved_at,mtime_ms:r.mtime_ms??null,script:r.script,nodeId:replay?map5:r.nodeId,
    nearby:r.nearby??(r.confidence==='中'),lineOffset:Number(r.lineOffset)||null,prm,flags_8100}
}

function setBase(g,base){
  if(!base){delete trialBases[g];delete baseStates[g];return}
  trialBases[g]=base;
  const n=lookup.get(base.nodeId), evidence=inferChoices(base), known=new Map();
  for(const key of evidence.keys()){
    const [id,i]=key.split(':');
    if(!lookup.get(id).items[i].side)known.set(id,Number(i))
  }
  // A "nearby" menu may already have been answered. A save in an
  // event without a menu can also resolve to the map that led to it.
  const here=scriptPath(base.script)===scriptPath(n.id.split('#')[0]);
  const passed=known.has(n.id)||(here&&n.menuOffset!=null&&base.lineOffset>n.menuOffset);
  baseStates[g]={evidence,known,at:phase.get(n.id),passed};
  if(g===1)round=base.flags_8100[28]?2:base.flags_8100[29]?1:0
}

// Kept for base-snapshot scoring/deduction, never for disabling route nodes.
function baseHistory(id){
  const n=lookup.get(id), state=baseStates[n.game];
  if(!state)return false;
  const pos=phase.get(id);
  if(pos<state.at||state.known.has(id))return true;
  if(pos===state.at)return state.passed||id!==trialBases[n.game].nodeId;
  // Sibling branches can have later, nested menus on the same map.
  const parent=origin.get(id.split('#')[0]);
  return !!parent&&(phase.get(parent.id)<state.at||state.known.has(parent.id))&&state.known.get(parent.id)!==parent.i
}
// UI nodes above or below the baseline are always clickable.
function beforeBase(){
  return false;
}

function baseTitle(base){
  return '存档 #'+slotLabel(base)+' · '+locationName(base)+(base.nearby?'（附近）':'')
}
function updateBaseMenu(){
  if(view!=='trial')return;
  const g=selected().game, base=trialBases[g], menu=$('trialBase');
  if(!menu)return;
  const rows=exportedPositions.filter(r=>saveGame(r)===g);
  const options=[new Option(rows.length||base?'基线：初始状态':'基线：初始状态（暂无存档）','')];
  let value='';
  for(const r of rows){
    const snap=baseSnapshot(r,g);
    const n=lookup.get(snap?.nodeId||r.nodeId);
    const day=n?.chapter.replace(/6 月 (\d+) 日/,'6/$1');
    const label='#'+slotLabel(r)+' · '+(n?(n.game===1&&n.map?'':day+' · ')+nodeName(n):'位置待核对');
    const opt=new Option(label+(snap?'':'（无法起步）'),r.slot);
    opt.title=r.saved_at;
    opt.disabled=!snap;
    if(base&&JSON.stringify(snap)===JSON.stringify(base))value=String(r.slot);
    options.push(opt)
  }
  if(base&&!value){
    const old=new Option('#'+slotLabel(base)+' · 原快照 · '+base.saved_at,'snapshot');
    old.disabled=true;options.splice(1,0,old);value=old.value
  }
  menu.replaceChildren(...options);menu.value=value;
  menu.title=base?baseTitle(base)+' · '+base.saved_at+'，沿用该档分数与可推导选择；路线上下节点仍可自由点选':'选择本作存档作为基线初始状态；只用存档推导出的选项，不会锁死上方节点';
  menu.disabled=!base&&options.every(o=>!o.value||o.disabled);
}

const trialBaseSelect=$('trialBase');
if(trialBaseSelect)trialBaseSelect.onchange=e=>{
  const g=selected().game, slot=Number(e.target.value);
  const base=slot?baseSnapshot(exportedPositions.find(r=>r.slot===slot),g):null;
  if(slot&&!base){updateBaseMenu();notify('存档已更新，请重新选择。');return}
  remember();clearTrial(g);setBase(g,base);
  if(!base&&g===1)round=0;
  $('actor').value='';$('query').value='';onlyBooks=false;
  saveRun();jumpOnAtlas(base?.nodeId||byGame(g)[0].id,{keepZoom:true});
  notify(base?'已从存档 #'+slotLabel(base)+' 继续推演，路线上下节点均可自由点选。':'已切回基线初始状态。')
};
const trialBaseJump=$('baseJump');
if(trialBaseJump)trialBaseJump.onclick=()=>{
  const base=trialBases[selected().game];
  if(base)jumpOnAtlas(base.nodeId,{keepZoom:true})
};

function paintBase(g){
  const base=trialBases[g], jump=$('baseJump');
  updateBaseMenu();
  if(jump)jump.hidden=!base;
  if(typeof world!=='undefined'&&world){
    world.querySelectorAll('.trial-origin').forEach(e=>e.classList.remove('trial-origin'));
    world.querySelectorAll('.base-label').forEach(e=>e.remove());
  }
  paintMarks(baseStates[g]?.evidence||new Map(),base);
  if(!base)return;
  if(jump){
    jump.textContent=baseTitle(base)+' ↗';
    jump.title='定位到推演基线 · '+base.saved_at;
  }
  const position=positionOf(base.nodeId), box=position?.el;
  if(box){
    box.classList.add('trial-origin');
    const label=el('span','base-label','基线 #'+slotLabel(base));
    if(position.y-position.height/2<32)label.classList.add('at-start');
    label.title=jump?.title||'';
    box.append(label)
  }
}
