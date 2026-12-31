// Shared rendering for the guide and the isolated trial.
const lastStops=['校门口 → 车站前','神社 → 住宅街','楼梯平台 → 校门口','教室 → 教室','走廊 → 走廊'];
const map4a=firstMap(4,1),map4b=firstMap(4,2),map5=firstMap(5,2);
const brokenRouteNote='非入线事件：选择后无法进入个人线，将触发共通坏结局（Memory 159）';
const endingRules=(typeof data!=='undefined'&&data&&data.endingRules)||null;
const independentEndings=endingRules?.independent||{};
const independentEnding=(id,i)=>independentEndings[id+':'+i]||null;
const isBrokenRoute=(n,i)=>n?.id===map5&&!!n.items?.[i]?.event?.startsWith('1st/day04_');
const isMemory159Option=(n,i)=>!!endingRules?.memory159Options?.[n?.id]?.includes(i);
function endingOptionNote(n,i){
  if(!n)return '';
  const independent=independentEnding(n.id,i);
  if(independent)return '独立 BE：'+independent.script+'（'+independent.name+'） · 不进入 Memory 159';
  if(isBrokenRoute(n,i)||isMemory159Option(n,i))return brokenRouteNote;
  if(n.game===3&&stem(n)==='903_02_01'&&i===1)
    return '独立 BE：3rd/903_03_01（第三次选 B） · 不进入 Memory 159';
  if(n.game!==1)return '';
  const s=stem(n);
  if(s==='day04_TOUKA2')
    return '6/29 两选项主线相同，不直接触发 BE；若 6/29·地图 1 为折纸且地图 2 未选折纸，将进入共通坏结局（Memory 159）';
  if(['day04_YOSHINO2','day04_KOTORI2','day04_KURUMI2'].includes(s))
    return '若 6/29·地图 1 为折纸且地图 2 未选折纸，将进入共通坏结局（Memory 159）';
  if(s==='day04_ORIGAMI1')
    return '若 6/29·地图 2 未继续选折纸，将进入共通坏结局（Memory 159）';
  if(n.id===map5&&n.items?.[i]?.event?.startsWith('1st/day05_'))
    return '若 6/29 未取得对应角色进度 1，将无法进入个人线并触发共通坏结局（Memory 159）';
  if(s==='day05_ORIGAMI2')
    return '需 6/29·地图 2 已选折纸；否则进入共通坏结局（Memory 159）';
  if(['day05_TOUKA2','day05_KOTORI2','day05_YOSHINO2','day05_KURUMI2'].includes(s))
    return '若 6/29 未取得对应角色进度 1，将触发共通坏结局（Memory 159）';
  return ''
}
const roundActorByCode={KURUMI:'狂三',KOTORI:'琴里',RINNE:'凛祢'};
const companionCast=['十香','四糸乃','琴里','折纸','狂三'];
const mariaFlag=data.trialRules.unlocks.maria.local;
const roundReasons={28:unlockInfo.rinne.label,29:'首轮尚未开放',[mariaFlag]:unlockInfo.maria.label};
// The entrance scene contains both answers. Only a subsequent Maria
// script proves the route, even if the nearest menu is already behind us.
function mariaStage(script){
  if(!/^2nd\/60[89]_/.test(script))return '';
  return /^2nd\/608_1[01]_/.test(script)?'menu':'route'
}
// Same playthrough gates as the trial view, read from the active save slot.
function roundLocksFromRow(row){
  const flags=roundGateFlags(row);
  if(saveGame(row)===2)return flags?.[mariaFlag]===0?{'或守':roundReasons[mariaFlag]}:{};
  if(!flags||flags.length<30||flags[28]==null||flags[29]==null)return null;
  const locked={};
  if(Number(flags[29])!==1)locked['狂三']=locked['琴里']=roundReasons[29];
  if(Number(flags[28])!==1)locked['凛祢']=roundReasons[28];
  return locked
}
function scoreButton(name,value,description,unavailable){
  const actor=$('actor');
  const tag=button(name,'score'+(unavailable?' off':''),()=>{
    actor.value=actor.value===name?'':name;decorate()
  });
  tag.style.setProperty('--tone',tones[actors.indexOf(name)]);
  if(value!=null)tag.append(el('b','',String(value)));
  const rinneNote=name==='凛祢'?'Prm[7] 是事件计数，不计入 6/29 主线排名。置灰仅提示真结局线未解锁（0x8100[28]），与共通「给凛祢加油后」无关':'';
  tag.title=[description,rinneNote,unavailable,'点击切换突出显示'+name].filter(Boolean).join(' · ');
  tag.setAttribute('aria-pressed',String(actor.value===name));
  return tag
}

function paintGuideScores(row){
  const bar=$('guideScores'),game=plan.game;
  bar.replaceChildren();
  if(!row?.prm||saveGame(row)!==game)return;
  const source=row.live?'实时状态':'存档 #'+slotLabel(row);
  if(game===3){
    bar.append(el('span','muted','结局计数 A '+paramValue(522,row.prm[522])+' · B '+paramValue(523,row.prm[523])));
    return
  }
  const locks=game===1?roundLocksFromRow(row):null;
  scoreCast[game].forEach((name,i)=>{
    const key=scoreIndex(game,i),value=paramValue(key,row.prm[key]);
    const ending=game===2?' · 结局分 '+paramValue(key+8,row.prm[key+8]):'';
    const hint=source+' · '+(key===7?'事件计数':'路线分')+' '+value+'（Prm['+key+']）'+ending;
    bar.append(scoreButton(name,value,hint,locks?.[name]))
  })
}
function roundLockReason(n,optionIndex,locks){
  if(!locks||!n)return '';
  if(n.game===2&&data.roundGates[n.id]?.includes(mariaFlag))return locks['或守']||'';
  if(n.game!==1)return '';
  if(n.map){
    const actor=n.items?.[optionIndex]?.actor;
    return actor&&locks[actor]||''
  }
  const s=stem(n).toUpperCase();
  if(s==='DAY04_03'){
    const actor=companionCast[optionIndex];
    return actor&&locks[actor]||''
  }
  for(const [code,actor] of Object.entries(roundActorByCode))
    if(s.includes(code))return locks[actor]||'';
  return ''
}
// Node-level playthrough gate. A card is round-locked only when one of its real
// decision nodes needs 0x8100[28]/[29] that the current save lacks — never just
// because its actor label is 凛祢/琴里/狂三. Common scenes (e.g. the 6/27 Rinne
// cheer scene) are absent from data.roundGates and stay reachable.
function roundGateFlags(row){
  if(row?.flags_8100?.[0]===1||row?.script&&saveGame(row)!==plan?.game)return null;
  return Array.isArray(row?.flags_8100)?row.flags_8100:null
}
function missingRoundGate(key,flags){
  const bit=data.roundGates?.[key]?.find(f=>flags[f]!=null&&Number(flags[f])!==1);
  return bit?roundReasons[bit]+'（0x8100['+bit+']=1）':''
}
function cardRoundLock(p,flags){
  if(!flags||!p)return '';
  // Some events have no menu or .pick in the overview. Check the actual
  // places on both maps. A mixed group stays available if any place is open.
  if(p.who&&p.places?.length){
    const reasons=p.places.map(({id,i})=>optionRoundLock(id,i,flags));
    return reasons.every(Boolean)?reasons[0]:''
  }
  const keys=new Set();
  // Only an actor-specific card aggregates its picks; a whole-map hub (no who)
  // lists every place and must not be greyed just because some places are gated.
  if(p.el&&p.who)for(const b of p.el.querySelectorAll('.pick[data-node]')){
    const id=b.dataset.node,n=lookup.get(id);
    keys.add(n?.map?id+':'+b.dataset.option:id)
  }
  for(const id of planNodeIds(p))keys.add(id);
  for(const k of keys){
    const reason=missingRoundGate(k,flags);
    if(reason)return reason
  }
  return ''
}
function optionRoundLock(id,i,flags){
  if(!flags)return '';
  return missingRoundGate(lookup.get(id)?.map?id+':'+i:id,flags)
}
function jumpOnAtlas(id,card){
  if(plan)plan.chosen=card;
  current=id;
  if(view!=='trial')persist();
  if(plan?.game!==selected().game)$('toc').replaceChildren();
  render({keepZoom:true});
  if(innerWidth<=820)stage.scrollIntoView({block:'center'});
  locate(true,{keepZoom:true})
}

// Marking is opt-in and never calls the simulation or changes the pinned save.
let editingSeen=false;
$('editSeen').onclick=()=>{
  editingSeen=!editingSeen;
  decorate()
};
function toggleSeen(n,i){
  if(!editingSeen||view!=='guide')return;
  const k=n.id+':'+i;
  if(marks.has(k))marks.delete(k);else marks.add(k);
  persist();render()
}
// Only unanimous save deductions form a route. An ambiguous segment stays
// unlit instead of being drawn as if the game had confirmed it.
function derivedRouteFocus(evidence){
  const empty={active:false,edges:new Set(),cards:new Set()};
  if(!plan||!evidence?.size)return empty;
  const confirmed=new Map();
  for(const key of evidence.keys()){
    const cut=key.lastIndexOf(':');
    if(cut<1)continue;
    const id=key.slice(0,cut),opt=Number(key.slice(cut+1));
    const n=lookup.get(id);
    if(!n?.items?.[opt])continue;
    if(!confirmed.has(id))confirmed.set(id,new Set());
    confirmed.get(id).add(opt)
  }
  if(!confirmed.size)return empty;
  const itemNodes=new Map();
  const nodesOf=p=>{
    if(itemNodes.has(p))return itemNodes.get(p);
    const ids=new Set(planNodeIds(p));
    if(p.el)for(const b of p.el.querySelectorAll('.pick[data-node]'))ids.add(b.dataset.node);
    itemNodes.set(p,ids);return ids
  };
  const choices=new Map();
  for(const p of plan.items){
    const ids=nodesOf(p),list=[];
    for(const id of ids)for(const opt of confirmed.get(id)||[]){
      const n=lookup.get(id),v=n.items[opt];
      if(v)list.push({id,opt,n,v})
    }
    if(list.length)choices.set(p,list)
  }
  const outgoing=new Map();
  for(const edge of plan.paths){
    if(!outgoing.has(edge.a))outgoing.set(edge.a,[]);
    outgoing.get(edge.a).push(edge)
  }
  const hasNode=(item,id)=>!!id&&nodesOf(item).has(id);
  const terminal=p=>choices.get(p)?.some(c=>independentEnding(c.id,c.opt));
  const reached=p=>[...nodesOf(p)].some(id=>confirmed.has(id)||activeSave()?.nodeId===id);
  const matches=(edge,c)=>{
    const {id,opt,n,v}=c,b=edge.b;
    if(independentEnding(id,opt))return 0;
    if(edge.a.inline&&id.startsWith('1st/day03_')){
      if(b.answer?.[0]===id)return b.answer[1]===opt?2:0;
      if(id===id1('day03_01b')){
        if(hasNode(b,id1('day03_YOSHINO0')))return opt===0?2:0;
        return opt!==0&&reached(b)?1:0
      }
      if(data.transitionDag.repeats.includes(id))return reached(b)?1:0;
      if(!n.map&&!v.to&&b.kind.includes('ghost'))return 1;
      if(hasNode(b,id1('day03_KURUMI3'))&&!reached(b))return 0
    }
    if(v.to&&hasNode(b,v.to))return 2;
    if(n.map&&v.actor&&b.who===v.actor&&(b.placeMaps||[]).includes(id))return 2;
    if(Array.isArray(v.next)&&v.next.some(to=>hasNode(b,to)))return 1;
    if(!n.map&&!v.to&&Array.isArray(n.next)&&n.next.some(to=>hasNode(b,to)))return 1;
    return 0
  };
  const edges=new Set(),cards=new Set(),selected=new Set();
  for(const [p,list] of choices){
    const outs=outgoing.get(p)||[];
    if(!outs.length||terminal(p))continue;
    const hit=new Set();
    for(const edge of outs){
      let kind=0;
      for(const c of list)kind=Math.max(kind,matches(edge,c));
      if(!kind)continue;
      hit.add(edge);edges.add(edge);
      // Only a real branch target continues the route; reaching a common
      // merge scene stops the highlight at the convergence card.
      if(kind===2)selected.add(edge.b)
    }
    if(hit.size&&outs.length>1)
      for(const edge of outs)if(!hit.has(edge))cards.add(edge.b);
    if(list.some(c=>!c.n.map))selected.add(p)
  }
  for(const p of selected){
    const outs=outgoing.get(p)||[];
    // Reaching a menu proves its incoming edge only. Stop at the save
    // until its own answer is established by the script/line and state.
    const here=activeSave()?.nodeId;
    if(terminal(p)||here&&hasNode(p,here)&&!confirmed.has(here))continue;
    if([...nodesOf(p)].some(id=>data.transitionDag.repeats.includes(id))&&!outs.some(e=>reached(e.b)))continue;
    if(outs.length===1)edges.add(outs[0])
  }
  for(const p of selected)cards.delete(p);
  for(const edge of edges)cards.delete(edge.b);
  return {active:edges.size>0,edges,cards}
}
function paintMarks(evidence,row=activeSave()){
  const trial=view==='trial',label=evidence.size?evidenceLabel(row):'';
  const roundLocks=trial?null:roundLocksFromRow(row);
  const edit=$('editSeen');
  edit.hidden=view!=='guide';
  if(edit.hidden)editingSeen=false;
  edit.setAttribute('aria-pressed',String(editingSeen));
  edit.textContent=editingSeen?'完成标记':'标记已看';
  const guideHint=!revealed?'只读查看':revealed.size?'本机已看':'取消「隐藏未看过」可查看全部选项';
  $('legend').textContent=editingSeen?'点地点或回答标记已看，再点取消':(trial?'✓ 本轮选择':guideHint)+(label?'　● '+label:'');
  for(const card of world.querySelectorAll('.inlinebox')){
    const head=card.querySelector('.in-head');
    head.querySelector('.inferred-tag')?.remove();
    let count=0;
    const hits=[];
    const options=card.querySelectorAll('.pick');
    for(const b of options){
      const {node,option}=b.dataset, k=node+':'+option;
      const proof=evidence.get(k), history=revealed?.get(k);
      const n=lookup.get(node);
      const lockReason=roundLockReason(n,Number(option),roundLocks);
      const ambiguity=evidence.ambiguity?.get(node);
      // A seen choice can reveal its text without giving away its ending.
      const titleOnly=(!proof&&history?.titleOnly)||(revealed&&b.matches('.danger,.independent-be,.to-memory159'));
      const hidden=!canShow(node,option)&&!proof;
      if(!hidden)count++;
      if(proof)hits.push(optionText(n.items[option])+' · '+proof);
      b.classList.toggle('inferred',!!proof);
      b.classList.toggle('conflict',!!lockReason&&!proof);
      b.classList.toggle('concealed',hidden);
      b.classList.toggle('title-only',!!titleOnly);
      if(!trial)b.disabled=!editingSeen||(!!lockReason&&!proof);
      if(editingSeen)b.setAttribute('aria-pressed',String(marks.has(k)));
      else b.removeAttribute('aria-pressed');
      const action=editingSeen?(marks.has(k)?'取消手动标记':'标记已看'):trial?'':hidden?'取消“隐藏未看过”可查看':'只读查看';
      const reason=proof?label+' · '+proof:history?.why;
      const ambiguityText=!proof&&ambiguity
        ? (ambiguity.options>1
          ? '6/26–6/28 推导 · 该节点存在 '+ambiguity.options+' 种可选分支（共 '+ambiguity.paths+' 种可行组合），未唯一反推'
          : '6/26–6/28 推导 · 仅 '+ambiguity.visited+'/'+ambiguity.paths+' 种可行组合经过此节点，未唯一反推')
        : '';
      const notes=[reason,lockReason,ambiguityText,revealed?'':b.dataset.note].filter(Boolean).join('\n');
      const name=hidden?b.dataset.unknown:titleOnly?optionText(n.items[option]):directoryName(n)+' · '+b.dataset.label;
      b.setAttribute('aria-label',[name,hidden?'':notes,action].filter(Boolean).join(' · '));
      b.title=hidden?name+' · '+action:[notes,(titleOnly?'':b.dataset.score||'')+action].filter(Boolean).join('\n')
    }
    const progress=head.querySelector('.map-progress');
    if(progress)progress.textContent=revealed?'（'+count+'/'+options.length+'）':'';
    for(const line of card.querySelectorAll('.replay-text')){
      const {node,option,place}=line.dataset;
      const hide=!canShow(map5,place)||!canShow(node,option);
      line.textContent=String.fromCharCode(65+Number(option))+' · '+(hide?'未走过':displayText(lookup.get(node).items[option].text))
    }
    if(hits.length&&head.classList.contains('tag-room')){
      const tag=el('span','inferred-tag',label);
      tag.title=hits.join('\n');
      head.append(tag)
    }
  }
}

function choiceTag(n,i){
  const v=n.items[i],effect=consequence(n,i);
  if(effect)return effect;
  if(v.side)return '支线';
  if(v.points!==undefined)return (v.points>0?'+':'')+v.points+' 分';
  if((n.id===map4a&&v.actor!=='折纸')||(n.id===map4b&&v.actor==='折纸'))return '关键';
  if(n.id===map5)return isBrokenRoute(n,i)||isMemory159Option(n,i)?'断线 / BE':'入线';
  if(v.to&&!n.map)return '有后续';
  return ''
}
function answerButton(n,i,placeLabel=''){
  const v=n.items[i];
  const b=button('','pick',view==='trial'?()=>pickTrial(n,i):()=>toggleSeen(n,i));
  b.disabled=view!=='trial';
  b.dataset.node=n.id;b.dataset.option=i;
  b.dataset.unknown=n.map?'地点 '+String(i+1).padStart(2,'0'):String.fromCharCode(65+i)+' · 未走过';
  if(!n.map)b.append(el('b','letter',String.fromCharCode(65+i)));
  else b.classList.add('place-choice');
  const body=el('span','pick-body'), content=el('span','word');
  const label=optionText(v);
  fillDisplayWord(content,placeLabel||label);
  body.append(content);
  const tag=choiceTag(n,i);
  if(tag){
    const danger=/坏结局|风险|断线|BE/.test(tag), negative=/^-/.test(tag);
    const tone=danger||negative?' negative':tag==='支线'?' side':tag==='0 分'?' zero':'';
    const metric=el('span','effect'+tone,tag);
    body.append(metric);if(danger)b.classList.add('danger');
  }
  b.append(body);
  if(isBrokenRoute(n,i)||isMemory159Option(n,i))b.classList.add('to-memory159');
  if(independentEnding(n.id,i))b.classList.add('independent-be');
  const note=endingOptionNote(n,i);
  if(note)b.dataset.note=note;
  b.dataset.label=(label+' '+tag).trim();
  if(v.points!==undefined)b.dataset.score=(v.actor||nodeName(n).split(' · ')[0])+'路线分 '+(v.points>0?'+':'')+v.points+'。';
  return b
}

// The overview and event cards repeat location names and some answers outside
// the choice buttons. Filter those captions too, including their hover text.
function paintCaption(p){
  if(view==='trial'&&p.inline)return;
  let {title,sub}=p;
  const cardIds=planNodeIds(p);
  const first=lookup.get(cardIds[0]);
  if(revealed){
    if(p.places){
      const places=p.places.filter(v=>canShow(v.id,v.i)).map(v=>v.item.text.split(' · ')[0]);
      if(p.place!==undefined&&!places.length)title='地点 '+String(p.place+1).padStart(2,'0');
      sub=[...new Set(places)].join(' / ').replace('物理准备室 / 校门口 / 高台','物理准备室等 3 处');
    }
    if(p.stops){
      const confirmed=p.stops.every((id,j)=>lookup.get(id).items.some((v,i)=>
        v.actor===p.who&&v.event.startsWith('1st/day0'+(4+j)+'_')&&canShow(id,i)));
      if(!confirmed)sub=''
    }
    if(p.answer&&!canShow(...p.answer)){
      if(first?.scene)title=directoryName(first);
      sub=''
    }
    if(p.walkthrough||p.kind.includes('bad'))sub=''
  }
  if(p.caption)p.caption.textContent=displayText(title);
  if(p.subtitle){
    p.subtitle.textContent=displayText(sub);
    p.subtitle.hidden=!sub
  }
  if(!p.inline){
    const menus=cardIds.map(id=>lookup.get(id)).filter(Boolean);
    const risk=!revealed&&!p.kind.includes('good')&&menus.some(n=>earlyEnds[stem(n)]);
    p.el.classList.toggle('risk',risk);
    const names=menus.map(n=>n.chapter+' · '+directoryName(n));
    p.originalTitle=view==='trial'&&p.tip?p.tip:names.join(' / ')+(risk?' · 含独立 BE 选项':'');
    p.el.title=p.originalTitle;
    p.el.setAttribute('aria-label',[title,sub,p.originalTitle].filter(Boolean).join(' '))
  }
}
function inlineCard(p){
  if((!p.ids.length&&!p.placeCard)||/(good|flag|bad)/.test(p.kind))return;
  const n=lookup.get(planNodeIds(p)[0]);
  const map=n.map&&!p.who&&p.place===undefined;
  const box=el('section','flowbox inlinebox '+p.kind+(map?' mapbox':''));
  box.style.width=p.width+'px';
  if(p.who)box.style.setProperty('--tone',tones[actors.indexOf(p.who)]);
  const head=button('','in-head',()=>jumpOnAtlas(n.id,p));
  head.title='定位到此节点';
  if(view==='trial'&&unlockInfo[p.check])head.title+='\n'+unlockInfo[p.check].goal+unlockInfo[p.check].route;
  const title=el('span','in-title');
  title.append(p.caption=document.createTextNode(p.title));
  if(map)title.append(el('span','map-progress'));
  if(p.sub&&!/^选择 \d+|^\d+ 个选项|^含支线/.test(p.sub))title.append(p.subtitle=el('small','',p.sub));
  head.append(title);
  box.append(head);
  const body=el('div',map?'chips':'responses');
  if(map){
    const count=n.items.length;
    const cols=count<=10?5:count<=12?6:Math.ceil(count/3);
    body.style.gridTemplateColumns='repeat('+cols+',minmax(0,1fr))';
    n.items.forEach((v,i)=>body.append(answerButton(n,i)));
  }else if(p.lastMap){
    const last=lookup.get(map5);
    for(const [i,v] of last.items.entries()){
      if(v.actor!==p.who)continue;
      body.append(answerButton(last,i,v.text.split(' · ')[0]));
      if(!v.to)continue;
      if(v.event.startsWith('1st/day04_')){
        const again=lookup.get(v.to);
        again.items.forEach((opt,j)=>{
          const line=el('div','replay-text',String.fromCharCode(65+j)+' · '+displayText(opt.text));
          Object.assign(line.dataset,{node:again.id,option:j,place:i});
          body.append(line)
        });
      }else{
        const next=lookup.get(v.to);
        next.items.forEach((_,j)=>body.append(answerButton(next,j)))
      }
    }
  }else if(n.map){
    n.items.forEach((v,i)=>{
      if(p.place===i||p.who&&v.actor===p.who)body.append(answerButton(n,i,'选'+v.text.split(' · ')[0]))
    })
  }else{
    for(const id of p.ids){
      const m=lookup.get(id);
      if(m.map)continue;
      m.items.forEach((_,i)=>body.append(answerButton(m,i)))
    }
  }
  box.append(body);p.el=box;p.inline=true;
}
function expandInline(g){
  // Measure wrapped text before routing the wires. Grouping by the previous
  // row preserves the original split / merge structure at all font sizes.
  const factor=g.game===2?1.73:g.game===1?1.52:1.50;
  g.w*=factor;
  const measure=el('div','measuring');
  document.body.append(measure);
  const main=[],extra=[];
  for(const p of g.items){
    p.base=p.y;p.x*=factor;p.width*=factor;
    if(p.kind.includes('label')&&!p.kind.includes('map-name'))p.width=Math.max(138,p.width);
    if(p.ids.length||p.placeCard){
      const n=lookup.get(planNodeIds(p)[0]);
      if(n.map&&!p.who&&p.place===undefined)p.width=g.game===3?1120:g.game===2?1350:1250;
      if(p.lastMap&&!n.map){
        const preferred=p.ids.find(id=>id.startsWith('1st/day05_'));
        if(preferred)p.ids=[preferred];
        else p.ids=[map5]
      }
      inlineCard(p);
    }
    if(p.who==='或守'&&p.base>41&&p.base<g.h-100)extra.push(p);
    else main.push(p)
  }
  for(const p of g.items)if(p.inline)measure.append(p.el);
  const events=g.items.filter(p=>p.inline&&!p.kind.includes('tiny')&&p.el.querySelector('.responses > .pick'));
  for(const p of events){
    p.width=Math.max(240,p.width);
    p.el.style.width=p.width+'px'
  }
  // Role / place event cards share one width per row so their option badges line
  // up on a single right-hand axis; long answers wrap to 2-3 lines instead of
  // pushing the badge to a corner. Structural (hub/choice/gate) cards keep width.
  const GAP=4;
  const roleLike=p=>/role|special/.test(p.kind)||p.place!==undefined;
  const desired=g.game===1?250:260;
  const rowOf=new Map();
  for(const p of g.items){
    let key=null;
    for(const k of rowOf.keys())if(Math.abs(k-p.base)<36){key=k;break}
    if(key===null){key=p.base;rowOf.set(key,[])}
    rowOf.get(key).push(p)
  }
  for(const row of rowOf.values()){
    const roles=row.filter(p=>events.includes(p)&&roleLike(p));
    if(!roles.length)continue;
    let W=desired;
    const sorted=[...roles].sort((a,b)=>a.x-b.x);
    for(let i=1;i<sorted.length;i++)W=Math.min(W,sorted[i].x-sorted[i-1].x-GAP);
    for(const p of roles)for(const q of row){
      if(q===p||roles.includes(q)||!q.width)continue;
      if(/band|label/.test(q.kind))continue;
      if(q.x>p.x)W=Math.min(W,2*(q.x-q.width/2-GAP-p.x));
      else if(q.x<p.x)W=Math.min(W,2*(p.x-(q.x+q.width/2+GAP)))
    }
    W=Math.max(240,Math.round(W));
    for(const p of roles){p.width=W;p.el.style.width=W+'px'}
  }
  for(const p of g.items)if(p.inline){
    p.height=p.el.offsetHeight+2;
    // A slot change must not wrap the header after connectors were measured.
    // Narrow titles retain the dot, dashed choice and evidence tooltip.
    const head=p.el.querySelector('.in-head');
    if(head.clientWidth-head.firstElementChild.offsetWidth>=108)head.classList.add('tag-room')
  }
  measure.remove();
  main.sort((a,b)=>a.base-b.base);
  const rows=[];
  for(const item of main){
    const tail=rows.at(-1);
    if(tail&&item.base-tail[0].base<36)tail.push(item);
    else rows.push([item])
  }
  let y=22;
  for(const row of rows){
    const h=Math.max(...row.map(p=>p.height));
    const center=y+h/2;
    for(const p of row){
      p.y=center;
      if(p.x<160&&p.kind.includes('label')&&row.some(q=>q!==p&&q.x<160))p.y+=p.base===row[0].base?-17:17;
      if(p.kind==='band')p.height=h+16
    }
    y+=h+47
  }
  g.h=y-23;
  if(extra.length){
    const top=main.find(p=>p.who==='或守'),bottom=main.find(p=>p.who==='或守'&&p.kind.includes('good'));
    const gap=(bottom.y-bottom.height/2-top.y-top.height/2-extra.reduce((sum,p)=>sum+p.height,0))/(extra.length+1);
    let point=top.y+top.height/2;
    for(const p of extra){
      p.y=point+gap+p.height/2;point=p.y+p.height/2
    }
  }
  const paths=g.paths.splice(0);
  for(const edge of paths)g.link(edge.a,edge.b,edge.style,edge.who,edge.side);
}
