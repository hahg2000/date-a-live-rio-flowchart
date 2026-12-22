// A single hypothetical run is separate from the user's all-time read marks.
const trialKey='dal-trial-v1';
const firstSlots=[1,2,3].flatMap(d=>[firstMap(d,1),firstMap(d,2)]);
const answers=new Map(),sidePicks=new Set(),traces=[[],[],[],[]];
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
    if(code>=501&&code<=507)return [0,101,151,201,231][Number(s.slice(4,6))]+j*.1;
    if(code===608&&s==='608_11_21')return 85;
    if(code>=600)return 300+nodes.indexOf(n);
    return code*10+(s.endsWith('_99')?1:0)
  }
  return nodes.indexOf(n)
}
for(const n of nodes)phase.set(n.id,sequence(n));
function selectedMap(id){return lookup.get(id)?.items[answers.get(id)]}
function runSnapshot(){return {choices:[...answers],side:[...sidePicks],round}}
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
    for(const [id,i] of raw.choices){
      if(Number.isInteger(i)&&lookup.get(id)?.items[i])answers.set(id,i)
    }
    for(const k of raw.side||[]){
      const [id,i]=String(k).split(':');
      if(lookup.get(id)?.items[i]?.side)sidePicks.add(k)
    }
  }catch{answers.clear();sidePicks.clear()}
}
loadRun();
window.addEventListener('storage',e=>{
  if(e.key!==trialKey)return;
  answers.clear();sidePicks.clear();round=0;
  for(const stack of traces)stack.length=0;
  loadRun();
  if(view==='trial')decorate()
});
function remember(){
  const stack=traces[selected().game];
  stack.push(runSnapshot());if(stack.length>120)stack.shift()
}
function rewind(g,at){
  for(const id of answers.keys())if(lookup.get(id).game===g&&phase.get(id)>=at)answers.delete(id)
}
function changeTrial(id,i){
  const n=lookup.get(id),g=n.game;
  if(!n||!n.items[i])return;
  const problem=answers.get(id)===i?'':invalidChoice(id,i);
  if(problem){notify(problem);return}
  remember();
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
  const changes=parents.concat({id,i});
  const altered=changes.filter(p=>answers.has(p.id)&&answers.get(p.id)!==p.i);
  const cut=same?phase.get(id):Math.min(...altered.map(p=>phase.get(p.id)));
  if(Number.isFinite(cut))rewind(g,cut);
  if(!same)for(const p of changes)answers.set(p.id,p.i);
  if(g===1&&phase.get(id)<550&&answers.has(map5)&&invalidChoice(map5,answers.get(map5)))rewind(g,550);
  current=id;
  lastAction=same?'已回到这次选择之前':Number.isFinite(cut)?'已改选，后续重新推演':'';
  saveRun();renderList();decorate();
}
$('explain').onclick=()=>$('pointsHelp').showModal();
$('undo').onclick=()=>{
  const g=selected().game,prev=traces[g].pop();
  if(!prev)return;
  clearTrial(g);
  if(g===1)round=prev.round;
  for(const [id,i] of prev.choices)if(lookup.get(id).game===g)answers.set(id,i);
  for(const k of prev.side)if(sideGame(k)===g)sidePicks.add(k);
  lastAction='已撤回';saveRun();decorate()
};
$('restart').onclick=()=>{
  const g=selected().game;
  remember();clearTrial(g);
  saveRun();decorate();notify('已清空《'+titles[g]+'》本轮选择，可点“撤回”恢复。书签和游戏存档不变。')
};
$('round').onchange=e=>{
  remember();round=Number(e.target.value);clearTrial(1);
  lastAction='已切换周目，请重新点选';saveRun();decorate()
};

// A missing selection is unknown, not a zero score. Do not eliminate a route
// from the ranking until every applicable early appointment has been specified.
function scoring(slots,cast){
  const points=Object.fromEntries(cast.map(a=>[a,0]));
  let complete=0;
  for(const slot of slots){
    const v=selectedMap(slot);
    if(!v)continue;
    if(!Object.hasOwn(points,v.actor)){complete++;continue}
    let value=v.points;
    if(v.to){
      let opt=selectedMap(v.to);
      if(opt?.to)opt=selectedMap(opt.to);
      if(v.event==='2nd/507_04_24')opt=selectedMap(id2('507_04_24',1));
      if(!opt)continue;
      value=opt.points??0;
    }
    if(value===undefined)continue;
    points[v.actor]+=value;complete++
  }
  return {points,complete}
}
function firstState(){
  const {points,complete}=scoring(firstSlots,firstCast);
  const blocked={},ranked={},stops={},cast=round?firstCast:firstCast.slice(0,3);
  if(!round)for(const a of firstCast.slice(3))ranked[a]='首轮尚未开放';
  if(round<2)ranked['凛祢']='需先集齐五人好结局和 FLAG';
  if(complete===6){
    // 6/29 keeps two contenders on the first pass, three subsequently.
    // Ties and the fallback for nonpositive scores depend on other flags.
    const count=round?3:2;
    for(const a of cast){
      if(cast.filter(b=>points[b]>Math.max(points[a],0)).length>=count)
        ranked[a]='前六次约会中，其他角色的分数更高';
    }
  }
  Object.assign(blocked,ranked);
  const d4=[selectedMap(map4a),selectedMap(map4b)],d5=selectedMap(map5);
  for(const a of firstCast){
    const m=a==='折纸'?1:0;
    if(d4[m]&&d4[m].actor!==a)blocked[a]??='6/29 未去'+lastStops[firstCast.indexOf(a)].split(' → ')[0]+'见'+a;
    if(d5&&d5.event!=='1st/day05_'+codes[firstCast.indexOf(a)]+'2')
      blocked[a]??='6/30 没有接续'+a+'的约会';
  }
  let end=null;
  for(const [s,indices] of Object.entries(earlyEnds)){
    const id=id1(s);
    // The pond scene is also used on Friday. Its Thursday answer alone
    // cannot establish that the Friday route failed.
    if(s==='day04_TOUKA2'||!indices.includes(answers.get(id)))continue;
    const n=lookup.get(id);
    if(s.includes('RINNE')&&round<2)continue;
    if(!end||phase.get(id)<end.phase)end={id,phase:phase.get(id),text:n.chapter+' · '+nodeName(n)+' 进入坏结局'}
  }
  if(d5&&d5.event.startsWith('1st/day04_')&&(!end||end.phase>550))
    end={id:map5,phase:550,text:'6/30 补看前一天的约会，无法接续个人线'};
  for(const a of firstCast){
    const code=codes[firstCast.indexOf(a)],id=id1('day07_'+code+'1');
    if(answers.has(id))stops[a]=answers.get(id)===0?'FLAG':'好结局';
  }
  const arrived=firstCast.find(a=>!blocked[a]&&stops[a]);
  let text='前期选别人不会直接锁线，先看 6/29 能约到谁。';
  if(complete===6)text='已记录前六次约会。分数相同或不足时，候选人以游戏为准。';
  if(d4[0]||d4[1]){
    const viable=firstCast.filter(a=>!blocked[a]);
    text=viable.length?'6/29 仍可能进入：'+viable.join('、')+'。6/30 还要选对应约会。':'6/29 两次约会没有接上常规个人线。可撤回改选。'
  }
  if(answers.has(id1('day04_03')))text='同行决定当天剧情，6/30 还要满足约会条件。';
  if(d5){
    const prior=d4[d5.actor==='折纸'?1:0];
    text=prior?.actor===d5.actor&&!blocked[d5.actor]?
      '6/29 '+prior.text.split(' · ')[0]+' → 6/30 '+d5.text.split(' · ')[0]+'。已接上'+d5.actor+'线，还要避开坏结局。':
      '6/30 已选'+d5.text+'，还要核对 6/29 的对应约会。';
  }
  if(arrived)text=arrived+'线 · '+stops[arrived]+'（须已进入该线）';
  if(round===2&&answers.get(id1('day06_RINNE1b'))===1)text='凛祢线 · 真结局（须已进入该线）';
  if(end)text=end.text+'。可撤回或改选。';
  return {blocked,ranked,end,stops,text,points,complete}
}
const endingMenus=secondCast.map((_,i)=>nodes.filter(n=>n.endingThreshold&&n.id.startsWith('2nd/60'+(i+1)+'_')));
function personalOutcome(i){
  const sister=answers.get(id2('606_13_50'));
  const menus=endingMenus[i].filter(n=>i!==5||
    (sister===1?n.id!==id2('606_13_50',1):n.id!==id2('606_13_23')));
  if(!menus.length)return null;
  const limit=menus[0].endingThreshold;
  let total=0,unknown=0;
  for(const n of menus){
    const item=selectedMap(n.id);
    if(!item)unknown++;
    else total+=item.endingPoint
  }
  const result=total>=limit?'好结局':total+unknown<limit?'普通':'尚可分流';
  return {total,limit,unknown,result}
}
function secondState(){
  const {points,complete}=scoring(secondMaps,secondCast),blocked={};
  const remaining=4-complete;
  if(answers.get(id2('608_11_21'))===0){
    for(const a of secondCast)blocked[a]='选择了或守独立线';
  }else{
    for(const a of secondCast)if(points[a]+remaining<=2)blocked[a]='剩余约会全部加分也不足 3 点';
    if(answers.get(id2('608_11_21'))===1)blocked['或守']='已回到共通线'
  }
  const endings=Object.fromEntries(secondCast.map((actor,i)=>[actor,personalOutcome(i)]));
  const actor=secondCast.find((_,i)=>current.startsWith('2nd/60'+(i+1)+'_'));
  const route=endings[actor];
  let text='前四天的地图约会会影响入线。常规个人线的路线分须大于 2。';
  if(route&&!blocked[actor]&&current!==id2('606_20_00')){
    text=actor+'线 · 结局分 '+route.total+'，好结局门槛 '+route.limit+' 分。还剩 '+route.unknown+' 组计分选项未选。';
    if(route.result!=='尚可分流')text+=' 推演为'+(route.result==='普通'?'普通结局':'好结局')+'。'
  }
  return {blocked,points,complete,endings,text}
}
function thirdState(){
  const a=answers.get(id3('902_03_01')),b=answers.get(id3('903_01_01')),c=answers.get(id3('903_01_01',1));
  const d=answers.get(id3('903_02_01')),e=answers.get(id3('904_02_01'));
  const goals=new Set();
  const possible=x=>x===undefined?[0,1]:[x];
  for(const x of possible(a))for(const y of possible(b))for(const z of possible(c)){
    if(d!==0)goals.add('坏结局');
    if(d!==1){
      if(e!==1)goals.add('真结局');
      if(e!==0)goals.add(x+y+z>=3?'鞠奈结局':y?'或守结局':'凛绪与凛祢');
    }
  }
  return {blocked:{},goals,text:'攻略推演　'+[...goals].join(' / ')}
}
function stateFor(g){return [null,firstState,secondState,thirdState][g]()}
function invalidChoice(id,i,run=stateFor(lookup.get(id).game)){
  const n=lookup.get(id),v=n.items[i];
  if(n.game===1){
    if(run.end&&phase.get(id)>run.end.phase)return run.end.text+'，请先回到该选择改选';
    if(id===map4a||id===map4b||id===map5){
      if(run.ranked[v.actor])return run.ranked[v.actor];
      if(id===map5){
        const previous=selectedMap(v.actor==='折纸'?map4b:map4a);
        if(v.event.startsWith('1st/day05_')&&previous&&previous.actor!==v.actor)
          return '6/29 没完成对应约会，请先改选前一天的地图';
        if(v.event.startsWith('1st/day04_')&&previous?.actor===v.actor)
          return '已满足 6/29 的约会条件，应选择该角色的新地点';
      }
    }
    if(id===id1('day04_03'))return run.ranked[['十香','四糸乃','琴里','折纸','狂三'][i]];
    if(/^day0[57]_[A-Z]+[13]$/.test(stem(n)))return run.blocked[firstCast.find((a,i)=>stem(n).includes(codes[i]))||'凛祢'];
    if(stem(n).includes('RINNE')&&phase.get(id)>300)return run.blocked['凛祢'];
    const parent=origin.get(id.split('#')[0]);
    if(!n.map&&parent)return invalidChoice(parent.id,parent.i,run)
  }
  if(n.game===2&&/^60[1-7]/.test(stem(n))&&stem(n)!=='606_20_00')return run.blocked[secondCast[Number(stem(n)[2])-1]];
  if(n.game===3&&id===id3('904_02_01')&&answers.get(id3('903_02_01'))===1)return '第 3 天已提前结束';
  return ''
}

function pickTrial(n,i){
  if(!n.items[i].side){changeTrial(n.id,i);return}
  const k=n.id+':'+i;
  remember();
  if(sidePicks.has(k))sidePicks.delete(k);else sidePicks.add(k);
  current=n.id;saveRun();renderList();decorate()
}
function blockedReason(p,run){
  const n=lookup.get(p.ids[0]);
  const end=/(good|bad|flag)/.test(p.kind);
  if(run.goals&&end&&!run.goals.has(p.title))return '当前组合无法到达';
  if(!n){
    if(p.who&&p.title.includes('剧情继续'))return run.end?.text||run.blocked[p.who]||'';
    if(p.title==='IF 结局')return run.end?.text||run.blocked['凛祢']||'';
    return ''
  }
  if(n.game===1){
    if(run.end&&phase.get(n.id)>run.end.phase)return run.end.text;
    if(p.lastMap&&run.blocked[p.who]&&!selectedMap(map5)&&!mapEvents(map5,p.who).some(v=>v.event.startsWith('1st/day04_')))return run.blocked[p.who];
    if((p.who&&p.ids.some(id=>/^1st\/day0[45]_/.test(id)))&&run.ranked[p.who])return run.ranked[p.who];
    if(p.who&&/^day0[57]_/.test(stem(n))&&!p.lastMap){
      if(run.blocked[p.who])return run.blocked[p.who];
      if(end&&run.stops[p.who]&&p.title!==run.stops[p.who])return '来电选择不同';
    }
    if(p.who==='凛祢'&&stem(n).startsWith('day0')&&phase.get(n.id)>300)return run.blocked['凛祢']||'';
  }
  if(n.game===2&&/^60/.test(stem(n))&&stem(n)!=='606_20_00'){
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
  const g=plan.game,run=stateFor(g);
  $('round').hidden=g!==1;$('round').value=String(round);
  $('undo').disabled=!traces[g].length;
  $('possible').replaceChildren();
  const names=g===1?firstCast.concat('凛祢'):g===2?secondCast.concat('或守'):[];
  for(const name of names){
    const unavailable=run.blocked[name]||run.end?.text;
    const value=run.points[name];
    const tag=button(name+(Number.isFinite(value)?' '+value:''),'score'+(unavailable?' off':''),()=>{
      $('actor').value=$('actor').value===name?'':name;decorate()
    });
    tag.title=unavailable||'点此突出显示'+name;
    tag.setAttribute('aria-pressed',String($('actor').value===name));
    $('possible').append(tag)
  }
  const count=[...answers.keys()].filter(id=>lookup.get(id).game===g).length+[...sidePicks].filter(k=>sideGame(k)===g).length;
  $('restart').disabled=count===0;
  const target=$('actor').value;
  const problem=target&&run.blocked?.[target];
  $('feedback').textContent=g===3?'按手册点选，未选的答案保留全部可能。':
    '路线分 · 已计入 '+run.complete+' / '+(g===1?'6':'4')+' 次约会。选项旁是加减分，角色旁是累计分。';
  $('runtext').textContent=(lastAction?lastAction+'　':'')+(problem?target+'线排除 · '+problem:run.text);
  $('runtext').title='本轮推演 · 已记录 '+count+' 项。改选已记录的答案会撤回其后的选择。';
  lastAction='';
  for(const p of plan.items){
    const why=blockedReason(p,run);p.blocked=!!why;
    const card=p.el;
    card.classList.toggle('ruledout',!!why);
    if(why){card.setAttribute('data-reason',why);card.title=why}
    else if(card.hasAttribute('data-reason')){card.removeAttribute('data-reason');card.removeAttribute('title')}
    if(!p.inline)continue;
    for(const b of card.querySelectorAll('.pick')){
      const id=b.dataset.node,i=Number(b.dataset.option),n=lookup.get(id),v=n.items[i];
      const picked=v.side?sidePicks.has(id+':'+i):answers.get(id)===i;
      b.classList.toggle('picked',picked);b.setAttribute('aria-pressed',String(picked));
      const msg=v.side?'':invalidChoice(id,i,run);
      b.classList.toggle('conflict',!!msg);
      b.title=msg||(b.dataset.score||'')+(v.side?'本轮支线，不消耗约会':picked?'再次点击撤回到这里':'选入本轮推演。改选会回退后续选择。');
    }
  }
  for(const edge of plan.paths)if(edge.a.blocked||edge.b.blocked){
    edge.el.style.opacity='.18'
  }
}
function restoreTrial(g,trial,replace){
  if(!Array.isArray(trial?.choices)||!Array.isArray(trial.side)||![0,1,2].includes(trial.round))return false;
  const records=trial.choices.filter(pair=>Array.isArray(pair)&&lookup.get(pair[0])?.game===g&&
    Number.isInteger(pair[1])&&lookup.get(pair[0]).items[pair[1]]);
  const side=trial.side.filter(k=>typeof k==='string'&&sideGame(k)===g&&lookup.get(k.split(':')[0]).items[k.split(':')[1]]?.side);
  if(!records.length&&!side.length)return false;
  if(replace)remember();
  clearTrial(g);
  if(g===1)round=trial.round;
  for(const [id,i] of records)answers.set(id,i);
  for(const k of side)sidePicks.add(k);
  saveRun();return true
}
