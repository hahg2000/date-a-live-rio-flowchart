
function showSaveRows(){
  const rows=$('saveRows');
  rows.replaceChildren();
  const valid=assistant&&!assistant.ready?[]:[...slots];
  const previews=new Map(exportedPositions.map(r=>[r.file,r]));
  for(const r of exportedPositions){
    if(!valid.some(s=>s.name===r.file))valid.push({name:r.file,slotNumber:r.slot,exportOnly:true})
  }
  const known=exportedPositions.filter(isLocated).length;
  $('saveSummary').textContent=locationError||(assistant&&!assistant.ready?'暂时无法核对本机槽位。':'')||
    '已定位 '+known+' / '+exportedPositions.length+' 份预览　·　'+asOf+
    (assistant?.skipped?'　另有 '+assistant?.skipped+' 个文件暂时无法读取。':'');
  $('saveSource').textContent='预览来自 saves.json。定位会切换存档状态，保留本轮推演和游戏存档。'+
    (assistant?'导出新的预览后，助手会自动更新。':'持续同步请双击“同步并打开流程图.cmd”。');
  for(const s of [...valid].sort((a,b)=>a.name.localeCompare(b.name))){
    const line=el('div','saveRow'),name=el('div'),date=el('div'),links=el('div','slot-links');
    const r=previews.get(s.name);
    name.append(el('b','',s.slotNumber?'内部槽号 '+String(s.slotNumber).padStart(2,'0'):'普通存档'),el('small','',s.name));
    date.append(el('time','',s.savedAt||r?.saved_at||stamp(s.time)));
    const changed=s.savedAt&&s.savedAt!==stamp(s.time);
    date.append(el('small','',s.savedAt?'游戏保存时间':r?'导出预览时间':'文件修改时间'));
    if(changed)date.append(el('small','','文件修改于 '+stamp(s.time)));
    if(r){
      if(noteFor(r))name.append(el('small','list-note',noteFor(r)));
      if(s.savedAt&&s.savedAt!==r.saved_at)date.append(el('small','save-mismatch','与预览时间不一致'));
      if(s.exportOnly)date.append(el('small','save-mismatch','仅有导出预览'));
      if(isLocated(r))links.append(button(locationName(r)+' ↗','',()=>focusLocation(r)));
      const peek=button(r===newestLocation?'最新 · 预览':'预览','peek',()=>openPreview(r));
      peek.title=previewTitle(r);
      links.append(peek,el('small','',r.method+' · '+r.confidence))
    }
    const associations=new Set((assistant?.copies||[]).filter(b=>b.kind==='node'&&lookup.has(b.id)&&
      b.name===s.name&&s.version?.endsWith('-'+b.digest)).map(b=>b.id));
    if(!r&&!associations.size)links.append(el('span','muted',assistant?'未匹配到节点副本':'剧情位置未识别'));
    for(const id of associations){
      const n=lookup.get(id);
      links.append(button(titles[n.game]+' · '+n.chapter+' · '+nodeName(n)+' ↗','',()=>{
        $('saveOverview').close();
        $('query').value='';onlyBooks=false;$('actor').value='';
        jumpOnAtlas(id)
      }))
    }
    line.append(name,date,links);rows.append(line)
  }
}
$('saveList').onclick=()=>{
  $('saveOverview').showModal();
  if(!assistant||assistant.waiting){showSaveRows();return}
  $('saveRows').replaceChildren();
  $('saveSource').textContent='';
  $('saveSummary').textContent='正在核对本机存档…';
  assistant.refresh()
};
