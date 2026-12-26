// Patch-test-save dialog. No request is sent on page load; offline file:// mode
// stays usable. Only explicit user actions call /patch/meta, /checkpoint/patch
// and /checkpoint/undo_patch, which target transfer slot #017 only.
const patchState={meta:null,loading:false,busy:false,selectedId:'',pending:null};
const patchRoles=['十香','折纸','四糸乃','狂三','琴里'];

function patchSelectedTemplate(){
  return patchState.meta?.templates?.find(t=>t.id===patchState.selectedId)||null
}

function patchTemplateLabel(t){
  const n=lookup.get(t.target_id||t.node_id);
  const name=n?(n.map?nodeName(n):n.chapter+' · '+nodeName(n)):(t.label||t.script||t.target_id||t.id);
  const source=t.source==='save_assistant'
    ? ' · 存档助手副本'+(Number.isInteger(t.source_slot)
        ? '（来源 #'+String(t.source_slot).padStart(3,'0')+'）'
        : '')
    : '';
  return name+' · '+(t.saved_at||t.captured_at||'时间未知')+source
}

function setPatchNotice(text,isError=false){
  const notice=$('patchNotice');
  if(!notice)return;
  notice.textContent=text||'';
  notice.hidden=!text;
  notice.classList.toggle('patch-error',!!isError)
}

function updatePatchButtons(){
  const apply=$('patchApply'),undo=$('patchUndo'),select=$('patchTemplate');
  const loaded=!!patchState.meta;
  if(select)select.disabled=patchState.loading||patchState.busy||!(loaded&&patchState.meta.templates?.length);
  if(apply)apply.disabled=patchState.busy||patchState.loading||!patchState.pending;
  if(undo)undo.disabled=patchState.busy||patchState.loading||!(loaded&&patchState.meta.backup_available)
}

function renderPatchTemplates(preferred=''){
  const select=$('patchTemplate'),info=$('patchTemplateInfo');
  if(!select)return;
  const templates=patchState.meta?.templates||[];
  select.replaceChildren();
  if(info)info.textContent='';
  if(!templates.length){
    select.append(new Option('（没有可用模板）',''));
    patchState.selectedId='';
    return
  }
  for(const t of templates)select.append(new Option(patchTemplateLabel(t),t.id));
  const chosen=templates.find(t=>t.id===preferred)||templates.find(t=>t.id===patchState.selectedId)||templates[0];
  patchState.selectedId=chosen.id;
  select.value=chosen.id
}

function patchField(label,small,input,title){
  const field=el('label','patch-field');
  const cap=el('span');
  cap.append(document.createTextNode(label));
  if(small)cap.append(el('small','',small));
  field.append(cap,input);
  if(title)field.title=title;
  return field
}

function renderPatchForm(){
  const meta=patchState.meta,t=patchSelectedTemplate();
  const scores=$('patchScores'),progress=$('patchProgress'),flagsBox=$('patchFlags'),info=$('patchTemplateInfo');
  if(!scores||!progress||!flagsBox)return;
  scores.replaceChildren();progress.replaceChildren();flagsBox.replaceChildren();
  if(info)info.textContent='';
  const fields=(meta?.prm_fields||[]).slice().sort((a,b)=>a.index-b.index);
  const scoreFields=fields.filter(f=>f.group==='first_scores');
  const progressFields=fields.filter(f=>f.group==='first_progress');
  const flagFields=(meta?.flag_fields||[]).slice().sort((a,b)=>a.id-b.id);
  if(!meta||!t){
    if(info)info.textContent=patchState.loading?'正在读取检查点模板…':'没有可用模板。';
    updatePatchPreview();
    return
  }
  const prm=t.prm||{},flags=new Set(t.flags_set||[]);
  function numberField(f){
    const input=el('input','patch-num');
    input.type='number';input.step='1';input.inputMode='numeric';
    input.id='patchPrm'+f.index;input.dataset.prm=String(f.index);
    input.value=String(Number.isInteger(prm[String(f.index)])?prm[String(f.index)]:0);
    input.setAttribute('aria-label',f.label+' Prm['+f.index+']');
    input.oninput=updatePatchPreview;
    return patchField(f.short||f.label,'Prm['+f.index+']',input,f.label+'（Prm['+f.index+']，基址 '+f.address+'）')
  }
  for(const f of scoreFields)scores.append(numberField(f));
  for(const f of progressFields)progress.append(numberField(f));
  for(const f of flagFields){
    const label=el('label','patch-flag');
    const input=el('input');
    input.type='checkbox';input.id='patchFlag'+f.id;input.dataset.flag=String(f.id);
    input.checked=flags.has(f.id);
    input.setAttribute('aria-label',f.label+' 0x8100['+f.id+']');
    input.onchange=updatePatchPreview;
    label.title=f.label+'（0x8100['+f.id+']，'+f.address+' bit'+f.bit+'）';
    label.append(input,el('span','','#'+f.id+' '+(f.short||f.label)));
    flagsBox.append(label)
  }
  if(info){
    const current=patchRoles.map((name,i)=>name+' '+(Number.isInteger(prm[String(2+i)])?prm[String(2+i)]:0)).join(' / ');
    const keyFlags=flagFields.filter(f=>flags.has(f.id)).map(f=>'#'+f.id).join(' ')||'无';
    info.textContent='脚本 '+(t.script||'未知')+' · 模板当前：'+current+' · 关键旗标：'+keyFlags
  }
  updatePatchPreview()
}

function updatePatchPreview(){
  const t=patchSelectedTemplate(),preview=$('patchPreview'),meta=patchState.meta;
  if(!preview)return;
  preview.replaceChildren();
  patchState.pending=null;
  if(!t||!meta){
    preview.textContent=patchState.loading?'正在读取实时服务补丁信息…':'请选择可用的检查点模板。';
    updatePatchButtons();
    return
  }
  const fields=meta.prm_fields||[],prm=t.prm||{},flags=new Set(t.flags_set||[]);
  const updates={prm:{},flags_8100:{}},lines=[];
  let error='';
  for(const input of $('patchScores').querySelectorAll('input[data-prm]')){
    const index=Number(input.dataset.prm),raw=input.value.trim();
    if(!/^-?\d+$/.test(raw)||Number(raw)<-2147483648||Number(raw)>2147483647){
      error='Prm['+index+'] 必须是 32 位整数。';
      continue
    }
    const value=Number(raw),old=Number.isInteger(prm[String(index)])?prm[String(index)]:0;
    if(value!==old){
      const field=fields.find(f=>f.index===index);
      lines.push('Prm['+index+'] '+(field?.label||'参数')+'：'+old+' → '+value);
      updates.prm[String(index)]=value
    }
  }
  for(const input of $('patchProgress').querySelectorAll('input[data-prm]')){
    const index=Number(input.dataset.prm),raw=input.value.trim();
    if(!/^-?\d+$/.test(raw)||Number(raw)<-2147483648||Number(raw)>2147483647){
      error=error||'Prm['+index+'] 必须是 32 位整数。';
      continue
    }
    const value=Number(raw),old=Number.isInteger(prm[String(index)])?prm[String(index)]:0;
    if(value!==old){
      const field=fields.find(f=>f.index===index);
      lines.push('Prm['+index+'] '+(field?.label||'参数')+'：'+old+' → '+value);
      updates.prm[String(index)]=value
    }
  }
  for(const input of $('patchFlags').querySelectorAll('input[data-flag]')){
    const flagId=Number(input.dataset.flag),value=input.checked?1:0,old=flags.has(flagId)?1:0;
    if(value!==old){
      const field=(meta.flag_fields||[]).find(f=>f.id===flagId);
      lines.push('0x8100['+flagId+'] '+(field?.label||'旗标')+'：'+old+' → '+value);
      updates.flags_8100[String(flagId)]=value
    }
  }
  if(error){
    preview.append(el('div','patch-error',error));
    updatePatchButtons();
    return
  }
  if(lines.length){
    preview.append(el('div','patch-preview-head','将修改 '+lines.length+' 项（旧值 → 新值）：'));
    const list=el('ul');
    for(const line of lines)list.append(el('li','',line));
    preview.append(list);
  }else{
    preview.append(el('div','muted','与模板相同（0 项差异）；仍可写入该模板到 #017，写入前会先备份原 #017。'));
  }
  // Keep the write action available even when every field equals the template,
  // so a template can be written back after a previous patch or failed undo.
  patchState.pending={template_id:t.id,prm:updates.prm,flags_8100:updates.flags_8100};
  updatePatchButtons()
}

async function loadPatchMeta(preferred=''){
  if(patchState.loading||patchState.busy)return;
  patchState.loading=true;
  patchState.meta=null;
  patchState.pending=null;
  renderPatchTemplates('');
  renderPatchForm();
  setPatchNotice('正在读取实时服务补丁信息…');
  updatePatchButtons();
  try{
    const data=await checkpointRequest('/patch/meta',{timeout:4000});
    if(data.key_error)throw Error(data.key_error);
    patchState.meta=data;
    renderPatchTemplates(preferred);
    renderPatchForm();
    if(!data.templates?.length)setPatchNotice('还没有可用模板；请先用存档助手归档节点副本，或确认 checkpoints.json 与 checkpoints/ 中已有检查点归档。');
    else setPatchNotice('');
  }catch(error){
    patchState.meta=null;
    patchState.pending=null;
    renderPatchTemplates('');
    renderPatchForm();
    setPatchNotice((error.message||'无法读取补丁信息')+'（离线 file:// 仍可正常使用路线推演。）',true)
  }finally{
    patchState.loading=false;
    updatePatchButtons()
  }
}

function openPatchDialog(templateId=''){
  const dialog=$('patchDialog');
  if(!dialog)return;
  if(templateId)patchState.selectedId=templateId;
  if(!dialog.open)dialog.showModal();
  loadPatchMeta(patchState.selectedId)
}

async function applyPatch(){
  if(patchState.busy||patchState.loading)return;
  updatePatchPreview();
  const payload=patchState.pending;
  if(!payload)return;
  patchState.busy=true;
  setPatchNotice('正在备份原 #017 并写入补丁…');
  updatePatchButtons();
  try{
    const data=await checkpointRequest('/checkpoint/patch',{method:'POST',body:payload,timeout:8000});
    if(patchState.meta)patchState.meta.backup_available=!!data.backup_available;
    const dialog=$('patchDialog');
    if(dialog?.open)dialog.close();
    notify(data.message||'已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）',7000);
    refreshCheckpoints(true)
  }catch(error){
    setPatchNotice(error.message||'写入 #017 失败',true)
  }finally{
    patchState.busy=false;
    updatePatchButtons()
  }
}

async function undoPatch(){
  if(patchState.busy||patchState.loading)return;
  patchState.busy=true;
  setPatchNotice('正在还原原 #017…');
  updatePatchButtons();
  try{
    const data=await checkpointRequest('/checkpoint/undo_patch',{method:'POST',body:{},timeout:5000});
    if(patchState.meta)patchState.meta.backup_available=data.backup_available!==undefined?!!data.backup_available:true;
    const dialog=$('patchDialog');
    if(dialog?.open)dialog.close();
    notify(data.message||'已还原原 #017，切回游戏 Load #017 即可',7000);
    refreshCheckpoints(true)
  }catch(error){
    setPatchNotice(error.message||'还原补丁失败',true)
  }finally{
    patchState.busy=false;
    updatePatchButtons()
  }
}

if($('openPatch'))$('openPatch').onclick=()=>openPatchDialog();
if($('patchTemplate'))$('patchTemplate').onchange=event=>{
  patchState.selectedId=event.target.value;
  setPatchNotice('');
  renderPatchForm()
};
if($('patchApply'))$('patchApply').onclick=applyPatch;
if($('patchUndo'))$('patchUndo').onclick=undoPatch;
