// A null pinned slot follows the latest save. No save state enters the trial.
let pinnedSlot=null, statusVisible=matchMedia('(min-width: 1250px)').matches;
const activeSave=()=>exportedPositions.find(r=>r.slot===pinnedSlot)||newestLocation;
const saveGame=r=>Number(r?.script?.[0]);
// A reused slot starts fresh. Old time-based bookmark notes remain available.
const noteKey=r=>JSON.stringify([r.file,r.saved_at,r.mtime_ms??null]);
function noteFor(r){
  const stored=notes.get(noteKey(r));
  if(stored!==undefined)return stored;
  const matches=books.filter(b=>b.name===r.file&&b.note&&
    (r.mtime_ms!=null?b.time===r.mtime_ms:b.savedAt===r.saved_at));
  return [...new Set(matches.map(b=>b.note))].join('\n')
}
function noteEditor(r){
  const group=el('div','save-note'),top=el('div','row between');
  const label=el('label','','存档备注'),hint=el('small','','自动保存在本机');
  label.htmlFor='saveNote';
  hint.setAttribute('role','status');
  top.append(label,hint);
  const input=el('textarea');
  input.rows=2;input.id=label.htmlFor;input.maxLength=500;
  input.placeholder='例如，二周目 · 选项前';
  input.value=noteFor(r);
  input.oninput=()=>{
    notes.set(noteKey(r),input.value);
    hint.textContent=persist()?'已保存在本机':'未保存，请导出记录';
    renderList()
  };
  group.append(top,input);return group
}
const verdict=c=>c.fallback?'保底回退':c.ok==null?'未知':c.ok?'满足':'未满足';
const grade=c=>c.fallback?'fallback':c.ok==null?'unknown':c.ok?'met':'unmet';
const checkHint=c=>[c.name+' · '+verdict(c),c.why,c.prerequisite,c.rule,c.source].filter(Boolean).join('\n');
const paramLabel=(r,i)=>i===16?slot16Label(r):data.params[i];

function paramValue(i,value){
  if(value==null)return '—';
  const label=i===10?['未开始','6月26日','6月27日','6月28日','6月29日','6月30日','7月1日','7月2日'][value]:
    (i===8||i===9)?['无',...firstCast,'凛祢'][value]:null;
  return label?value+' · '+label:String(value)
}

function routeMatrix(gates,r,selected){
  const checks=r.checks, table=el('table','route-matrix'), head=table.createTHead().insertRow();
  table.setAttribute('aria-label','角色路线条件');
  for(const title of ['角色','6/29','同行','6/30','个人线']){
    const th=el('th','',title);th.scope='col';head.append(th)
  }
  const rows=table.createTBody(), more=el('div','matrix-details');
  function control(key){
    const c=checks[key], detail=el('div','matrix-detail');
    const b=button(verdict(c),'check-result '+grade(c),()=>{
      const opening=detail.hidden;
      for(const other of gates.querySelectorAll('[aria-expanded="true"]'))other.setAttribute('aria-expanded','false');
      for(const other of more.children)other.hidden=true;
      b.setAttribute('aria-expanded',String(opening));
      detail.hidden=!opening;
      if(opening)detail.scrollIntoView({block:'nearest'})
    });
    b.dataset.check=key;
    b.title=checkHint(c);
    b.setAttribute('aria-label',c.name+' · '+verdict(c));
    b.setAttribute('aria-expanded',String(selected===key));
    detail.id='rule-'+key;
    detail.hidden=key!==selected;
    b.setAttribute('aria-controls',detail.id);
    const caption=el('div','sheet-caption',c.name);
    caption.append(el('span','check-result '+grade(c),verdict(c)));
    detail.append(caption);
    if(c.why)detail.append(el('div','check-why',c.why));
    if(c.prerequisite)detail.append(el('div','rule prerequisite',c.prerequisite));
    detail.append(el('div','rule',c.rule),el('small','',c.source));
    more.append(detail);
    return b
  }
  firstCast.forEach((name,i)=>{
    const row=rows.insertRow(), who=el('th','',name);
    who.scope='row';who.style.color=tones[i];row.append(who);
    for(const stage of ['rank','with','date','route']){
      const cell=row.insertCell(), b=control(stage+i);
      if(stage==='route')b.append(el('small','',(r.prm[17+i]??'—')+' / '+(r.prm[8]??'—')));
      cell.append(b)
    }
  });
  const rinne=el('div','rinne-gate','凛祢线入口');
  rinne.append(control('rinne'));
  const note=el('small','matrix-note','6/29 按当前分数推算，后续用存档实值。');
  note.append(el('span','matrix-tip','点击或悬停查看判定。'));
  gates.append(note,table,el('small','matrix-note','个人线数值为各自进度 Prm[17–21] / Prm[8]。'));
  if(checks.with0.fallback)gates.append(el('small','fallback-note','十香保底回退 · 0x8100[22] = 0'));
  gates.append(rinne,more)
}

function slot16Label(r){
  const s=r.script.replaceAll('\\','/').replace(/\.bin$/i,'').toLowerCase();
  const v=r.prm[16];
  if(saveGame(r)!==1)return '首作复用值 · 当前作品不使用';
  const events={'1st/day02_yoshino2':['四糸乃',3],'1st/day02_kurumi3':['狂三',4],'1st/day03_kotori1':['琴里',5]};
  if(events[s]){
    const [name,code]=events[s];
    return name+'事件 · '+(v===code?'命中':v===0?'未命中':'临时代码');
  }
  const day=Number(s.match(/^1st\/day(\d+)_/)?.[1]??r.prm[10]);
  if(day===2&&[0,1,2,6].includes(v)){
    const who={0:'未选',1:'十香',2:'折纸',6:'凛祢'}[v];
    if(/^1st\/day02_(01[ab]|touka0|origami0|rinne0)$/.test(s))return '加油对象 · '+who;
    return v?'加油对象留值 · '+who:'角色事件临时值';
  }
  return '角色事件临时值 · 语义未确认';
}

function showStatus(open){
  statusVisible=open;
  const enabled=view==='guide'&&!!activeSave()?.prm;
  $('toggleStatus').hidden=!enabled;
  $('saveStatus').hidden=!enabled||!open;
  $('toggleStatus').setAttribute('aria-expanded',String(enabled&&open));
  $('toggleStatus').classList.toggle('current',enabled&&open);
  document.body.classList.toggle('with-status',enabled&&open);
}

function selectStatus(r){
  pinnedSlot=r===newestLocation?null:r.slot;
  renderStatus();
  renderList();decorate();
}

function renderStatus(){
  const r=activeSave(), body=$('statusBody'), menu=$('statusSlot');
  showStatus(statusVisible);
  if(!r?.prm)return;
  $('toggleStatus').textContent='存档状态 '+slotLabel(r);
  menu.replaceChildren(new Option('跟随最新 · 存档 '+slotLabel(newestLocation),''),
    ...exportedPositions.map(s=>new Option('存档 '+slotLabel(s)+' · '+s.saved_at,s.slot)));
  menu.value=pinnedSlot??'';
  const game=saveGame(r), prm=r.prm;
  const same=body.dataset.version===noteKey(r);
  const oldNote=same&&$('saveNote');
  const editing=oldNote&&oldNote===document.activeElement;
  const selection=editing&&[oldNote.selectionStart,oldNote.selectionEnd];
  const state=new Map(same?[...body.querySelectorAll('details')].map(d=>[d.dataset.group,d.open]):[]);
  const selected=same?body.querySelector('[data-check][aria-expanded="true"]')?.dataset.check:null;
  const scroll=same?body.scrollTop:0;
  body.dataset.version=noteKey(r);
  body.replaceChildren();
  function section(title){
    const group=el('section','stat-section');
    group.append(el('h3','',title));body.append(group);
    return group
  }
  function fold(parent,title,key,open=false){
    const part=el('details');
    part.dataset.group=key;part.open=state.get(key)??open;
    part.append(el('summary','',title));parent.append(part);return part
  }
  function statLine(i,label){
    const line=el('div','stat-line');
    line.append(el('span','',label),el('small','','Prm['+i+']'),el('b','',paramValue(i,prm[i])));
    return line
  }
  const hero=el('div','save-identity');
  hero.append(el('strong','',isLocated(r)?r.chapter+' · '+locationName(r):'位置待核对'),
    el('small','',r.script+' · '+r.method),el('small','',r.saved_at+' · '+r.file));
  const actions=el('div','row');
  const locate=button('定位节点 ↗','',()=>{focusLocation(r,true);if(innerWidth<1250)showStatus(false)});
  locate.disabled=!isLocated(r);
  actions.append(locate,button('剧情预览','',()=>openPreview(r)));
  hero.append(actions);body.append(hero);
  const preview=fold(hero,'存档原文预览'+(r.lineNumber?' · 第 '+r.lineNumber+' 条台词':''),'preview');
  preview.append(el('div','save-text',r.preview||'暂无原文'));
  if(r.lineOffset)preview.append(el('small','','台词偏移 '+r.lineOffset));
  body.append(noteEditor(r));
  if(game===1||game===2){
    const scores=section(game===1?'角色路线分与事件计数':'角色路线分 / 结局分');
    const grid=el('div','save-scores');
    const cast=game===1?[...firstCast,'凛祢']:secondCast;
    cast.forEach((name,i)=>{
      const key=(game===1?2:258)+i, tile=el('div','score-tile');
      tile.style.setProperty('--tone',tones[actors.indexOf(name)]);
      tile.append(el('span','',name),el('b','',game===1?prm[key]:prm[key]+' / '+prm[key+8]),
        el('small','',key===7?'Prm[7] · 不计排名':game===1?'Prm['+key+']':'Prm['+key+'] / ['+(key+8)+']'));
      tile.title=paramLabel(r,key);grid.append(tile)
    });
    scores.append(grid)
  }
  const keyParams=section(game===3?'结局计数与章节':'关键参数');
  keyParams.classList.add('key-params');
  const ids=game===1?[10,16,8,9,14,24,25]:game===2?[276,274,275,277,282]:[522,523,516,513,24];
  const shortNames={8:'当前事件角色',9:'前段角色',10:'当前天数',14:'路线选择',24:'地图 1 事件数',25:'地图 2 事件数',
    274:'章节或路线',275:'前段路线',276:'地图序号',277:'路线选择',282:'已完成事件',513:'地图状态',516:'章节',522:'结局计数 A',523:'结局计数 B'};
  for(const i of ids)keyParams.append(statLine(i,shortNames[i]||paramLabel(r,i)));
  for(const [key,title] of [['flags_8100','0x8100 · 槽内旗标'],['flags_8200','0x8200 · 当前系统旗标']]){
    const flags=r[key],area=section(title);
    if(!Array.isArray(flags)){area.append(el('small','','未读取到旗标'));continue}
    const active=flags.flatMap((bit,i)=>bit?[i]:[]);
    const relevant=r.refs?.[key]||[];
    const used=Object.values(r.checks||{}).flatMap(c=>c[key]||[]);
    const labels=key==='flags_8100'&&game===1?
      {22:'十香',23:'折纸',24:'四糸乃',25:'狂三',26:'琴里',29:'五人候选',32:'凛祢首日',33:'凛祢次日'}:{};
    const primary=new Set([...active,...used,...Object.keys(labels).map(Number)]);
    const others=relevant.filter(i=>!primary.has(i)&&flags[i]===0);
    function bits(ids){
      const group=el('div','flag-bits');
      for(const i of ids){
        const label=labels[i];
        const chip=el('span',flags[i]?'on':'','#'+i+(label?' '+label:'')+' = '+flags[i]);
        chip.title=[label&&i>=22&&i<=26?label+'的 6/29 候选':label,used.includes(i)?'路线判定':'',
          relevant.includes(i)?r.script+' 引用':'',
          flags[i]?'已置位':'未置位'].filter(Boolean).join(' · ');
        group.append(chip)
      }
      return group
    }
    area.append(el('small','','已置位 '+active.length+' 个 · 保留关键旗标'),bits([...primary].sort((a,b)=>a-b)));
    if(others.length){
      const scriptName=r.script.split(/[\\/]/).pop().replace(/\.bin$/i,'');
      const rest=fold(area,scriptName+' · 其余引用 '+others.length,key);
      const scope=titles[game]+' · 当前脚本共引用 '+relevant.length+' 个，以下均未置位。';
      rest.querySelector('summary').title=scope;
      rest.append(el('small','',scope),bits(others))
    }
    if(key==='flags_8200')area.append(el('small','','所有槽位共用当前 System.dat，旧档也会同步变化。'))
  }
  const gates=section('路线与结局条件');
  gates.classList.add('stat-gates');
  if(game===1&&r.checks?.rank0){
    routeMatrix(gates,r,selected)
  }else{
    gates.append(el('small','',r.checks?'仅检查所选存档在各分支处的条件。后续选择和计分仍会改变结果。':'暂无对应剧本的条件。'));
    for(const [id,check] of Object.entries(r.checks||{})){
      const item=fold(gates,check.name,id),mark=el('span','check-result '+grade(check),verdict(check));
      item.querySelector('summary').append(mark);
      item.append(el('div','rule',check.rule),el('small','',check.source))
    }
  }
  const debug=el('section','stat-section stat-debug');
  body.append(debug);
  const indices=Object.keys(prm).map(Number).sort((a,b)=>a-b);
  const all=fold(debug,'调试 · 全部参数 · '+indices.length,'params');
  for(const n of [1,2,3]){
    const keys=indices.filter(i=>1+Math.floor(i/256)===n);
    if(!keys.length)continue;
    const label=['','1st','2nd','3rd'][n]+' · '+titles[n]+' · '+keys.length;
    const part=fold(all,label,'params-'+n,game===n);
    for(const i of keys)part.append(statLine(i,paramLabel(r,i)))
  }
  body.scrollTop=scroll;
  if(editing){$('saveNote').focus({preventScroll:true});$('saveNote').setSelectionRange(...selection)}
}

function paintConditions(){
  if(!plan)return;
  const row=activeSave();
  const checks=row&&plan.game===saveGame(row)?row.checks:{};
  for(const p of plan.items){
    const check=checks?.[p.check];
    const card=p.el;
    card.querySelectorAll('.condition-tag').forEach(e=>e.remove());
    function tag(c,inline=false){
      const text=verdict(c);
      const badge=el('span','condition-tag '+grade(c)+(inline?' answer-check':''),text);
      badge.title='存档 '+slotLabel(row)+' · '+checkHint(c);
      badge.setAttribute('aria-label',badge.title);return badge
    }
    if(check)card.append(tag(check));
    if(p.ids.includes(id1('day04_03'))&&checks){
      for(const b of card.querySelectorAll('.pick')){
        const c=checks['with'+[0,2,4,1,3][b.dataset.option]];
        if(c)b.append(tag(c,true))
      }
    }
  }
}

$('statusSlot').onchange=()=>{
  pinnedSlot=Number($('statusSlot').value)||null;
  const r=activeSave();
  if(isLocated(r))focusLocation(r,true);
  else {renderStatus();renderList();decorate()}
};
$('toggleStatus').onclick=()=>{
  showStatus(!statusVisible);
  if(statusVisible)$('statusSlot').focus({preventScroll:true});
  if(autoView)resetView(false);else locate(false)
};
$('hideStatus').onclick=()=>{showStatus(false);$('toggleStatus').focus({preventScroll:true});placeWorld()};
$('saveStatus').addEventListener('keydown',e=>{if(e.key==='Escape')$('hideStatus').click()});

// A future Live Preview adapter can resolve script + text with StoryIndex.match
// and pass only the resulting node ID. No save state, choices or history change.
window.DALFlow=Object.freeze({
  showLiveNode(nodeId){
    if(!lookup.has(nodeId)||document.querySelector('dialog[open]'))return false;
    current=nodeId;full=true;onlyBooks=false;$('query').value='';$('actor').value='';
    render();locate(true);return true
  }
});
