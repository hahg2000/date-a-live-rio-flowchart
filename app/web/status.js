// A null pinned slot follows the latest save, independently of a frozen trial.
let pinnedSlot=null, statusVisible=matchMedia('(min-width: 1250px)').matches;
const live={enabled:false,row:null,state:'off',returnNode:null,signature:'',pending:null,
  timer:null,request:null,epoch:0};
const savedRow=()=>exportedPositions.find(r=>r.slot===pinnedSlot)||newestLocation;
const activeSave=()=>view==='guide'&&live.row||savedRow();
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
// The exporter evaluates each predicate against current values, even before
// the script reaches it. Keep those raw results intact for matching and trials.
function firstStages(r,s,pc){
  const day=r.prm?.[10]??Number(s.match(/^day0(\d)_/)?.[1]);
  const rinne=/^day0[3-7]_rinne/.test(s);
  const side=/^(nig|etc)_/.test(s);
  const rank=day>4||day===4&&(side||/^day04_(mp[12]|0[234]|[a-z]+[1235])$/.test(s));
  const withMenu=day>4||day===4&&(s==='day04_04'||/^day04_[a-z]+5$/.test(s)||
    s==='day04_03'&&(pc==null||pc>=0x171));
  // day05_01* precedes the map. Friday can also reuse a Thursday event.
  const date=day>5||day===5&&(side||/^day05_(mp2|0[23]|[a-z]+[23])$/.test(s)||
    /^day04_(origami1|touka2|yoshino2|kurumi2|kotori2)$/.test(s));
  // day05_02 has dialogue before the progress tests and a separate failure
  // passage after them. Prm[14] starts at 99 when the tests begin.
  const route=day>5||day===5&&(/^day05_(03|[a-z]+3)$/.test(s)||
    s==='day05_02'&&(pc==null?!!r.prm?.[14]:pc>=0x21d));
  return {rank,with:withMenu,date,route,rinne:rinne||day>=3||/^day0[3-7]_/.test(s)||s==='day02_rinne3'&&pc>=0x7ad,
    special:rinne}
}

// Only report collection progress from shared flags. They cannot promote
// an older slot to a new round or establish a choice in that slot.
function unlockDetail(key,r){
  const info=unlockInfo[key],{required,system,local}=trialRules.unlocks[key];
  const history=r.flags_8200, gate=r.flags_8100?.[local];
  const lines=[info.goal];
  if(required.every(i=>history?.[i]!=null)){
    const missing=info.cast.filter((_,i)=>history[required[i]]!==1);
    lines.push('全局收集 '+(required.length-missing.length)+'/'+required.length+
      (missing.length?'，还缺'+missing.join('、'):'，已集齐'))
  }
  lines.push('全局 0x8200['+system+'] = '+(history?.[system]??'未知')+' · 本轮 0x8100['+local+'] = '+(gate??'未知'));
  if(history?.[system]===1&&gate===0)lines.push('全局已解锁，此档未开放。请重新开始游戏。');
  return lines.join('\n')
}

function displayChecks(r){
  if(!r?.checks)return {};
  const game=saveGame(r), path=scriptPath(r.script), s=path.slice(4);
  const pc=r.lineOffset==null?null:Number(r.lineOffset);
  const stages=game===1?firstStages(r,s,pc):null;
  const prm=r.prm||{}, flags=r.flags_8100||[];
  // Snapshots exported before the PC comparison fix carry old computed
  // results. Re-evaluate those rows locally without changing the feed.
  const oldRank=game===1&&r.checks.rank0?.rule?.includes('Prm[2] >= 0')
    ?rankCandidates(firstCast.map((_,i)=>prm[2+i]),flags[29],prm[28]):null;
  const oldSecond=game===2&&r.checks.route0?.rule?.includes('Prm[258] > 2');
  const oldThird=game===3&&r.checks.end0?.rule?.includes('Prm[523] > 3');
  const result={};
  for(const [key,raw] of Object.entries(r.checks)){
    const c=result[key]={...raw};
    const stage=key.replace(/\d+$/,''), i=Number(key.slice(stage.length));
    if(flags[0]===1){c.pending='回想模式';continue}
    if(unlockInfo[key])c.prerequisite=unlockDetail(key,r);
    if(game===1){
      if(stage==='rank'){
        if(oldRank){
          c.ok=oldRank[i];
          c.rule='Prm['+(i+2)+'] > 0 才参加比分，空缺按 Prm[28] 补位。';
          c.why=firstCast[i]+' '+paramValue(i+2,prm[i+2])+' 分，已按当前剧本条件重新计算。'
        }
        if(stages.rank&&!stages.special&&flags.slice(22,27).includes(1)&&flags[22+i]!=null){
          c.ok=flags[22+i]===1;
          c.why='本轮候选 0x8100['+(22+i)+'] = '+flags[22+i]+'。\n比分复算 · '+c.why
        }
      }
      if(stages.special&&stage!=='rinne')c.pending='其他路线';
      else if(!stages[stage])c.pending='后续阶段';
      const missing=[];
      if(stage==='rinne'){
        // The raw check is just the final if inside RINNE3. A different
        // evening visit can bypass it even with both local events present.
        c.prerequisite+='\n1st/day02_02 @ 0x91 · 晚间分流需 Prm[8] = 6 · 凛祢';
        if(stages.special){
          c.passed=true;
          c.why='本轮已进入凛祢线。'
        }else if(stages.rinne&&s!=='day02_rinne3'){
          c.ok=false;
          c.why='本轮已走过 6/27 晚间分流，未进入凛祢线。'
        }else if(flags[28]===0)c.ok=false;
      }
      if(stage==='date'||stage==='with'||stage==='rinne'){
        for(const bit of c.flags_8100||[]){
          if(flags[bit]!==0)continue;
          const name=({28:'凛祢开放',29:'五人候选',32:'凛祢首日事件',33:'凛祢次日事件'})[bit]||firstCast[bit-22]+'候选';
          missing.push(name+'旗标 0x8100['+bit+'] 需为 1，当前为 0')
        }
      }
      if(stage==='date'){
        const value=prm[17+i];
        // A successful date increments 1 to 2 before the personal route
        // test. Reapplying the map's == 1 here would mark it as failed.
        if(!c.pending&&(stages.route||s==='day05_02')&&value===2&&flags[22+i]===1){
          c.passed=true;
          c.why=firstCast[i]+'的 6/30 约会已完成，Prm['+(17+i)+'] 从 1 增至 2。'
        }else if(value!=null&&value!==1){
          missing.push('6/29 约会进度 Prm['+(17+i)+'] 需为 1，当前为 '+value)
        }
      }
      if(stage==='route'){
        const progress=firstCast.map((_,j)=>prm[17+j]);
        if(progress.every(x=>x!=null&&x!==2))missing.push('Prm[17–21] 至少有一项需等于 2，当前为 '+progress.join('、'));
        if(prm[8]!=null&&prm[8]!==i+1)missing.push('Prm[8] 需为 '+paramValue(8,i+1)+'，当前为 '+paramValue(8,prm[8]))
      }
      if(c.pending==='后续阶段'&&stage==='rank'){
        c.why='按当前分数预估，尚未进行 6/29 排名。\n'+(c.why||'')
      }else if(c.pending&&c.fallback){
        c.why='到达同行菜单时，若五个常规选项都未出现，才会保底回退到十香。'
      }else if(!c.fallback&&!c.passed&&missing.length&&c.ok===false){
        c.why=(c.pending?'按当前数值核对，后续仍可能改变。':'未满足的条件')+'\n'+missing.join('\n');
        if(stage==='route')c.why+='\n'+firstCast[i]+'进度 Prm['+(17+i)+'] = '+(prm[17+i]??'未知')+' · Prm[8] = '+paramValue(8,prm[8])
      }
    }else if(game===2){
      if(oldSecond&&stage!=='maria'){
        if(stage==='route'||stage==='fail'){
          const scores=secondCast.map((_,j)=>prm[258+j]);
          const first=secondRoute(scores);
          c.ok=scores.every(Number.isInteger)?first===(stage==='fail'?-1:i):null;
          if(stage==='route')c.rule='Prm['+(258+i)+'] >= '+trialRules.entry[i]+(i?'，且此前角色均未命中':'')
        }else{
          const actor=stage==='twin'?5:i,limit=endingMenus[actor][0].endingThreshold;
          const score=prm[266+actor],good=score>=limit;
          if(stage==='twin')c.name=score==null?['耶俱矢','夕弦'][i]:['耶俱矢','夕弦'][i]+(good?'好结局':'普通结局');
          else{
            c.ok=score==null?null:stage==='good'?good:!good;
            c.rule=(stage==='normal'?'不满足 ':'')+'Prm['+(266+actor)+'] >= '+limit
          }
        }
      }
      const route=s.match(/^60([1-7])_(\d\d)_/), maria=mariaStage(path);
      if(stage==='maria'){
        c.name='或守鞠亚线入口';
        const skip=s==='001_00_00'&&pc>=0x128&&pc<0x17d;
        if(/^00[1-8]_/.test(s)&&!skip&&!(s==='008_00_00'&&pc>=0x10f3))c.pending='后续阶段';
        if(skip)c.source='2nd/001_00_00 @ 0x128';
        if(maria){
          c.passed=true;
          c.why=maria==='menu'?'本轮已到达鞠亚线入口。':'本轮已进入鞠亚线。'
        }
      }else if(maria==='route')c.pending='其他路线';
      else if(stage==='route'||stage==='fail'){
        if(!route&&s!=='800_00_00'&&!(s==='024_03_00'&&pc>=0x4a5))c.pending='后续阶段'
      }else{
        const actor=stage==='twin'?6:i+1;
        if(route&&Number(route[1])!==actor)c.pending='其他路线';
        else if(!route||!/[89]$/.test(route[2]))c.pending='后续阶段'
      }
    }else if(game===3){
      if(oldThird&&stage==='end'){
        c.ok=prm[522]==null||prm[523]==null?null:thirdEnding(prm[522],prm[523])===i;
        c.rule=c.rule.replaceAll(' > ',' >= ')
      }
      if(!/^904_03_0[345]$/.test(s)&&!(s==='904_03_02'&&pc>=0x1352))
        c.pending=s==='904_03_01'?'其他路线':'后续阶段'
    }
  }
  return result
}

const verdict=c=>c.pending||(c.passed?'已通过':c.fallback?'保底回退':c.ok==null?'未知':c.ok?'满足':'未满足');
const grade=c=>c.pending?'pending':c.passed?'met':c.fallback?'fallback':c.ok==null?'unknown':c.ok?'met':'unmet';
const checkHint=c=>[c.name+' · '+verdict(c),c.why,c.prerequisite,c.rule,c.source].filter(Boolean).join('\n');
const paramLabel=(r,i)=>i===16?slot16Label(r):data.params[i];

function paramValue(i,value){
  if(value==null)return '—';
  const label=i===10?['未开始','6月26日','6月27日','6月28日','6月29日','6月30日','7月1日','7月2日'][value]:
    (i===8||i===9)?['无',...scoreCast[1]][value]:null;
  return label?value+' · '+label:String(value)
}

function routeMatrix(gates,r,checks,selected){
  const table=el('table','route-matrix'), head=table.createTHead().insertRow();
  table.setAttribute('aria-label','角色路线条件');
  for(const title of ['角色','6/29','同行','6/30','个人线']){
    const th=el('th','',title);th.scope='col';head.append(th)
  }
  const rows=table.createTBody(), more=el('div','matrix-details');
  function control(key){
    const c=checks[key], detail=el('div','matrix-detail');
    const compact=c.pending==='后续阶段'&&key!=='rinne';
    const b=button(compact?'—':verdict(c),'check-result '+grade(c),()=>{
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
      if(stage==='route'&&!checks[stage+i].pending){
        const match=r.prm[8]==null?'角色未知':r.prm[8]===i+1?'角色相符':'角色不符';
        b.append(el('small','','进度 '+(r.prm[17+i]??'—')+'/2'),el('small','',match))
      }
      cell.append(b)
    }
  });
  const rinne=el('div','rinne-gate','凛祢线入口');
  rinne.append(control('rinne'));
  const upcoming=Object.values(checks).some(c=>c.pending==='后续阶段');
  const note=el('small','matrix-note',upcoming?'灰色横线表示后续阶段。':'');
  note.append(el('span','matrix-tip','点击或悬停查看判定。'));
  gates.append(note,table,el('small','matrix-note','6/30 地图先判定约会，约会结束后再判定个人线。'));
  if(!checks.with0.pending&&checks.with0.fallback)gates.append(el('small','fallback-note','十香保底回退 · 0x8100[22] = 0'));
  gates.append(rinne,more)
}

function slot16Label(r){
  const s=scriptPath(r.script);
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
  const enabled=view==='guide';
  $('toggleStatus').hidden=!enabled;
  $('saveStatus').hidden=!enabled||!open;
  $('toggleStatus').setAttribute('aria-expanded',String(enabled&&open));
  $('toggleStatus').classList.toggle('current',enabled&&open);
  document.body.classList.toggle('with-status',enabled&&open);
}

function selectStatus(r){
  stopLive();
  pinnedSlot=r===newestLocation?null:r.slot;
  renderStatus();
  renderList();decorate();
}

function renderStatus(){
  if(portable)return;
  const r=activeSave(), body=$('statusBody'), menu=$('statusSlot');
  showStatus(statusVisible);
  if(menu.rowsSource!==exportedPositions){
    menu.rowsSource=exportedPositions;
    menu.replaceChildren(
      new Option(newestLocation?'跟随最新 · 存档 '+slotLabel(newestLocation):'暂无存档',''),
      new Option('实时跟随游戏','live'),
      ...exportedPositions.map(s=>new Option('存档 '+slotLabel(s)+' · '+s.saved_at+
        (s===newestLocation?'（最新）':''),s.slot)));
    menu.options[0].title='自动跟随最新保存的存档。';
    menu.options[1].title='先'+liveStartHint+'，未连接时自动使用存档。'
  }
  menu.value=live.enabled?'live':pinnedSlot??'';
  const latest=!!r&&!r.live&&r===newestLocation;
  $('toggleStatus').textContent=r?.live?'实时状态':r?'当前存档状态 #'+slotLabel(r)+(latest?'（最新）':''):'当前存档状态';
  $('statusTitle').textContent=r?.live?'实时状态':'当前存档状态'+(latest?'（最新）':'');
  $('saveStatusImage').disabled=!r?.prm||$('saveStatusImage').hasAttribute('aria-busy');
  $('printStatus').disabled=!r?.prm;
  updateLiveNotice();
  if(typeof updateCheckpointBar==='function')updateCheckpointBar();
  if(!r?.prm){
    body.replaceChildren(el('p','muted','暂无存档数据。可以先浏览流程图，或在「路线推演」中从空白存档开始。'));
    delete body.dataset.version;
    return
  }
  const game=saveGame(r), prm=r.prm;
  const version=r.live?'live-'+game:noteKey(r);
  const same=body.dataset.version===version;
  const oldNote=same&&$('saveNote');
  const editing=oldNote&&oldNote===document.activeElement;
  const selection=editing&&[oldNote.selectionStart,oldNote.selectionEnd];
  const state=new Map(same?[...body.querySelectorAll('details')].map(d=>[d.dataset.group,d.open]):[]);
  const selected=same?body.querySelector('[data-check][aria-expanded="true"]')?.dataset.check:null;
  const scroll=same?body.scrollTop:0;
  body.dataset.version=version;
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
  const hasDate=game===1&&lookup.get(r.nodeId)?.map;
  hero.append(el('strong','',isLocated(r)?(hasDate?'':r.chapter+' · ')+locationName(r):'位置待核对'),
    el('small','',r.script+' · '+r.method),el('small',r.live?'live-offset':'',r.live?liveOffset(r):r.saved_at+' · '+r.file));
  const actions=el('div','row');
  const locate=button('定位节点 ↗','',()=>{focusLocation(r,true);if(innerWidth<1250)showStatus(false)});
  locate.disabled=!isLocated(r);
  actions.append(locate);
  if(!r.live)actions.append(button('剧情预览','',()=>openPreview(r)));
  hero.append(actions);body.append(hero);
  const preview=fold(hero,r.live?(r.preview?'当前台词':'定位依据'):'存档原文预览'+(r.lineNumber?' · 第 '+r.lineNumber+' 条台词':''),'preview');
  if(!r.live||r.preview)preview.append(el('div','save-text',r.preview||'暂无原文'));
  if(r.live)preview.append(el('small','',r.anchor.kind+' · 锚点 '+hexOffset(r.anchor.offset)));
  else if(r.lineOffset)preview.append(el('small','','台词偏移 '+r.lineOffset));
  if(!r.live)body.append(noteEditor(r));
  if(game===1||game===2){
    const scores=section(game===1?'角色路线分与事件计数':'角色路线分 / 结局分');
    const grid=el('div','save-scores');
    scoreCast[game].forEach((name,i)=>{
      const key=scoreIndex(game,i), tile=el('div','score-tile');
      tile.style.setProperty('--tone',tones[actors.indexOf(name)]);
      tile.append(el('span','',name),el('b','',game===1?paramValue(key,prm[key]):paramValue(key,prm[key])+' / '+paramValue(key+8,prm[key+8])),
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
  for(const [key,title] of [['flags_8100',r.live?'0x8100 · 实时旗标':'0x8100 · 槽内旗标'],['flags_8200','0x8200 · 当前系统旗标']]){
    const flags=r[key],area=section(title);
    if(!Array.isArray(flags)){area.append(el('small','','未读取到旗标'));continue}
    const active=flags.flatMap((bit,i)=>bit?[i]:[]);
    const relevant=r.refs?.[key]||[];
    const used=Object.values(r.checks||{}).flatMap(c=>c[key]||[]);
    const labels=key==='flags_8100'&&game===1?
      {22:'十香',23:'折纸',24:'四糸乃',25:'狂三',26:'琴里',29:'五人候选',32:'凛祢首日',33:'凛祢次日'}:{};
    if(game===1||game===2){
      const gate=game===1?trialRules.unlocks.rinne:trialRules.unlocks.maria;
      const local=key==='flags_8100';
      labels[local?gate.local:gate.system]=(game===1?'凛祢':'鞠亚')+(local?'开放':'解锁')
    }
    const primary=new Set([...active,...used,...Object.keys(labels).map(Number)].filter(i=>flags[i]!=null));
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
    if(key==='flags_8200')area.append(el('small','',r.live?'来自游戏内存，仅用于系统条件和已看范围。':'所有槽位共用当前 System.dat，旧档也会同步变化。'))
  }
  const gates=section('路线与结局条件');
  gates.classList.add('stat-gates');
  const checks=displayChecks(r);
  if(game===1&&checks.rank0){
    routeMatrix(gates,r,checks,selected)
  }else{
    gates.append(el('small','',r.checks?'仅检查所选存档在各分支处的条件。后续选择和计分仍会改变结果。':'暂无对应剧本的条件。'));
    for(const [id,check] of Object.entries(checks)){
      const item=fold(gates,check.name,id),mark=el('span','check-result '+grade(check),verdict(check));
      item.querySelector('summary').append(mark);
      if(check.why)item.append(el('div','check-why',check.why));
      if(check.prerequisite)item.append(el('div','rule prerequisite',check.prerequisite));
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

function paintConditions(plan){
  const row=activeSave();
  const checks=row&&plan.game===saveGame(row)?displayChecks(row):{};
  for(const p of plan.items){
    const check=checks?.[p.check];
    const card=p.el;
    card.querySelectorAll('.condition-tag').forEach(e=>e.remove());
    function tag(c,inline=false){
      const text=verdict(c);
      const badge=el('span','condition-tag '+grade(c)+(inline?' answer-check':''),text);
      badge.title=(row.live?'实时状态':'存档 '+slotLabel(row))+' · '+checkHint(c);
      badge.setAttribute('aria-label',badge.title);return badge
    }
    if(p.check){
      const head=card.querySelector('.in-head')||card;
      if(p.originalTitle===undefined)p.originalTitle=head.title;
      const info=unlockInfo[p.check];
      head.title=[p.originalTitle,check?checkHint(check):info?.goal,!revealed&&info?.route].filter(Boolean).join('\n');
      if(check&&!check.pending)card.append(tag(check))
    }
    if(p.ids.includes(id1('day04_03'))&&checks){
      for(const b of card.querySelectorAll('.pick')){
        const c=checks['with'+[0,2,4,1,3][b.dataset.option]];
        if(!c||b.classList.contains('concealed'))continue;
        if(c.pending)b.title=checkHint(c);
        else b.append(tag(c,true))
      }
    }
  }
}

$('statusSlot').onchange=()=>{
  if($('statusSlot').value==='live'){startLive();return}
  stopLive();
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

// Keep the existing node-only integration separate from the optional service.
window.DALFlow=Object.freeze({
  showLiveNode(nodeId){
    if(!lookup.has(nodeId)||document.querySelector('dialog[open]'))return false;
    current=nodeId;onlyBooks=false;$('query').value='';$('actor').value='';
    render();locate(true);return true
  }
});
