// Shared rendering for the guide, the isolated trial and the local assistant.
const lastStops=['校门口 → 车站前','神社 → 住宅街','楼梯平台 → 校门口','教室 → 教室','走廊 → 走廊'];
const map4a=firstMap(4,1),map4b=firstMap(4,2),map5=firstMap(5,2);
function jumpOnAtlas(id){
  current=id;
  if(view!=='trial')persist();
  full=true;
  if(plan?.game!==selected().game)$('toc').replaceChildren();
  render();
  if(innerWidth<=820)stage.scrollIntoView({block:'center'});
  locate(true)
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
function paintMarks(evidence,row=activeSave()){
  const trial=view==='trial',label=evidence.size?evidenceLabel(row):'';
  const edit=$('editSeen');
  edit.hidden=view!=='guide'||!full;
  if(edit.hidden)editingSeen=false;
  edit.setAttribute('aria-pressed',String(editingSeen));
  edit.textContent=editingSeen?'完成标记':'标记已看';
  $('legend').textContent=editingSeen?'点地点或回答标记已看，再点取消':(trial?'✓ 本轮选择':revealed?'本机已看':'只读查看')+(label?'　● '+label:'');
  for(const card of world.querySelectorAll('.inlinebox')){
    const head=card.querySelector('.in-head');
    head.querySelector('.inferred-tag')?.remove();
    let count=0;
    const hits=[];
    const options=card.querySelectorAll('.pick');
    for(const b of options){
      const {node,option}=b.dataset, k=node+':'+option;
      const proof=evidence.get(k), history=revealed?.get(k);
      const titleOnly=!proof&&history?.titleOnly;
      const hidden=!canShow(node,option)&&!proof;
      if(!hidden)count++;
      if(proof)hits.push(lookup.get(node).items[option].text+' · '+proof);
      b.classList.toggle('inferred',!!proof);
      b.classList.toggle('concealed',hidden);
      b.classList.toggle('title-only',!!titleOnly);
      if(!trial)b.disabled=!editingSeen;
      if(editingSeen)b.setAttribute('aria-pressed',String(marks.has(k)));
      else b.removeAttribute('aria-pressed');
      const action=editingSeen?(marks.has(k)?'取消手动标记':'标记已看'):trial?'':hidden?'取消“隐藏未看过”可查看':'只读查看';
      const reason=proof?label+' · '+proof:history?.why;
      const n=lookup.get(node);
      const name=hidden?b.dataset.unknown:titleOnly?n.items[option].text:directoryName(n)+' · '+b.dataset.label;
      b.setAttribute('aria-label',[name,reason,action].filter(Boolean).join(' · '));
      b.title=hidden?name+' · '+action:[reason,(titleOnly?'':b.dataset.score||'')+action].filter(Boolean).join('\n')
    }
    const progress=head.querySelector('.map-progress');
    if(progress)progress.textContent=revealed?'（'+count+'/'+options.length+'）':'';
    for(const line of card.querySelectorAll('.replay-text')){
      const {node,option,place}=line.dataset;
      const hide=!canShow(map5,place)||!canShow(node,option);
      line.textContent=String.fromCharCode(65+Number(option))+' · '+(hide?'未走过':lookup.get(node).items[option].text)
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
  if(n.id===map5)return v.event.startsWith('1st/day04_')?'补看 · 风险':'入线';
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
  const content=el('span','word',placeLabel||v.text);b.append(content);
  const tag=choiceTag(n,i);
  if(tag){
    const bad=/坏结局|风险|^-/.test(tag);
    const metric=el('span','effect'+(bad?' negative':''),tag);
    b.append(metric);if(bad)b.classList.add('danger');
  }
  b.dataset.label=(v.text+' '+tag).trim();
  if(v.points!==undefined)b.dataset.score=(v.actor||nodeName(n).split(' · ')[0])+'路线分 '+(v.points>0?'+':'')+v.points+'。';
  return b
}

// The overview and event cards repeat location names and some answers outside
// the choice buttons. Filter those captions too, including their hover text.
function paintCaption(p){
  if(view==='trial')return;
  let {title,sub}=p;
  const cardIds=planNodeIds(p);
  const first=lookup.get(cardIds[0]);
  if(revealed){
    if(p.placeMaps){
      const places=p.placeMaps.flatMap(id=>lookup.get(id).items.flatMap((v,i)=>{
        if(p.place!==undefined?i!==p.place:v.actor!==p.who)return [];
        return canShow(id,i)?[v.text.split(' · ')[0]]:[]
      }));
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
    if(p.walkthrough)sub=''
  }
  if(p.caption)p.caption.textContent=title;
  if(p.subtitle){
    p.subtitle.textContent=sub;
    p.subtitle.hidden=!sub
  }
  if(!p.inline){
    const names=cardIds.map(id=>lookup.get(id)).filter(Boolean).map(n=>n.chapter+' · '+directoryName(n));
    p.originalTitle=names.join(' / ')+(p.el.classList.contains('risk')?' · 含坏结局选项':'');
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
  const head=button('','in-head',()=>jumpOnAtlas(n.id));
  head.title='定位到此节点';
  const title=el('span','in-title');
  title.append(p.caption=document.createTextNode(p.title));
  if(map)title.append(el('span','map-progress'));
  if(p.sub&&!/^选择 \d+|^\d+ 个选项|^含支线/.test(p.sub))title.append(p.subtitle=el('small','',p.sub));
  head.append(title);
  box.append(head);
  const body=el('div',map?'chips':'responses');
  if(map){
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
          const line=el('div','replay-text',String.fromCharCode(65+j)+' · '+opt.text);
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
  const factor=g.game===2?1.57:1.48;
  g.w*=factor;
  const measure=el('div','measuring');
  document.body.append(measure);
  const main=[],extra=[];
  for(const p of g.items){
    p.base=p.y;p.x*=factor;p.width*=factor;
    if(p.kind.includes('label'))p.width=Math.max(138,p.width);
    if(p.ids.length||p.placeCard){
      const n=lookup.get(planNodeIds(p)[0]);
      if(n.map&&!p.who&&p.place===undefined)p.width=g.game===3?790:g.game===2?1350:1170;
      if(p.lastMap&&!n.map){
        const preferred=p.ids.find(id=>id.startsWith('1st/day05_'));
        if(preferred)p.ids=[preferred];
        else p.ids=[map5]
      }
      inlineCard(p);
      if(p.inline)measure.append(p.el)
    }
    if(p.who==='或守'&&p.base>41&&p.base<g.h-100)extra.push(p);
    else main.push(p)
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
