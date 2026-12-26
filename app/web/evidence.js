// Evidence belongs to one save. A nearby node, a route score or a shared
// system flag cannot establish a past answer. Never add these keys to marks.
const scriptPath=s=>s.trim().replaceAll('\\','/').replace(/\.bin$/i,'').toLowerCase();
const mapsByEvent=new Map();
for(const n of nodes.filter(n=>n.map)){
  n.items.forEach((item,i)=>{
    const path=scriptPath(item.event);
    if(!mapsByEvent.has(path))mapsByEvent.set(path,[]);
    mapsByEvent.get(path).push({id:n.id,i,day:n.game===1?Number(stem(n)[4]):null})
  })
}
const cheerCodes=[1,2,6], companionCodes=[1,3,5,2,4];
const matchingPlaces=(maps,day)=>maps.filter(m=>m.day==null||day==null||m.day===day);

function inferChoices(row){
  const result=new Map();
  if(!row?.script||row.flags_8100?.[0]===1)return result; // scene replay
  const path=scriptPath(row.script), script=path.slice(4);
  const flags=row.flags_8100||[], prm=row.prm||{};
  const source='剧本 '+row.script;
  const candidates=new Map();
  function add(id,i,reason){
    if(!lookup.get(id)?.items[i])return;
    if(!candidates.has(id))candidates.set(id,new Map());
    const options=candidates.get(id);
    if(!options.has(i))options.set(i,[]);
    options.get(i).push(reason)
  }
  function parameter(id,index,values){
    const value=prm[index];
    add(id,values.indexOf(value),'Prm['+index+'] = '+value)
  }
  function event(day,no,name,reason){
    const id=firstMap(day,no);
    const i=lookup.get(id).items.findIndex(v=>v.event==='1st/day0'+day+'_'+name);
    add(id,i,reason)
  }
  // Use exact FileJump destinations, including events with no menu of their
  // own. The same event can occur on two maps (notably the 6/30 replays).
  const day=prm[10];
  const maps=mapsByEvent.get(path)||[];
  const matches=matchingPlaces(maps,day);
  if(matches.length===1)add(matches[0].id,matches[0].i,source);

  if(path.startsWith('1st/')){
    const d=script.startsWith('nig_')?day:Number(script.match(/^day0([1-7])_/)?.[1]);
    const sameDay=d&&(day==null||d===day)&&!(maps.length>1&&day==null);
    const flag=i=>'0x8100['+i+'] = 1';
    // [1..6] are reset at day01_01a, day02_01a, day03_01b and
    // day04_01d. Early scenes can still carry yesterday's bits.
    const atMaps=matches.length>0||/^day0[1-4]_(mp[12]|[a-z]+[35]|0[234])$/.test(script);
    if(sameDay&&d<=4&&atMaps&&!/^day0[34]_rinne/.test(script)){
      const names=[...codes,'RINNE'];
      for(const [i,name] of names.entries()){
        if(flags[i+1]!==1)continue;
        // On 6/26 both Kotori and Rinne write #5. On 6/28 #3 is
        // written in YOSHINO2, not YOSHINO1.
        if(d===1&&i===4)continue;
        const no=d===3&&i===2?2:1;
        event(d,no,name+no,flag(i+1))
      }
    }
    // These independent bits have a single writer in the whole story.
    for(const [bit,date,no,name] of [
      [16,1,1,'TOUKA1'],[32,1,1,'RINNE1'],
      [30,2,1,'KURUMI1'],[33,2,1,'RINNE1'],[36,2,1,'TOUKA1'],
      [31,3,1,'YOSHINO1'],[37,3,1,'TOUKA1'],
      [160,4,2,'TOUKA2'],[161,4,1,'ORIGAMI1'],[163,4,2,'KOTORI2']
    ]){
      if(sameDay&&flags[bit]===1&&(d>date||d===date&&atMaps))event(date,no,name,flag(bit))
    }

    if(sameDay&&d===1&&atMaps&&flags[29]===1&&[1,2].includes(prm[15])){
      event(1,1,'KOTORI1','Prm[15] = '+prm[15]);
      parameter(id1('day01_KOTORI1'),15,[1,2])
    }
    const cheer=lookup.get(id1('day02_01a'));
    if(sameDay&&d===2){
      const branch=cheer.items.findIndex(v=>scriptPath(v.to.split('#')[0])===path);
      add(cheer.id,branch,source);
      // The question itself precedes the write. YOSHINO2 and KURUMI3
      // reuse the same field for an unrelated temporary event code.
      if((branch>=0||script==='day02_01b'||atMaps)&&!['day02_yoshino2','day02_kurumi3'].includes(script))
        parameter(cheer.id,16,cheerCodes)
    }
    if(sameDay&&script==='day03_yoshino0')add(id1('day03_01b'),0,source);
    if(sameDay&&d===3){
      const lunch={day03_01c2t:0,day03_01c2r:1,day03_01c2e:2,day03_kurumi0:2};
      add(id1('day03_01c2'),lunch[script],source)
    }
    const companion=script.match(/^day04_([a-z]+)5$/);
    if(sameDay&&(companion||script==='day04_04'||d>=5&&!script.includes('rinne'))){
      if(companion){
        const code=codes.indexOf(companion[1].toUpperCase())+1;
        add(id1('day04_03'),companionCodes.indexOf(code),source)
      }
      parameter(id1('day04_03'),26,companionCodes)
    }
    if(sameDay&&((d===4&&atMaps)||d>4)&&!script.includes('rinne')){
      // Only the original 6/29 visit writes Prm[27], never a 6/30 replay.
      const name=codes[prm[27]-1], no=prm[27]===2?1:2;
      if(name)event(4,no,name+no,'Prm[27] = '+prm[27])
    }
  }else if(path.startsWith('2nd/')){
    const invite=['01','02','50','24','05','04','03','11','28','59','10'];
    if(script.startsWith('003_02_'))add(id2('003_01_00'),invite.indexOf(script.slice(7)),source);
    // Multiple invitations write 1. Only use the other codes after the merge.
    if(script==='003_03_00'&&[2,999,24,5,4,3].includes(prm[281]))
      parameter(id2('003_01_00'),281,[1,2,999,24,5,4,3]);
    add(id2('018_01_00'),['019_02_91','019_02_92'].indexOf(script),source)
  }else if(path.startsWith('3rd/')){
    if(script==='903_03_01')add(id3('903_02_01'),1,source);
    if(/^904_(0[12]_01|03_0[1-5])$/.test(script))add(id3('903_02_01'),0,source);
    if(script==='904_03_01')add(id3('904_02_01'),0,source);
    if(/^904_03_0[2-5]$/.test(script))add(id3('904_02_01'),1,source)
  }
  // Two conflicting positive observations invalidate this node only.
  for(const [id,options] of candidates){
    if(options.size!==1)continue;
    for(const [i,reasons] of options)result.set(id+':'+i,reasons.join(' · '))
  }
  // On covered stages the VM intersection is authoritative, even if empty.
  if(typeof inferEarlyChoices==='function'){
    const early=inferEarlyChoices(row);
    if(early){
      for(const key of [...result.keys()]){
        const id=key.slice(0,key.lastIndexOf(':'));
        if(early.nodeIds.has(id))result.delete(key)
      }
      for(const [key,reason] of early.evidence)result.set(key,reason);
      result.ambiguity=early.ambiguity;
      result.inference={stage:early.stage,paths:early.count,script:true}
    }
  }
  return result
}

function currentEvidence(){
  const row=activeSave();
  return view==='guide'&&saveGame(row)===selected().game?inferChoices(row):new Map()
}
const evidenceLabel=row=>row.live?'实时推导':'#'+slotLabel(row)+' 推导';

// Visibility is a union, never a synthetic save. In particular, evaluate each
// day's reused Prm/8100 bits before combining results from different slots.
let revealed=null;
const canShow=(id,i)=>!revealed||revealed.has(id+':'+i);
function collectHistory(records,manual){
  const seen=new Map(), system=new Set();
  const show=(key,why,titleOnly=false)=>{
    if(!seen.has(key)||seen.get(key).titleOnly&&!titleOnly)seen.set(key,{why,titleOnly})
  };
  for(const key of manual)show(key,'手动标记已看');
  for(const row of records){
    const source=row.live?'实时事件':'本机存档 #'+slotLabel(row);
    for(const key of inferChoices(row).keys())show(key,source);
    if(Array.isArray(row.flags_8200))row.flags_8200.forEach((value,i)=>{if(value===1)system.add(i)});
    const path=scriptPath(row.script||'');
    // Even a scene replay can establish that the event was viewed.
    const places=matchingPlaces(mapsByEvent.get(path)||[],row.prm?.[10]);
    if(places.length===1)show(places[0].id+':'+places[0].i,source+' · 事件已看',true);
    // The nearest menu can be in a later script or before the saved line.
    // An exact menu match proves arrival, never all the answers on screen.
    const n=lookup.get(row.nodeId);
    if(!n||n.map||scriptPath(n.id.split('#')[0])!==path)continue;
    if(row.confidence==='高'){
      for(const id of n.parents){
        const parent=lookup.get(id);
        if(parent.map)continue; // Map replays require the day check in inferChoices.
        const i=parent.items.findIndex(v=>v.to===n.id);
        if(i>=0)show(id+':'+i,source)
      }
    }
    const pc=row.live?(row.anchor.kind==='Mes'?row.anchor.offset:null):Number(row.lineOffset);
    if(Number.isInteger(pc))n.items.forEach((item,i)=>{
      const range=item.branchRange;
      if(range&&pc>=range[0]&&pc<range[1])show(n.id+':'+i,source+' · 分支台词')
    })
  }
  for(const n of nodes)n.items.forEach((item,i)=>{
    const bit=(n.map?item.eventFlags:item.branchFlags)?.find(id=>system.has(id));
    if(bit!==undefined)show(n.id+':'+i,'0x8200['+bit+'] · '+(n.map?'事件已看':'分支已看'),n.map)
  });
  // A confirmed answer also reveals its unique parent location, never siblings.
  for(const key of seen.keys()){
    const places=mapsByEvent.get(scriptPath(key.split('#')[0]));
    if(places?.length===1)show(places[0].id+':'+places[0].i,'已看过事件内的分支',true)
  }
  return seen
}

function directoryName(n){
  if(!revealed)return nodeName(n);
  const places=mapsByEvent.get(scriptPath(n.id.split('#')[0]));
  // The directory title names the original map, not the 6/30 replay.
  if(places&&!canShow(places[0].id,places[0].i)){
    const sequence=n.title.match(/ \d\d$/)?.[0]||'';
    return n.title.split(' · ')[0]+' · 地点未揭晓'+sequence
  }
  if(n.scene){
    const parent=lookup.get(id1('day02_01a'));
    const i=parent.items.findIndex(v=>v.to===n.id);
    if(i>=0&&!canShow(parent.id,i))return '加油分支 '+String.fromCharCode(65+i)
  }
  return nodeName(n)
}
