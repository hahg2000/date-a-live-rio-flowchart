// Baseline can be the initial state or an existing save; every route node
// above or below it remains editable.
const trialKey=portable?'dal-trial-offline-v1':'dal-trial-v1';
const firstSlots=[1,2,3].flatMap(d=>[firstMap(d,1),firstMap(d,2)]);
const trialRules=data.trialRules;
const answers=new Map(),sidePicks=new Set();
let round=0,lastAction='';
const origin=new Map(),nestedMenu=new Map(),phase=new Map();
for(const n of nodes){
  for(const [i,v] of n.items.entries()){
    if(n.map){
      if(!origin.has(v.event))origin.set(v.event,{id:n.id,i});
    }else if(v.to)nestedMenu.set(v.to,{id:n.id,i});
  }
}
function sequence(n){
  const s=stem(n),j=Number(n.id.split('#')[1]);
  if(n.game===1){
    if(n.scene)return s==='day01_02'?175:s==='day02_01b'?203:202;
    if(s.startsWith('start'))return Number(s.slice(-1));
    const d=Number(s[4])*100;
    if(n.map)return d+(s.endsWith('1')?30:50);
    const source=origin.get(n.id.split('#')[0]);
    if(source)return d+(source.id.endsWith('mp1#0')?31:51)+j;
    if(s==='day03_01b')return 301;
    if(s==='day03_YOSHINO0')return 302;
    if(s==='day03_01c2')return 303;
    if(s==='day03_KURUMI3')return 370;
    if(s==='day04_03')return 480;
    if(s.includes('RINNE'))return d+3;
    return d+(d===500?80:1)
  }
  if(n.game===2){
    const code=Number(s.slice(0,3));
    if(code>=501&&code<=507)return [0,101,151,201,231][Number(s.slice(4,6))]+.5+j*.1;
    if(s==='606_13_23')return 300+nodes.indexOf(lookup.get(id2('606_13_50',1)));
    if(code===608&&s==='608_11_21')return 85;
    if(code>=600)return 300+nodes.indexOf(n);
    return code*10+(s.endsWith('_99')?1:0)
  }
  return nodes.indexOf(n)
}
for(const n of nodes)phase.set(n.id,sequence(n));
function selectedMap(id){
  const n=lookup.get(id);
  return n?.items[answers.get(id)??baseStates[n.game]?.known.get(id)]
}
function runSnapshot(){return {choices:[...answers],side:[...sidePicks],round,bases:{...trialBases}}}
function sideGame(k){return lookup.get(k.split(':')[0])?.game}
function clearTrial(g){
  rewind(g,-Infinity);
  for(const k of sidePicks)if(sideGame(k)===g)sidePicks.delete(k)
}
function saveRun(){
  try{localStorage.setItem(trialKey,JSON.stringify(runSnapshot()))}
  catch{notify('浏览器不能保存本轮推演，关闭后会丢失。')}
}
function loadRun(){
  try{
    const raw=JSON.parse(localStorage.getItem(trialKey));
    if(!raw||!Array.isArray(raw.choices))return;
    if([0,1,2].includes(raw.round))round=raw.round;
    for(const g of [1,2,3])restoreTrial(g,raw,{persist:false})
  }catch{notify('未能读取已保存的推演，请检查导出的记录。')}
}
window.addEventListener('storage',e=>{
  if(e.key!==trialKey)return;
  answers.clear();sidePicks.clear();round=0;
  for(const g of [1,2,3])setBase(g,null);
  loadRun();
  if(view==='trial'){renderList();decorate()}
});
function rewind(g,at){
  for(const id of answers.keys())if(lookup.get(id).game===g&&phase.get(id)>=at)answers.delete(id)
}
function changeTrial(id,i){
  const n=lookup.get(id);
  if(view!=='trial'||!n?.items[i]||beforeBase(id))return;
  const g=n.game;
  const problem=answers.get(id)===i?'':invalidChoice(id,i);
  if(problem){notify(problem);return}
  const same=answers.get(id)===i;
  // Parent map and nested menu are inferred only for a unique event.
  const parents=[];
  let host=id;
  while(nestedMenu.has(host)){
    const p=nestedMenu.get(host);parents.unshift(p);host=p.id
  }
  if(!n.map){
    const owner=origin.get(host.split('#')[0]);
    if(owner)parents.unshift(owner);
  }
  const changes=parents.filter(p=>!beforeBase(p.id)).concat({id,i})
    .filter(p=>p.id===id||(answers.has(p.id)
      ?answers.get(p.id)!==p.i
      :baseStates[g]?.known.get(p.id)!==p.i));
  const altered=changes.filter(p=>answers.has(p.id)&&answers.get(p.id)!==p.i);
  const cut=same?phase.get(id):Math.min(...altered.map(p=>phase.get(p.id)));
  if(Number.isFinite(cut))rewind(g,cut);
  if(!same)for(const p of changes)answers.set(p.id,p.i);
  if(g===1&&phase.get(id)<550&&answers.has(map5)&&invalidChoice(map5,answers.get(map5)))rewind(g,550);
  current=id;
  lastAction=same?'已回到这次选择之前':Number.isFinite(cut)?'已改选，后续重新推演':'';
  saveRun();renderList();decorate();
}
$('explain').onclick=()=>{
  for(const [key,info] of Object.entries(unlockInfo))$(key+'Help').textContent=info.goal+info.route;
  $('pointsHelp').showModal()
};
$('restart').onclick=()=>{
  const g=selected().game;
  clearTrial(g);
  saveRun();
  if(trialBases[g])jumpOnAtlas(trialBases[g].nodeId);else {renderList();decorate()}
  notify(trialBases[g]?'已复原到基线，保留该档初始分数。':'已清空本轮选择。')
};
$('round').onchange=e=>{
  if(trialBases[1])return;
  round=Number(e.target.value);clearTrial(1);
  lastAction='已切换周目，请重新点选';saveRun();decorate()
};

// A missing selection is unknown, not a zero score. Do not eliminate a route
// from the ranking until every applicable early appointment has been specified.
function chosenItem(id,baselineOnly=false){
  const n=lookup.get(id);
  if(!n)return undefined;
  const known=baseStates[n.game]?.known;
  const index=baselineOnly?known?.get(id):(answers.has(id)?answers.get(id):known?.get(id));
  return index===undefined?undefined:n.items[index]
}
function overridesBase(id){
  if(!answers.has(id))return false;
  const known=baseStates[lookup.get(id)?.game]?.known;
  return !known?.has(id)||answers.get(id)!==known.get(id)
}
function slotHasOverride(slot){
  if(overridesBase(slot))return true;
  const v=chosenItem(slot,false);
  if(!v?.to)return false;
  if(overridesBase(v.to))return true;
  const opt=chosenItem(v.to,false);
  if(opt?.to&&overridesBase(opt.to))return true;
  return v.event==='2nd/507_04_24'&&overridesBase(id2('507_04_24',1))
}
function menuValue(menuId,baselineOnly=false,event=''){
  let opt=chosenItem(menuId,baselineOnly);
  if(opt?.to)opt=chosenItem(opt.to,baselineOnly);
  if(event==='2nd/507_04_24')opt=chosenItem(id2('507_04_24',1),baselineOnly);
  return opt?{value:opt.points??0}:null
}
function slotContribution(slot,baselineOnly=false,pending=false,baseId=null){
  const v=chosenItem(slot,baselineOnly);
  if(!v)return null;
  if(v.actor==='凛祢')return {actor:'凛祢',value:v.event==='1st/day01_RINNE1'?2:0};
  if(!v.actor)return null;
  if(v.to){
    const menu=menuValue(pending?baseId:v.to,baselineOnly,v.event);
    return menu?{actor:v.actor,value:menu.value}:null
  }
  const value=v.points;
  if(value===undefined)return null;
  return {actor:v.actor,value}
}
function oldSlotContribution(slot){
  const direct=slotContribution(slot,true);
  if(direct)return direct;
  // The map event may be unlabeled while the menu answer is derived.
  const current=chosenItem(slot,false);
  if(!current?.to||!current.actor)return null;
  const menu=menuValue(current.to,true,current.event);
  return menu?{actor:current.actor,value:menu.value}:null
}
function scoring(slots,cast){
  const g=lookup.get(slots[0]).game, base=trialBases[g], state=baseStates[g];
  const points=Object.fromEntries(cast.map((a,i)=>[a,base?.prm[scoreIndex(g,i)]??0]));
  if(g===1)points['凛祢']=base?.prm[7]??0;
  let complete=0,unresolved=0;
  for(const slot of slots){
    const baseV=chosenItem(slot,true), v=chosenItem(slot,false);
    // The current appointment's map may already be locked, while its
    // question is still ahead. Earlier appointments are in the saved score.
    const pending=base&&v?.to&&base.nodeId.split('#')[0]===v.event&&!state.passed;
    const pendingBase=base&&baseV?.to&&base.nodeId.split('#')[0]===baseV.event&&!state.passed;
    if(baseHistory(slot)&&!pendingBase){
      // The baseline score already contains this appointment. When the user
      // explicitly changes a derived map/menu choice, replace that historical
      // contribution instead of silently skipping it.
      if(!slotHasOverride(slot)){complete++;continue}
      const old=oldSlotContribution(slot);
      const now=slotContribution(slot,false,pending,base?.nodeId);
      if(old){
        points[old.actor]-=old.value;
        if(now){points[now.actor]+=now.value;complete++}
      }else{
        // The saved score contains a hidden old answer we cannot subtract.
        // Keep the saved value instead of double-counting the new choice.
        unresolved++;
        if(now)complete++
      }
      continue
    }
    const now=slotContribution(slot,false,pending,base?.nodeId);
    if(!now)continue;
    points[now.actor]+=now.value;complete++
  }
  return {points,complete,unresolved}
}
// Forward-only projection of day04_mp1. The ranking scratch counters and
// candidates are private, never applied to the selected save or its evidence.
function rankCandidates(scores,gate,variant){
  if(!scores.every(Number.isInteger)||gate==null)return firstCast.map(()=>null);
  // A blank trial has no Prm[28]. Only rule out candidates absent in every order.
  const variants=variant==null?[0,1,2,3]:[variant];
  const results=variants.map(order=>{
    let state=[...scores,order,gate],pc=trialRules.rankStart;
    while(trialRules.rank[pc]){
      const [test,yes,no]=trialRules.rank[pc];
      if(!test){state=dagApply(state,yes);pc=no;continue}
      const value=dagTest(test,state);
      pc=test[0]==='r'?(yes[value]??no):(value?yes:no)
    }
    return state.slice(7,12)
  });
  return firstCast.map((_,i)=>results.every(row=>row[i]===results[0][i])?!!results[0][i]:null)
}
// At day02_02 the switch still needs Prm[8] = 6. Only rule out a visit
// if every compiled exit overwrites that value, irrespective of its answer.
function replacesRinne(visit){
  const dag=transitionDag();
  if(!visit||!dag)return false;
  const exits=dag.transitions[visit.to||visit.event]?.filter(([to])=>to==='1st/day02_02');
  const actor=dag.prmFields.indexOf(8);
  return exits?.length>0&&exits.every(([,,,ops])=>ops.some(([op,k,v])=>op==='='&&k===actor&&v!==6))
}
function firstState(){
  const {points,complete,unresolved}=scoring(firstSlots,firstCast);
  const blocked={},stops={};
  const locks=roundLocksFromRow({flags_8100:trialRoundFlags()})||{};
  const ranked={...locks};
  const base=trialBases[1],flags=base?.flags_8100;
  if(base&&base.prm[10]>=4&&flags.slice(22,27).includes(1)){
    for(const [i,a] of firstCast.entries())if(!flags[22+i])ranked[a]='基点存档中未列入 6/29 候选';
  }else if(complete===6&&!unresolved){
    const candidates=rankCandidates(firstCast.map(a=>points[a]),trialRoundFlags()[29],base?.prm[28]);
    firstCast.forEach((a,i)=>{
      if(candidates[i]===false)ranked[a]??='按前六次约会得分与补位顺序，未列入 6/29 候选'
    })
  }
  Object.assign(blocked,ranked);
  const first=selectedMap(firstMap(1,1)),second=selectedMap(firstMap(2,1));
  const missedFirst=first?first.actor!=='凛祢':base?.prm[10]>=2&&flags[32]===0;
  const missedSecond=second?second.actor!=='凛祢':base?.prm[10]>=3&&flags[33]===0;
  const dayTwoLock=missedFirst?'需先在 6/26 · 地图 1 选择教室 · 凛祢':'';
  if(dayTwoLock)blocked['凛祢']??=dayTwoLock;
  else if(missedSecond)blocked['凛祢']??='需在 6/27 · 地图 1 选择楼梯平台 · 凛祢';
  else if(replacesRinne(selectedMap(firstMap(2,2))))blocked['凛祢']??='6/27 · 地图 2 改变了晚间角色，无法进入凛祢线';
  const d4=[selectedMap(map4a),selectedMap(map4b)],d5=selectedMap(map5);
  for(const a of firstCast){
    const m=a==='折纸'?1:0,i=firstCast.indexOf(a);
    if(base?.prm[10]>=5&&base.prm[17+i]===0)blocked[a]??='基点存档中缺少 6/29 对应约会';
    if(base?.prm[10]>=5&&codes[base.prm[14]-1]&&base.prm[14]!==i+1)
      blocked[a]??='基点存档已经进入其他个人线';
    if(d4[m]&&d4[m].actor!==a)blocked[a]??='6/29 未去'+lastStops[firstCast.indexOf(a)].split(' → ')[0]+'见'+a;
    if(d5&&d5.event!=='1st/day05_'+codes[firstCast.indexOf(a)]+'2')
      blocked[a]??='6/30 没有接续'+a+'的约会';
  }
  let end=null;
  for(const [s,indices] of Object.entries(earlyEnds)){
    const id=id1(s);
    // The pond scene is also used on Friday. Its Thursday answer alone
    // cannot establish that the Friday route failed.
    if(!indices.includes(answers.get(id)))continue;
    const n=lookup.get(id);
    if(s.includes('RINNE')&&(/^(day03|day05|day06)/.test(s)?blocked['凛祢']:locks['凛祢']))continue;
    if(!end||phase.get(id)<end.phase)end={id,phase:phase.get(id),text:n.chapter+' · '+nodeName(n)+' 进入独立 BE'}
  }
  if(d5&&d5.event.startsWith('1st/day04_')&&(!end||end.phase>550))
    end={id:map5,phase:550,text:'6/30 补看前一天的约会，无法接续个人线 → 共通坏结局（Memory 159）'};
  for(const a of firstCast){
    const code=codes[firstCast.indexOf(a)],id=id1('day07_'+code+'1');
    if(answers.has(id))stops[a]=answers.get(id)===0?'FLAG':'好结局';
  }
  const arrived=firstCast.find(a=>!blocked[a]&&stops[a]);
  let text='前期选别人不会直接锁线，先看 6/29 能约到谁。';
  if(complete===6)text='已记录前六次约会。补位顺序未知时保留所有可能的候选人。';
  if(d4[0]||d4[1]){
    const viable=firstCast.filter(a=>!blocked[a]);
    text=viable.length?'6/29 仍可能进入：'+viable.join('、')+'。6/30 还要选对应约会。':'6/29 两次约会没有接上常规个人线。可改选约会地点。'
  }
  if(answers.has(id1('day04_03')))text='同行决定当天剧情，6/30 还要满足约会条件。';
  if(d5){
    const prior=d4[d5.actor==='折纸'?1:0];
    text=prior?.actor===d5.actor&&!blocked[d5.actor]?
      '6/29 '+prior.text.split(' · ')[0]+' → 6/30 '+d5.text.split(' · ')[0]+'。已接上'+d5.actor+'线，还要避开坏结局。':
      '6/30 已选'+d5.text+'，还要核对 6/29 的对应约会。';
  }
  if(arrived)text=arrived+'线 · '+stops[arrived]+'（须已进入该线）';
  if(!blocked['凛祢']&&answers.get(id1('day06_RINNE1b'))===1)text='凛祢线 · 真结局（须已进入该线）';
  if(end)text=end.text+'。可改选其他答案。';
  if(unresolved)text+=' 有 '+unresolved+' 项历史选择无法从该档确认，仍保留原档分数。精确试算请切回「空白存档」。';
  return {blocked,ranked,locks,dayTwoLock,end,stops,text,points,complete,unresolved}
}
const endingMenus=secondCast.map((_,i)=>nodes.filter(n=>n.endingThreshold&&n.id.startsWith('2nd/60'+(i+1)+'_')));
function personalOutcome(i){
  const sister=trialBases[2]?.nodeId===id2('606_13_23')?1:answers.get(id2('606_13_50'));
  const menus=endingMenus[i].filter(n=>i!==5||
    (sister===1?n.id!==id2('606_13_50',1):n.id!==id2('606_13_23')));
  if(!menus.length)return null;
  const limit=menus[0].endingThreshold;
  let total=trialBases[2]?.prm[266+i]??0,unknown=0;
  for(const n of menus){
    const history=baseHistory(n.id);
    if(history&&!overridesBase(n.id))continue;
    const item=chosenItem(n.id,false);
    if(history){
      const old=chosenItem(n.id,true);
      if(!old){if(!item)unknown++;continue}
      total-=old.endingPoint??0;
      if(!item)unknown++;
      else total+=item.endingPoint??0
    }else if(!item)unknown++;
    else total+=item.endingPoint
  }
  const result=total>=limit?'好结局':total+unknown<limit?'普通':'尚可分流';
  return {total,limit,unknown,result}
}
const secondRoute=scores=>scores.findIndex((score,i)=>score>=trialRules.entry[i]);
function secondState(){
  const {points,complete,unresolved}=scoring(secondMaps,secondCast),blocked={};
  const remaining=4-complete;
  const base=trialBases[2];
  const choice=answers.get(id2('608_11_21'));
  const maria=mariaStage(scriptPath(base?.script||''));
  const locked=!maria&&base?.flags_8100[mariaFlag]===0;
  if(!locked&&(choice===0||choice==null&&maria==='route')){
    for(const a of secondCast)blocked[a]='选择了或守独立线';
  }else{
    const first=secondRoute(secondCast.map(a=>points[a]));
    secondCast.forEach((a,i)=>{
      if(first>=0&&i>first)blocked[a]=secondCast[first]+'已达入线分，剧本优先判定该角色';
      else if(points[a]+remaining<trialRules.entry[i])blocked[a]='剩余约会全部加分也不足 '+trialRules.entry[i]+' 点'
    });
    if(locked)blocked['或守']=unlockInfo.maria.label+'，此档未开放鞠亚线';
    else if(choice===1)blocked['或守']='已回到共通线';
    else if(!maria&&baseHistory(id2('608_11_21')))blocked['或守']='基线存档已在其他路线';
    const line=base?.script.match(/^2nd\/60([1-7])_/);
    if(line)secondCast.forEach((a,i)=>{if(i+1!==Number(line[1]))blocked[a]='基点存档已经进入其他个人线'})
  }
  const endings=Object.fromEntries(secondCast.map((actor,i)=>[actor,personalOutcome(i)]));
  const actor=secondCast.find((_,i)=>current.startsWith('2nd/60'+(i+1)+'_'));
  const route=endings[actor];
  let text='前四天的地图约会决定入线。按角色顺序，首位路线分达到 '+trialRules.entry[0]+' 分的角色入线。';
  if(route&&!blocked[actor]&&current!==id2('606_20_00')){
    text=actor+'线 · 结局分 '+route.total+'，好结局门槛 '+route.limit+' 分。还剩 '+route.unknown+' 组计分选项未选。';
    if(route.result!=='尚可分流')text+=' 推演为'+(route.result==='普通'?'普通结局':'好结局')+'。'
  }
  if(unresolved)text+=' 有 '+unresolved+' 项历史改选未被该档推导，无法替换旧分而仍保留原档分数。';
  return {blocked,points,complete,endings,text,unresolved,locked}
}
function historicalDelta(id){
  if(!baseHistory(id))return answers.get(id);
  if(!overridesBase(id))return 0;
  const old=baseStates[3]?.known.get(id);
  return old===undefined?0:answers.get(id)-old
}
function thirdEnding(a,b){
  const [rio,maria]=trialRules.endings;
  return b>=rio?0:a>=maria?1:2
}
function thirdState(){
  const base=trialBases[3];
  const [a,b,c]=[id3('902_03_01'),id3('903_01_01'),id3('903_01_01',1)].map(historicalDelta);
  const d=answers.get(id3('903_02_01'))??baseStates[3]?.known.get(id3('903_02_01'));
  const e=answers.get(id3('904_02_01'))??baseStates[3]?.known.get(id3('904_02_01'));
  const goals=new Set();
  const possible=x=>x===undefined?[0,1]:[x];
  for(const x of possible(a))for(const y of possible(b))for(const z of possible(c)){
    if(d!==0)goals.add('独立 BE');
    if(d!==1){
      if(e!==1)goals.add('真结局');
      const end=thirdEnding((base?.prm[522]??0)+y,(base?.prm[523]??0)+x+y+z);
      if(e!==0)goals.add(['鞠奈结局','或守结局','凛绪与凛祢'][end]);
    }
  }
  return {blocked:{},goals,text:(base?'存档推演':'攻略推演')+'　'+[...goals].join(' / ')}
}
function stateFor(g){return [null,firstState,secondState,thirdState][g]()}
function invalidChoice(id,i,run=stateFor(lookup.get(id).game)){
  const n=lookup.get(id),v=n.items[i];
  if(n.game===1){
    if(run.end&&phase.get(id)>run.end.phase)return run.end.text+'，请先回到该选择改选';
    // Round-gated routes (Kurumi / Kotori / Rinne) stay grey in earlier
    // playthroughs only where the real map-place entry needs the missing gate.
    if(n.map&&v.actor){
      const rl=optionRoundLock(id,i,trialRoundFlags());
      if(rl)return rl;
      if(v.actor==='凛祢'&&stem(n).startsWith('day02_'))return run.dayTwoLock;
      const rr=run.ranked?.[v.actor];
      if(phase.get(id)>=400&&rr&&!run.locks[v.actor])return rr;
    }
    if(id===map5){
      const previous=selectedMap(v.actor==='折纸'?map4b:map4a),base=trialBases[1];
      const progress=base?.prm[10]>=5?base.prm[17+firstCast.indexOf(v.actor)]:null;
      if(v.event.startsWith('1st/day05_')&&(progress===0||previous&&previous.actor!==v.actor))
        return '6/29 没完成对应约会，请先改选前一天的地图';
      if(v.event.startsWith('1st/day04_')&&(progress>0||previous?.actor===v.actor))
        return '已满足 6/29 的约会条件，应选择该角色的新地点';
    }
    if(id===id1('day04_03'))return run.ranked[['十香','四糸乃','琴里','折纸','狂三'][i]];
    if(/^day0[57]_[A-Z]+[13]$/.test(stem(n)))return run.blocked[firstCast.find((a,i)=>stem(n).includes(codes[i]))||'凛祢'];
    if(stem(n).includes('RINNE')&&phase.get(id)>300)return run.blocked['凛祢'];
    const parent=origin.get(id.split('#')[0]);
    if(!n.map&&parent){
      // A menu inside a locked round route must be grey too, even when the
      // save baseline is later in the story (nodes above a baseline remain
      // freely clickable only when the route itself is available).
      const parentProblem=invalidChoice(parent.id,parent.i,run);
      if(parentProblem)return parentProblem
    }
  }
  if(n.game===2&&data.roundGates[id]?.includes(mariaFlag)&&(run.locked||id!==id2('608_11_21')))return run.blocked['或守'];
  if(n.game===2&&/^60[1-7]/.test(stem(n))&&stem(n)!=='606_20_00')return run.blocked[secondCast[Number(stem(n)[2])-1]];
  if(n.game===3&&id===id3('904_02_01')&&answers.get(id3('903_02_01'))===1)return '第 3 天已提前结束';
  return ''
}

function pickTrial(n,i){
  if(view!=='trial'||beforeBase(n.id))return;
  if(!n.items[i].side){changeTrial(n.id,i);return}
  const k=n.id+':'+i;
  const problem=sideLimitReason(n,k);
  if(problem){notify(problem);return}
  if(sidePicks.has(k))sidePicks.delete(k);else sidePicks.add(k);
  current=n.id;saveRun();renderList();decorate()
}
function sideLimitReason(n,k){
  if(sidePicks.has(k))return '';
  const [counter,limit]=trialRules.sides[n.id],base=trialBases[n.game];
  const known=baseStates[n.game]?.evidence;
  if(known?.has(k))return '基线存档已确认这次支线';
  const sameMap=key=>key.startsWith(n.id+':')&&n.items[key.split(':')[1]]?.side;
  const inferred=known?[...known.keys()].filter(sameMap).length:0;
  const used=Math.max(inferred,base?.nodeId===n.id?base.prm[counter]??0:0);
  return used+[...sidePicks].filter(sameMap).length>=limit?'这张地图最多进行 '+limit+' 次支线':''
}
function trialRoundFlags(){
  const base=trialBases[1];
  if(base?.flags_8100?.length>=30)return base.flags_8100;
  const f=[];f[28]=round>=2?1:0;f[29]=round>=1?1:0;return f
}
function isCommonSceneCard(p){
  if(p.el&&p.el.querySelector('.pick'))return false;
  return planNodeIds(p).some(id=>lookup.get(id)?.scene)
}
// Actor label alone must not grey a card: round-locks apply only to nodes whose
// real entry needs the missing 0x8100 gate, and never to the baseline's own node
// or to common scenes (e.g. the 6/27 Rinne cheer scene).
function actorRankedReason(p,run){
  const r=p.who&&run.ranked?.[p.who];
  if(!r)return '';
  if(run.locks[p.who])return cardRoundLock(p,trialRoundFlags())?r:'';
  if(p.placeMaps?.some(id=>phase.get(id)<400)||p.ids.some(id=>phase.get(id)<400))return '';
  return isCommonSceneCard(p)?'':r
}
function blockedReason(p,run){
  const n=lookup.get(planNodeIds(p)[0]);
  const end=/(good|bad|flag)/.test(p.kind);
  if(run.goals&&end&&!run.goals.has(p.title))return '当前组合无法到达';
  if(!n){
    const r0=actorRankedReason(p,run);if(r0)return r0;
    if(p.who&&p.title.includes('剧情继续'))return run.end?.text||run.blocked[p.who]||'';
    if(p.title==='IF 结局')return run.end?.text||run.blocked['凛祢']||'';
    return ''
  }
  if(n.game===1){
    if(run.end&&phase.get(n.id)>run.end.phase)return run.end.text;
    const r1=actorRankedReason(p,run);if(r1)return r1;
    if(p.who==='凛祢'&&p.placeMaps?.some(id=>id.startsWith('1st/day02_')))return run.dayTwoLock;
    if(p.lastMap&&run.blocked[p.who]&&!selectedMap(map5)&&!mapEvents(map5,p.who).some(v=>v.event.startsWith('1st/day04_')))return run.blocked[p.who];
    if(p.who&&/^day0[57]_/.test(stem(n))&&!p.lastMap){
      if(run.blocked[p.who])return run.blocked[p.who];
      if(end&&run.stops[p.who]&&p.title!==run.stops[p.who])return '来电选择不同';
    }
    if(p.who==='凛祢'&&stem(n).startsWith('day0')&&phase.get(n.id)>300)return run.blocked['凛祢']||'';
  }
  if(n.game===2&&/^60/.test(stem(n))&&stem(n)!=='606_20_00'){
    if(n.id===id2('608_11_21')&&!run.locked)return '';
    if(run.blocked[p.who])return run.blocked[p.who];
    const sister=answers.get(id2('606_13_50'));
    if(sister===1&&n.id===id2('606_13_50',1)||sister===0&&n.id===id2('606_13_23'))return '已选择另一位姐妹'
    const outcome=run.endings[p.who];
    if(end&&outcome&&outcome.result!=='尚可分流'&&['好结局','普通'].includes(p.title)&&p.title!==outcome.result)
      return '当前个人线结局分推演为'+outcome.result;
  }
  if(n.game===3&&n.id===id3('904_02_01')&&answers.get(id3('903_02_01'))===1)return '第 3 天已提前结束';
  const parent=nestedMenu.get(n.id);
  if(parent&&answers.has(parent.id)&&answers.get(parent.id)!==parent.i)return '当前选项会跳过这里';
  return ''
}
function paintTrial(){
  const g=plan.game,run=stateFor(g), base=trialBases[g];
  paintBase(g);
  $('round').hidden=g!==1;$('round').value=String(round);
  $('round').disabled=!!base;
  $('round').title=base?'周目按基点的槽内旗标确定':'切换周目将清空本轮选择';
  $('possible').replaceChildren();
  for(const [i,name] of chartCast[g].entries()){
    const unavailable=run.blocked[name]||run.end?.text;
    const value=run.points[name];
    const initial=base?.prm[scoreIndex(g,i)];
    const delta=value-initial;
    const score=Number.isFinite(delta)?'基线 '+initial+' 分，本轮 '+(delta>0?'+':'')+delta+' 分':'';
    $('possible').append(scoreButton(name,value,score,unavailable))
  }
  const count=[...answers.keys()].filter(id=>lookup.get(id).game===g).length+[...sidePicks].filter(k=>sideGame(k)===g).length;
  $('restart').disabled=count===0;
  $('restart').textContent=base?'复原到基线':'清空本轮';
  const target=$('actor').value;
  const problem=target&&run.blocked?.[target];
  $('feedback').textContent=(g===3?'':'约会 '+run.complete+' / '+(g===1?'6':'4')+'　')+'本轮 '+count+' 项';
  $('runtext').textContent=(lastAction?lastAction+'　':'')+(problem?target+'线排除 · '+problem:run.text);
  $('runtext').title='本轮推演 · 已记录 '+count+' 项。改选会清除该分歧之后的选择。';
  lastAction='';
  paintTrialCards(plan,run)
}
function paintTrialCards(plan,run){
  const origin=paintBaseLabel(plan);
  for(const p of plan.items){
    const why=p===origin?'':blockedReason(p,run);p.blocked=!!why;
    const card=p.el;
    card.classList.toggle('ruledout',!!why);
    if(why){card.setAttribute('data-reason',why);card.title=why}
    else if(card.hasAttribute('data-reason')){card.removeAttribute('data-reason');card.removeAttribute('title')}
    if(!p.inline)continue;
    for(const b of card.querySelectorAll('.pick')){
      const id=b.dataset.node,i=Number(b.dataset.option),n=lookup.get(id),v=n.items[i];
      const picked=v.side?sidePicks.has(id+':'+i):answers.get(id)===i;
      b.classList.toggle('picked',picked);b.setAttribute('aria-pressed',String(picked));
      const known=b.classList.contains('inferred');
      b.disabled=beforeBase(id);
      if(b.disabled){
        b.classList.remove('conflict');
        if(!known)b.title='当前节点不可选。';
        continue
      }
      const msg=v.side?sideLimitReason(n,id+':'+i):invalidChoice(id,i,run);
      b.classList.toggle('conflict',!!msg);
      const inferredNote=known?b.title.split('\n')[0]:'';
      b.title=msg?[msg,b.dataset.note].filter(Boolean).join('\n')
        :[inferredNote,b.dataset.note,(b.dataset.score||'')+(v.side?'本轮支线，不消耗约会':picked?'再次点击可取消本次及后续选择':'选入本轮推演。改选会回退后续选择。')].filter(Boolean).join('\n');
    }
  }
  for(const edge of plan.paths)if(edge.a.blocked||edge.b.blocked){
    edge.el.style.opacity='.18'
  }
}
function restoreTrial(g,trial,{persist=true}={}){
  if(!Array.isArray(trial?.choices)||!Array.isArray(trial.side)||![0,1,2].includes(trial.round))return false;
  const records=trial.choices.filter(pair=>Array.isArray(pair)&&lookup.get(pair[0])?.game===g&&
    Number.isInteger(pair[1])&&lookup.get(pair[0]).items[pair[1]]);
  const side=trial.side.filter(k=>typeof k==='string'&&sideGame(k)===g&&lookup.get(k.split(':')[0]).items[k.split(':')[1]]?.side);
  const base=baseSnapshot(trial.bases?.[g],g);
  if(trial.bases?.[g]&&!base)return false;
  if(!base&&!records.length&&!side.length)return false;
  clearTrial(g);
  if(g===1)round=trial.round;
  setBase(g,base);
  for(const [id,i] of records)answers.set(id,i);
  for(const k of side)if(!baseStates[g]?.evidence.has(k))sidePicks.add(k);
  if(persist)saveRun();
  return true
}
