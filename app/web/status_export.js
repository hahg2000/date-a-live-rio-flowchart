// Freeze just the selected panel before the next offline refresh can replace it.
function statusSnapshot(){
  const r=activeSave(), all=$('exportDetails').checked;
  const sheet=el('article','status-sheet'), title=titles[saveGame(r)]||'约战';
  const label=r.live?'实时状态':'存档 '+slotLabel(r);
  const time=r.live?stamp(Date.parse(r.updated_at)):r.saved_at;
  const name=title+'-'+label.replace(' ','')+'-'+time.replace(/:/g,'').replace(' ','-');
  const heading=el('div','sheet-heading');
  heading.append(el('h2','',title+' · '+label),el('small','','导出于 '+stamp(Date.now())));
  const content=$('statusBody').cloneNode(true);
  content.removeAttribute('id');
  content.querySelector('.save-identity .row').remove();
  const note=content.querySelector('.save-note'), text=r.live?'':noteFor(r).trim();
  if(text){
    note.replaceChildren(el('b','','存档备注'),el('div','note-text',text));
    content.querySelector('.save-identity').append(note)
  }else note?.remove();
  sheet.append(heading,content);
  const gates=sheet.querySelector('.stat-gates');
  gates.querySelector('.matrix-tip')?.remove();
  for(const b of gates.querySelectorAll('button[data-check]')){
    const mark=el('span',b.className);
    mark.append(...b.childNodes);b.replaceWith(mark)
  }
  for(const detail of gates.querySelectorAll('.matrix-detail')){
    if(!all&&detail.hidden){detail.remove();continue}
    detail.hidden=false;
    detail.classList.add('sheet-detail')
  }
  if(all&&gates.querySelector('.matrix-details')){
    const first=gates.querySelector('.matrix-details'), rest=el('div','matrix-details');
    for(const d of [...first.children]){
      if(!d.id.startsWith('rule-rank')&&d.id!=='rule-rinne')rest.append(d)
    }
    const later=el('section','stat-section stat-gates sheet-later');
    later.append(el('h3','','同行、6/30 与个人线判定'));
    const common=rest.querySelectorAll('.prerequisite');
    if(common.length){
      later.append(el('div','sheet-caption','五条个人线共用的进度检查 · '+r.checks.route0.source),common[0]);
      for(const d of [...common].slice(1))d.remove()
    }
    later.append(rest);
    gates.after(later)
  }
  content.querySelectorAll('.matrix-detail').forEach(e=>e.removeAttribute('id'));
  for(const detail of content.querySelectorAll('details')){
    // Convert disclosures to plain text so closed browser controls cannot clip the output.
    const expanded=all||detail.open;
    const row=el('div','sheet-detail');
    const caption=el('div','sheet-caption');
    caption.append(...detail.querySelector('summary').childNodes);
    detail.querySelector('summary').remove();
    if(!expanded&&!detail.closest('.stat-gates')){
      detail.remove();continue
    }
    if(detail.dataset.group==='params'){
      const appendix=detail.parentElement;
      appendix.className='stat-section sheet-appendix';
      detail.replaceWith(el('h3','',caption.textContent),row);
    }else{
      row.append(caption);
      detail.replaceWith(row)
    }
    if(expanded)row.append(...detail.childNodes)
  }
  content.querySelector('.stat-debug')?.remove();
  if(all&&gates.querySelectorAll('.rule').length>=6)gates.classList.add('sheet-full-gates');
  return {sheet,name}
}

async function statusPng(sheet){
  // Use the same, self-contained CSS for browser layout and local SVG rasterization.
  const host=el('div','sheet-measure');
  host.append(sheet);document.body.append(host);
  const width=sheet.offsetWidth,height=sheet.offsetHeight;
  host.remove();
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  const frame=document.createElementNS(svg.namespaceURI,'foreignObject');
  const scale=Math.min(2,Math.floor(16000/height*100)/100);
  if(scale<0.5)throw Error('图片过长，请使用“打印 / PDF”。');
  svg.setAttribute('width',Math.ceil(width*scale));
  svg.setAttribute('height',Math.ceil(height*scale));
  svg.setAttribute('viewBox','0 0 '+width+' '+height);
  frame.setAttribute('width',width);frame.setAttribute('height',height);
  const style=el('style','',$('guideTheme').textContent+$('statusStyles').textContent);
  sheet.prepend(style);frame.append(sheet);svg.append(frame);
  const image=new Image();
  image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg));
  await image.decode();
  const canvas=document.createElement('canvas');
  canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
  canvas.getContext('2d').drawImage(image,0,0);
  return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(Error('PNG')),'image/png'))
}

$('saveStatusImage').onclick=async()=>{
  const button=$('saveStatusImage');
  button.setAttribute('aria-busy','true');
  button.disabled=true;
  try{
    if(spoiler)notify('长图只保存存档状态，可能包含尚未揭晓的剧情和路线条件。');
    const {sheet,name}=statusSnapshot();
    const blob=await statusPng(sheet);
    const download=el('a');
    download.download=name+'.png';download.href=URL.createObjectURL(blob);
    document.body.append(download);download.click();download.remove();
    setTimeout(()=>URL.revokeObjectURL(download.href),30000)
  }catch(error){
    console.error(error);
    notify('长图生成失败，请用“打印 / PDF”保存此存档。')
  }finally{button.removeAttribute('aria-busy');button.disabled=!activeSave()?.prm}
};

$('printStatus').onclick=()=>{
  const {sheet,name}=statusSnapshot();
  const previous=document.title;
  sheet.classList.add('sheet-print');
  document.body.append(sheet);
  document.title=name;
  function cleanup(){
    sheet.remove();document.title=previous;
    window.removeEventListener('afterprint',cleanup)
  }
  window.addEventListener('afterprint',cleanup);
  try{window.print()}catch(error){cleanup();notify('无法打开打印窗口。')}
};
