// Only embedded in the assistant's local server response.
assistant=(()=>{
  const session=/*local-session*/null;
  let copies=[],gameRunning=null,bridgeReady=false,bridgeBusy=false,waiting=null,skippedSaves=0;
  async function requestVault(action, params={}){
    const r=await fetch('/saves',{
      method:'POST',headers:{'Content-Type':'application/json','X-Guide-Session':session},
      body:JSON.stringify({action,...params}),signal:AbortSignal.timeout(10000)
    });
    if(!r.ok)throw Error('请从启动存档助手的窗口重新打开流程图。');
    const result=await r.json();
    if(result.error)throw Error(result.error);
    return result
  }

  function copyCard(b){
    const card=el('div','book'),slot=slots.find(s=>s.name===b.name);
    const match=slot?.version?.endsWith('-'+b.digest);
    card.append(el('strong','',(b.savedAt||stamp(b.time))+' · '+(match?'槽内已有':'独立副本')),
      el('p','',b.name+'　'+b.note));
    if(b.kind==='rollback')card.append(el('small','','备份于 '+stamp(b.created)));
    if(b.hasTrial){
      const replay=button('回看推演','',async()=>{
        try{
          const result=await requestVault('trial',{id:b.id,copyId:b.copyId});
          if(current!==b.id||!restoreTrial(selected().game,result.trial,{replace:true}))return;
          lastNode.set('trial',b.id);location.hash='trial';
          notify('已恢复图上的选择，可撤回。未改动游戏存档。')
        }catch{notify('未能读取该副本的推演。')}
      });
      replay.title='只恢复图上的选择，不改动游戏文件';
      card.append(replay)
    }
    if(!match){
      const btn=button('恢复到原槽位','',async()=>{
        const promptText=['将恢复 '+b.name+' 的副本。','副本'+(b.savedAt?'保存时间　'+b.savedAt:'文件时间　'+stamp(b.time)),
          '原槽'+(slot.savedAt?'保存时间　'+slot.savedAt:'文件时间　'+stamp(slot.time)),'','请确认游戏已退出，Steam 云同步已完成。',
          '助手会先备份现有文件，再覆盖这个槽位。确认恢复吗？'].join('\n');
        if(!confirm(promptText))return;
        await runVault('restore',{copyId:b.copyId,id:b.id,version:slot.version,confirm:true})
      });
      btn.disabled=bridgeBusy||!bridgeReady||!!waiting||!slot||gameRunning!==false;
      if(!slot)card.append(el('p','warning','没有找到对应的原槽，已暂停恢复。'));
      else if(gameRunning!==false)card.append(el('p','warning','完全退出游戏，待云同步结束后点“更新列表”。'));
      card.append(btn)
    }
    return card
  }

  function applyStatus(result){
    slots=result.slots;copies=result.copies;gameRunning=result.running;
    skippedSaves=result.skipped.length;
    asOf='更新于 '+stamp(Date.now());
    const state=gameRunning===null?'无法确认游戏状态':gameRunning?'游戏运行中':'游戏已退出';
    const key=result.hotkey==='ready'?'F10 切换':result.hotkey==='busy'?'F10 被占用，可用 Alt+Tab':'';
    $('modeLabel').textContent=[key||'存档助手',state].join(' · ');
    $('modeLabel').title='F10 只切换窗口。需要回到剧情时，请在游戏里读档。';
    $('bridgeStatus').textContent=result.skipped.length?'有存档尚未写完或格式不匹配，稍后再更新。':
      '切换节点不改存档。每次保存副本都会新增一份。只有确认恢复时，助手才会先备份、再覆盖原槽。';
    bridgeReady=true
  }

  function trialFor(g){
    if(!$('withTrial').checked)return null;
    const trial=runSnapshot();
    trial.choices=trial.choices.filter(([id])=>lookup.get(id).game===g);
    trial.side=trial.side.filter(k=>sideGame(k)===g);
    trial.bases=trial.bases[g]?{[g]:trial.bases[g]}:{};
    return trial.choices.length||trial.side.length||trial.bases[g]?trial:null
  }
  function archiveParams(slot,id,note,trial=trialFor(lookup.get(id).game)){
    return {id,note,name:slot.name,version:slot.version,trial}
  }
  async function runVault(action,params={}){
    if(bridgeBusy)return;
    bridgeBusy=true;let changed=false;
    if(view==='copies')renderBooks();
    try{
      let result=await requestVault(action==='arm'?'status':action,params);
      if(action==='arm'){
        if(result.skipped.length)throw Error('有文件尚未稳定，请稍后重试。');
        waiting={id:params.id,note:params.note,trial:trialFor(lookup.get(params.id).game),baseline:new Map(result.slots.map(s=>[s.name,s.version]))};
        $('note').value='';notify('等待下一次普通存档。请保持流程图页面打开。')
      }else if(action==='status'&&waiting){
        const diff=result.slots.filter(s=>waiting.baseline.get(s.name)!==s.version);
        if(diff.length>1){
          waiting=null;notify('检测到多份存档变化。请按时间选择要保存的副本。')
        }else if(diff.length===1&&!result.skipped.length){
          // Wait for the file to stop changing before reading it into the vault.
          const slot=diff[0];
          if(waiting.seen===slot.name+slot.version){
            const pending=waiting;
            waiting=null;
            result=await requestVault('archive',archiveParams(slot,pending.id,pending.note,pending.trial));
            changed=true
          }else waiting.seen=slot.name+slot.version
        }else waiting.seen=null;
      }
      changed=changed||copies.length!==result.copies.length||action!=='status';
      applyStatus(result);
      if(result.message){
        $('note').value='';$('slots').value='';notify(result.message);
        $('bridgeStatus').textContent=result.message
      }
    }catch(e){
      waiting=null;bridgeReady=false;
      const msg=e.name==='TypeError'||e.name==='TimeoutError'?'助手连接中断，请检查启动窗口后刷新页面。':e.message;
      $('bridgeStatus').textContent=msg;
      $('modeLabel').textContent='存档助手 · 请更新列表';
      notify(msg)
    }finally{
      bridgeBusy=false;
      if($('saveOverview').open)showSaveRows();
      if(changed)render();else if(view==='copies')renderBooks()
    }
  }

  let lastTarget=null;
  function renderBooks(){
    const list=$('bookmarks'), n=selected(), select=$('slots');
    if(lastTarget!==n.id){
      $('note').value='';select.value='';lastTarget=n.id;
    }
    $('copyChapter').textContent=titles[n.game]+' · '+n.chapter;
    $('target').textContent=nodeName(n);
    $('arm').textContent=waiting?'取消等待':'记录下一次普通存档';
    $('armed').textContent=waiting?'等待游戏存档 · '+nodeName(lookup.get(waiting.id)):'';
    list.replaceChildren();
    const stored=copies.filter(b=>b.id===n.id);
    const normal=stored.filter(b=>b.kind==='node');
    $('saveHeading').textContent='节点副本 · '+normal.length;
    for(const copy of normal)list.append(copyCard(copy));
    const undo=stored.filter(b=>b.kind==='rollback');
    if(undo.length){
      const rollback=el('details');
      rollback.append(el('summary','','恢复前备份（'+undo.length+'）'),...undo.map(copyCard));
      list.append(rollback)
    }
    if(!normal.length){
      list.append(el('p','muted','此节点还没有副本。点目录或卡片标题可以切换节点。'));
      for(const id of n.parents){
        if(copies.some(b=>b.id===id&&b.kind==='node'))
          list.append(button('上个分支 · '+nodeName(lookup.get(id)),'quiet',()=>jumpOnAtlas(id)))
      }
    }
    $('arm').disabled=bridgeBusy||!bridgeReady;
    $('reload').disabled=bridgeBusy||!!waiting;
    const prev=select.value;
    select.replaceChildren(new Option('请选择保存时间',''));
    slots.sort((a,b)=>b.time-a.time).forEach(s=>{
      const label=(s.savedAt||stamp(s.time))+'　·　'+s.name.slice(5,8);
      select.add(new Option(label,s.name+'@'+s.time));
    });
    select.value=prev; if(!select.value)select.selectedIndex=0;
    $('bind').disabled=!select.value||!bridgeReady||bridgeBusy||!!waiting;
    $('asOf').textContent=slots.length+' 条记录，'+asOf+'。尾号为文件编号。'+
      (slots.some(s=>!s.savedAt)?'无法识别保存时间时显示文件修改时间。':'');
  }
  function show(on){
    const open=on&&view==='copies';
    $('toggleCopies').hidden=view!=='copies';
    $('toggleCopies').setAttribute('aria-expanded',String(open));
    $('toggleCopies').classList.toggle('current',open);
    $('copyPanel').hidden=!open;
    document.body.classList.toggle('with-copies',open);
  }
  $('toggleCopies').onclick=()=>show($('copyPanel').hidden);
  $('hideCopies').onclick=()=>show(false);
  $('copyPanel').addEventListener('keydown',e=>{if(e.key==='Escape')show(false)});
  $('slots').onchange=()=>$('bind').disabled=!$('slots').value||bridgeBusy||!bridgeReady||!!waiting;
  $('modeLabel').textContent='存档助手 · 正在读取';
  $('storage').textContent='副本保存在“存档副本”文件夹。导出记录仅包含图上的记录。';
  $('reload').onclick=()=>runVault('status');
  $('arm').onclick=()=>{
    if(waiting){waiting=null;renderBooks();return}
    runVault('arm',{id:current,note:$('note').value.trim()})
  };
  $('bind').onclick=()=>{
    const slot=slots.find(s=>s.name+'@'+s.time===$('slots').value);
    if(slot)runVault('archive',archiveParams(slot,current,$('note').value.trim()))
  };
  window.addEventListener('focus',()=>runVault('status'));
  setInterval(()=>{if(waiting)runVault('status')},1400);
  queueMicrotask(()=>runVault('status'));
  return {
    show,render:renderBooks,previews:()=>requestVault('previews'),refresh:()=>runVault('status'),
    get copies(){return copies}, get ready(){return bridgeReady},get skipped(){return skippedSaves},
    get waiting(){return waiting},
    copiesFor:id=>copies.filter(b=>b.id===id&&b.kind==='node')
  }
})();
