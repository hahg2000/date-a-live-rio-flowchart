// Route-trial synthesis dialog. No request is sent on page load; only the
// explicit 「按当前推演生成 #017」 click calls POST /checkpoint/synthesize.
const synthState={loading:false,busy:false,seq:0,request:null,result:null,sideNote:false,errorText:'',rebaseNote:''};

function synthSetNotice(text,isError=false){
  const notice=$('synthNotice');
  if(!notice)return;
  notice.textContent=text||'';
  notice.hidden=!text;
  notice.classList.toggle('patch-error',!!isError);
}
function synthUpdateButtons(){
  const apply=$('synthApply'),undo=$('synthUndo');
  if(apply){
    const disabled=synthState.busy||synthState.loading||!synthState.result||!synthState.request;
    apply.disabled=disabled;
    apply.title=disabled
      ? (synthState.errorText||(synthState.loading?'正在重放并校验模板…':'当前无法写入 #017，请查看上方提示。'))
      : '确认预览后写入中转槽 #017';
  }
  if(undo)undo.disabled=synthState.busy||synthState.loading||!(synthState.result?.backup_available);
}
function synthIsBeforeBase(id,base,baseState){
  if(!base||!baseState)return false;
  const pos=phase.get(id);
  return pos<baseState.at||(pos===baseState.at&&baseState.passed&&id===base.nodeId)
}
function synthBaseHistoryChanges(){
  const base=trialBases[1],baseState=baseStates[1];
  if(!base||!baseState)return [];
  const changes=[];
  for(const [id,index] of answers){
    const n=lookup.get(id);
    if(n?.game!==1||!synthIsBeforeBase(id,base,baseState))continue;
    if(baseState.known.has(id)&&baseState.known.get(id)===index)continue;
    changes.push({id,index,label:n?nodeName(n):id})
  }
  return changes
}
function synthTrialDecisions(){
  const base=trialBases[1],baseState=baseStates[1];
  return [...answers]
    .filter(([id])=>lookup.get(id)?.game===1&&!synthIsBeforeBase(id,base,baseState))
    .map(([id,index],order)=>({id,index,order,phase:Number.isFinite(phase.get(id))?phase.get(id):order}))
    .sort((a,b)=>a.phase-b.phase||a.order-b.order)
    .map(({id,index})=>({node_id:id,option_index:index}));
}
function synthBasePayload(){
  const base=trialBases[1];
  if(!base)return {base_template_id:'start01'};
  return {
    base_save:{
      slot:base.slot,
      saved_at:base.saved_at,
      script:base.script,
      node_id:base.nodeId,
      line_offset:Number.isInteger(base.lineOffset)?base.lineOffset:null
    }
  };
}
function synthNodeLabel(id){
  const n=lookup.get(id);
  if(!n)return id;
  return (n.chapter?n.chapter+' · ':'')+nodeName(n)
}
// Auto-Rebase: rebuild the whole start01 → current-target path so a changed
// historical choice can be replayed from the initial state in one click.
// Effective choice = the user's explicit answer, else the save's uniquely
// inferred history. Inferred decisions left on a dead branch by an upstream
// override are dropped; anything still undecided surfaces as a missing step.
function synthRebaseDecisions(){
  const known=baseStates[1]?.known||new Map();
  const eff=new Map();
  for(const [id,i] of known)if(lookup.get(id)?.game===1)eff.set(id,i);
  for(const [id,i] of answers)if(lookup.get(id)?.game===1)eff.set(id,i);
  const prologue=['1st/start01#0','1st/start02#0'];
  const decisions=prologue.map(id=>({node_id:id,option_index:answers.get(id)??0}));
  const ids=[...eff.keys()].filter(id=>!prologue.includes(id))
    .sort((a,b)=>(phase.get(a)??0)-(phase.get(b)??0));
  const onPath=new Set();
  for(const id of ids){
    const np=nestedMenu.get(id),op=origin.get(id.split('#')[0]);
    let ok=true;
    if(np)ok=onPath.has(np.id)&&eff.get(np.id)===np.i;
    if(ok&&op)ok=onPath.has(op.id)&&eff.get(op.id)===op.i;
    if(ok)onPath.add(id)
  }
  for(const id of ids)if(onPath.has(id))decisions.push({node_id:id,option_index:eff.get(id)});
  return decisions
}
function synthLoading(text){
  const body=$('synthBody');
  if(!body)return;
  body.replaceChildren(el('div','synth-loading',text||'正在读取…'));
  synthUpdateButtons();
}
function synthRenderError(text,extra='',availableTemplates=[],needsTemplate=false){
  const body=$('synthBody');
  if(!body)return;
  const message=text||'生成预览失败';
  synthState.errorText=message;
  const box=el('div','synth-error-box');
  box.append(el('div','synth-error',message));
  if(extra)box.append(el('small','',extra));
  if(needsTemplate){
    const help=el('section','synth-template-help');
    help.append(el('b','','如何补充真实模板档？'),
      el('p','',(data.session?'在启动器中点击「启动存档助手」':'双击「启动存档助手.cmd」')+'，用上方的节点 ID 搜索目标节点。'),
      el('p','','在「选择已有存档」中选好来源，点「保存为节点模板」。也可以开启「连续捕获」，再到游戏中停在该节点，用 #017 以外的普通槽保存一次。'),
      el('p','','确认节点显示「已归档」后，回到这里重新检查。检查只会刷新预览。'),
      button('重新检查模板','',openSynthesizeDialog));
    box.append(help)
  }
  if(Array.isArray(availableTemplates)&&availableTemplates.length){
    const avail=el('div','synth-available');
    avail.append(el('b','','当前已有真实模板的节点：'));
    const list=el('ul');
    for(const item of availableTemplates){
      const n=item.count?('（'+item.count+' 份）'):'';
      list.append(el('li','',(item.target_node_label||item.target_node_id)+n+
        (item.target_node_id?' · '+item.target_node_id:'')));
    }
    avail.append(list);
    box.append(avail);
  }
  body.replaceChildren(box);
  synthSetNotice('');
}
function synthMetaRow(dl,label,value){
  dl.append(el('dt','',label),el('dd','',value));
}
// Auto-Rebase hit an upstream choice that is neither user-specified nor uniquely
// inferable from the original save. Name the exact step(s) to fill in place,
// instead of a blanket "start over" error.
function synthRenderMissing(data){
  const body=$('synthBody');
  if(!body)return;
  const reached=data?.reached_node_id||'';
  const expected=data?.expected_node_id||'';
  synthState.errorText='自动溯源重算：仍有历史选择未确定，请就地补选后再生成。';
  const box=el('div','synth-missing-box');
  box.append(el('div','synth-rebase-note',
    '改选历史节点后，已从「空白存档」重新推演。请先补选下面这一步。'));
  const list=el('ul','synth-missing-list');
  const li=el('li');
  li.append(el('b','',synthNodeLabel(reached)),el('code','',reached));
  li.append(el('small','', '请在推演画布 / 左侧目录中就地点选这一步（及其后续），再点「按当前推演生成 #017」。'));
  list.append(li);
  box.append(el('b','','缺少的选择：'),list);
  if(expected&&expected!==reached){
    box.append(el('small','muted','当前路径里下一步是 '+synthNodeLabel(expected)+'（'+expected+'），补选上面这一步后会自动继续。'))
  }
  box.append(el('small','muted','若补选后仍提示缺少其它步骤，按同样方式就地补齐即可；原存档与基线记录不会被改动。'));
  body.replaceChildren(box);
  synthSetNotice('');
  synthUpdateButtons();
}
function synthRenderPreview(data){
  const body=$('synthBody');
  if(!body)return;
  body.replaceChildren();
  if(synthState.rebaseNote){
    body.append(el('div','synth-rebase-note',synthState.rebaseNote))
  }
  const meta=el('dl','synth-meta');
  synthMetaRow(meta,'推演基线',data.base?.id==='start01'?'空白存档':data.base?.label||'空白存档');
  synthMetaRow(meta,'推演到达',(data.target_node_label||'')+(data.target_node_id?' · '+data.target_node_id:''));
  const t=data.template||{};
  const source=t.source==='save_assistant'
    ? ' · 存档助手节点副本'+(Number.isInteger(t.source_slot)
        ? '（来源 #'+String(t.source_slot).padStart(3,'0')+'，写入时改为 #017）'
        : '（写入时槽号改为 #017）')
    : '';
  synthMetaRow(meta,'真实模板',(t.label?t.label+' · ':(t.target_id||t.node_id||t.id)+' · ')+
    (t.saved_at||'时间未知')+' · script '+t.script+source);
  body.append(meta);
  if((data.matching_templates||[]).length>1){
    body.append(el('small','synth-multi',
      '该节点有 '+data.matching_templates.length+' 份真实模板，已优先选用与当前推演差异最少的一份。'));
  }
  const pathBox=el('section','synth-section');
  pathBox.append(el('h3','','推演路径摘要'));
  const path=data.decisions||[];
  if(path.length){
    const list=el('ol','synth-path');
    for(const d of path){
      const li=el('li');
      li.append(el('span','synth-path-node',d.node_label||d.node_id||''),
        el('span','synth-path-arrow',' → '),
        el('span','synth-path-option',d.option_text||('选项 '+(d.option_index+1))));
      list.append(li);
    }
    pathBox.append(list);
  }else{
    pathBox.append(el('p','muted','尚未点选任何决策；停在首个可决策节点。'));
  }
  if(synthState.sideNote){
    pathBox.append(el('small','muted','本轮支线标记不参与主路径重放。'));
  }
  body.append(pathBox);

  const diffBox=el('section','synth-section');
  const changes=data.changes||[];
  if(changes.length){
    diffBox.append(el('h3','','相对模板将修改 '+changes.length+' 项（旧值 → 新值，含来源）'));
    const list=el('ul','synth-changes');
    for(const c of changes){
      const li=el('li');
      const head=el('div','synth-change-head');
      head.append(el('b','',c.label||c.field||''),el('code','',c.field||''),
        el('span','synth-old',String(c.old)),el('span','synth-arrow',' → '),
        el('span','synth-new',String(c.new)));
      li.append(head);
      if(c.source_text)li.append(el('small','synth-source','来源：'+c.source_text));
      list.append(li);
    }
    diffBox.append(list);
  }else{
    diffBox.append(el('div','synth-ok',
      '推演状态与该模板完全一致（0 项差异）；写入 #017 会直接使用这份真实模板，仍会先备份原 #017。'));
  }
  body.append(diffBox);

  const trace=data.trace||[];
  if(trace.length){
    const details=el('details','synth-trace');
    details.append(el('summary','','逐步变更明细（'+trace.length+' 条 Prm / 0x8100 变更）'));
    const list=el('ol','synth-trace-list');
    for(const item of trace){
      const li=el('li');
      li.append(el('span','synth-trace-step','步骤 '+item.step+' · '+(item.after||'')),
        document.createTextNode(' '),
        el('b','',(item.field||item.kind)+' '),
        el('span','',String(item.old)+' → '+String(item.new)+' '),
        el('small','',item.script+' @'+item.pc+' '+item.op));
      list.append(li);
    }
    details.append(list);
    body.append(details);
  }
  const notes=[];
  for(const item of data.replay_state?.assumptions||[])notes.push(item);
  if((data.replay_state?.system_writes||[]).length){
    notes.push('重放期间另有 '+data.replay_state.system_writes.length+
      ' 次 0x8200 系统旗标写入仅在内存参考，不写入 System.dat。');
  }
  if(notes.length){
    const details=el('details','synth-trace');
    details.append(el('summary','','计算说明与只读参考（'+notes.length+'）'));
    const list=el('ul','synth-notes');
    for(const note of notes)list.append(el('li','',note));
    details.append(list);
    body.append(details);
  }
  if((data.uncovered||[]).length){
    const details=el('details','synth-trace');
    details.append(el('summary','','未覆盖分支 / 条件（'+data.uncovered.length+'）'));
    const list=el('ul','synth-notes');
    for(const item of data.uncovered)list.append(el('li','',JSON.stringify(item)));
    details.append(list);
    body.append(details);
  }
  const hasChanges=changes.length>0;
  synthState.errorText='';
  synthSetNotice(hasChanges?'':'与模板一致：将直接写入该模板到 #017（仍会备份原 #017）。');
  synthUpdateButtons();
}
async function openSynthesizeDialog(){
  const dialog=$('synthesizeDialog');
  if(!dialog)return;
  if(!dialog.open)dialog.showModal();
  synthSetNotice('');
  synthState.result=null;synthState.request=null;synthState.busy=false;synthState.loading=false;
  synthState.errorText='';synthState.rebaseNote='';
  const seq=++synthState.seq;
  if(selected().game!==1){
    synthRenderError('第一版仅支持《凛祢乌托邦》1st 路线；2nd / 3rd 暂不支持，请先切换到本作。');
    synthUpdateButtons();
    return;
  }
  const historyChanges=synthBaseHistoryChanges();
  let decisions,basePayload;
  if(historyChanges.length){
    // Auto-Rebase: keep the current trial path (inferred history + the user's
    // new overrides + post-base decisions) but replay it from the initial state
    // instead of refusing and making the user switch baselines by hand.
    decisions=synthRebaseDecisions();
    basePayload={base_template_id:'start01'};
    const names=[...new Set(historyChanges.map(item=>item.label))];
    synthState.rebaseNote='检测到改选了历史节点（'+names.slice(0,3).join('、')+
      (names.length>3?' 等':'')+'），已从「空白存档」重算至当前节点。原存档与基线记录不变。';
  }else{
    decisions=synthTrialDecisions();
    basePayload=synthBasePayload();
  }
  synthState.sideNote=[...sidePicks].some(k=>sideGame(k)===1);
  synthState.request={...basePayload,decisions};
  synthState.loading=true;
  synthLoading(synthState.rebaseNote?'正在从「空白存档」按真实剧本重算当前路径…':'正在按真实剧本重放当前推演路径并校验模板…');
  try{
    const data=await checkpointRequest('/checkpoint/synthesize',{
      method:'POST',body:{...synthState.request,dry_run:true},timeout:6000
    });
    if(seq!==synthState.seq||!dialog.open)return;
    synthState.loading=false;
    // Auto-Rebase stopped before the baseline: an upstream step is still
    // undecided, so prompt to fill it in place rather than patching the wrong node.
    const reached=data.frontier?.node_id;
    if(synthState.rebaseNote&&baseStates[1]&&Number.isFinite(phase.get(reached))&&
        phase.get(reached)<baseStates[1].at){
      synthState.result=null;synthState.request=null;
      synthRenderMissing({reached_node_id:reached});
      return;
    }
    synthState.result=data;
    synthState.request={...basePayload,decisions,template_id:data.template?.id};
    synthRenderPreview(data);
  }catch(error){
    if(seq!==synthState.seq||!dialog.open)return;
    synthState.loading=false;
    synthState.request=null;
    if(synthState.rebaseNote&&error.code==='decision_sequence_mismatch'){
      synthRenderMissing(error.data||{});
      return;
    }
    if(synthState.rebaseNote&&error.code==='template_missing'&&
        Number.isFinite(phase.get(error.data?.target_node_id))&&
        phase.get(error.data.target_node_id)<baseStates[1].at){
      synthRenderMissing({reached_node_id:error.data.target_node_id});
      return;
    }
    const target=[error.data?.target_node_label,error.data?.target_node_id].filter(Boolean).join(' · ');
    const missing=error.code==='template_missing';
    const mismatch=error.code==='template_script_mismatch';
    const message=missing?'当前节点还没有真实模板档。':mismatch?'已有模板的剧本与当前推演不匹配。':error.message;
    const fallback=error.data?'':'请先'+liveStartHint+'。离线时仍可使用路线推演。';
    synthRenderError(message||'推演预览失败',target||fallback,
      error.data?.available_templates||[],missing||mismatch);
    synthUpdateButtons();
  }
}
async function applySynthesize(){
  if(synthState.busy||synthState.loading||!synthState.request||!synthState.result)return;
  synthState.busy=true;
  synthSetNotice('正在备份原 #017 并写入推演补丁…');
  synthUpdateButtons();
  try{
    const data=await checkpointRequest('/checkpoint/synthesize',{
      method:'POST',body:{...synthState.request,dry_run:false},timeout:12000
    });
    const dialog=$('synthesizeDialog');
    if(dialog?.open)dialog.close();
    notify(data.message||'已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）',7000);
    refreshCheckpoints(true);
  }catch(error){
    synthSetNotice(error.message||'写入 #017 失败',true);
  }finally{
    synthState.busy=false;
    synthUpdateButtons();
  }
}
async function undoSynthesize(){
  if(synthState.busy||synthState.loading)return;
  synthState.busy=true;
  synthSetNotice('正在还原原 #017…');
  synthUpdateButtons();
  try{
    const data=await checkpointRequest('/checkpoint/undo_patch',{method:'POST',body:{},timeout:5000});
    const dialog=$('synthesizeDialog');
    if(dialog?.open)dialog.close();
    notify(data.message||'已还原原 #017，切回游戏 Load #017 即可',7000);
    refreshCheckpoints(true);
  }catch(error){
    synthSetNotice(error.message||'还原补丁失败',true);
  }finally{
    synthState.busy=false;
    synthUpdateButtons();
  }
}
if($('openSynthesize'))$('openSynthesize').onclick=openSynthesizeDialog;
if($('synthApply'))$('synthApply').onclick=applySynthesize;
if($('synthUndo'))$('synthUndo').onclick=undoSynthesize;
if($('synthesizeDialog'))$('synthesizeDialog').addEventListener('close',()=>{
  synthState.seq++;
  synthState.loading=false;
});
