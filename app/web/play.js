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

function toggleMark(n,i){
  const k=n.id+':'+i;
  if(spoiler&&!marks.has(k)&&!shown.has(k)){
    shown.add(k);paintMarks();return
  }
  if(marks.has(k))marks.delete(k);else marks.add(k);
  current=n.id;
  persist();renderList();decorate()
}

function paintMarks(){
  for(const b of world.querySelectorAll('.pick')){
    const {node,option}=b.dataset, k=node+':'+option;
    const done=marks.has(k),hidden=spoiler&&!done&&!shown.has(k);
    b.classList.toggle('picked',done);b.classList.toggle('concealed',hidden);
    b.setAttribute('aria-pressed',String(done));
    const action=hidden?'查看未走过的选项':done?'取消走过标记':'标为走过';
    b.setAttribute('aria-label',hidden?action:action+' · '+b.dataset.label);
    b.title=hidden?action:(b.dataset.score||'')+action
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
  const b=button('','pick',()=>view==='trial'?pickTrial(n,i):toggleMark(n,i));
  b.dataset.node=n.id;b.dataset.option=i;
  if(!n.map)b.append(el('b','letter',String.fromCharCode(65+i)));
  else b.classList.add('place-choice');
  const content=el('span','word',placeLabel||v.text);b.append(content);
  const tag=choiceTag(n,i);
  if(tag){
    const bad=/坏结局|风险|^-/.test(tag);
    const metric=el('span','effect'+(bad?' negative':''),tag);
    b.append(metric);if(bad)b.classList.add('danger');
  }
  b.dataset.label=nodeName(n)+' · '+v.text+' '+tag;
  b.setAttribute('aria-label',b.dataset.label);
  if(v.points!==undefined)b.dataset.score=(v.actor||nodeName(n).split(' · ')[0])+'路线分 '+(v.points>0?'+':'')+v.points+'。';
  return b
}
function inlineCard(p){
  if(!p.ids.length||/(good|flag|bad)/.test(p.kind))return;
  const n=lookup.get(p.ids[0]);
  const map=n.map&&!p.who&&p.place===undefined;
  const box=el('section','flowbox inlinebox '+p.kind+(map?' mapbox':''));
  box.style.width=p.width+'px';
  if(p.who)box.style.setProperty('--tone',tones[actors.indexOf(p.who)]);
  const head=button('','in-head',()=>jumpOnAtlas(n.id));
  head.title='定位到此节点';
  const title=el('span','in-title',p.title);
  if(p.sub&&!/^选择 \d+|^\d+ 个选项|^含支线/.test(p.sub))title.append(el('small','',p.sub));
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
        again.items.forEach((opt,j)=>body.append(el('div','replay-text',String.fromCharCode(65+j)+'　'+opt.text)));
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
    if(p.ids.length){
      const n=lookup.get(p.ids[0]);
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
  for(const p of g.items)if(p.inline)p.height=p.el.offsetHeight+2;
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
