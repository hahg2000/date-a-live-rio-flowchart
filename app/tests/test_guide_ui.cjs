// Optional browser regression test. Run with Node, Playwright and Chrome.
// All version changes happen in a mocked JS feed in a fresh browser context.
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const entry = name => pathToFileURL(path.resolve(__dirname, '../..', name)).href;
const save = slot => ({
  slot, file:'Game_00'+(slot-1)+'.dat', saved_at:'2026-01-01 10:00:0'+slot,
  mtime_ms:1000+slot, script:'1st/day02_01a', nodeId:'1st/day02_01a#0',
  preview:'选项', chapter:'6 月 27 日', method:'选项', confidence:'高', prm:{}
});

async function checkEvidence(page,records){
  const evidence=async(script,prm={},bits=[])=>page.evaluate(({script,prm,bits})=>{
    const flags_8100=Array.from({length:513},(_,i)=>Number(bits.includes(i)));
    const row={script,prm,flags_8100,flags_8200:Array(636).fill(1)};
    return [...inferChoices(row).keys()].map(key=>{
      const [id,i]=key.split(':');
      const item=lookup.get(id).items[i];
      return [id,item.event||item.text]
    })
  },{script,prm,bits});
  const map='1st/day02_mp1#0', cheer='1st/day02_01a#0';
  for(const [i,name] of ['TOUKA','ORIGAMI','YOSHINO','KURUMI','KOTORI','RINNE'].entries()){
    const event='1st/day02_'+name+'1';
    assert.deepEqual(await evidence('1st/day02_mp2',{10:2},[i+1]),[[map,event]]);
    assert.deepEqual(await evidence(event),[[map,event]])
  }
  for(const [code,name] of [[1,'十香'],[2,'折纸'],[6,'凛祢']]){
    assert.deepEqual(await evidence('1st/day02_01b',{16:code}),[[cheer,'去给'+name+'加油']])
  }
  assert.deepEqual(await evidence('1st\\day02_ORIGAMI0.bin'),[[cheer,'去给折纸加油']]);
  assert.deepEqual(await evidence('1st/day02_ORIGAMI0',{16:1}),[]);
  assert.deepEqual(await evidence('1st/day02_ORIGAMI1',{16:2},[0,2]),[]);
  assert.deepEqual(await evidence('1st/day02_ORIGAMI1',{},[1]),[]);
  assert.deepEqual(await evidence('1st/day02_mp2',{16:3},[2,4]),[]);
  assert.deepEqual(await evidence('1st/day01_mp2',{},[5]),[]);
  assert.deepEqual(await evidence('1st/day01_mp2',{15:2},[5]),[
    ['1st/day01_mp1#0','1st/day01_KOTORI1'],['1st/day01_KOTORI1#0','还是不能不管她']
  ]);
  assert.deepEqual(await evidence('1st/day03_01a',{16:2},[2]),[]);
  assert.deepEqual(await evidence('1st/day03_02',{16:6},[3]),[['1st/day03_mp2#0','1st/day03_YOSHINO2']]);
  assert.deepEqual(await evidence('1st/day04_04',{26:2}),[['1st/day04_03#0','和折纸一起去']]);
  assert.deepEqual(await evidence('1st/day04_ORIGAMI1',{},[2]),[]);
  assert.deepEqual(await evidence('1st/day04_ORIGAMI1',{10:5},[2]),[['1st/day05_mp2#0','1st/day04_ORIGAMI1']]);
  assert.deepEqual(await evidence('2nd/003_03_00',{281:1}),[]);
  assert.deepEqual(await evidence('2nd/502_01_02',{16:2},[2]),[['2nd/010_02_99#0','2nd/502_01_02']]);
  assert.deepEqual(await evidence('3rd/904_02_01',{522:4,523:9}),[['3rd/903_02_01#0','不可以']]);

  // Only the selected row contributes to green marks. A nearby node can
  // be the next menu. System bit 72 is written BEFORE the Origami question.
  records[0].nodeId='1st/day02_ORIGAMI1#0';
  records[0].flags_8200=Array.from({length:636},(_,i)=>Number(i===72));
  Object.assign(records[1],{script:'1st/day02_ORIGAMI1',nodeId:records[0].nodeId,lineOffset:'0x686',
    prm:{2:3,3:0,4:0,5:0,6:0,7:0,10:2,16:2},flags_8100:[0,0,1]});
  await page.evaluate(()=>refreshLocations());
  // An old manual mark reveals 神社 · 神无月 but never selects it.
  const shrine='1st/day02_mp2#0:4';
  await page.evaluate(k=>{restore({...snapshot(),marks:[k]},true);persist();render()},shrine);
  await page.check('#spoiler');
  const place=page.locator('.mapbox .pick.inferred');
  const answer=page.locator('.pick[data-node="1st/day02_01a#0"][data-option="1"]');
  assert.equal(await place.count(),1);
  assert.match(await place.innerText(),/教学楼后 · 折纸/);
  assert.match(await place.getAttribute('title'),/#02 推导.*day02_ORIGAMI1.*0x8100\[2\] = 1/);
  assert.match(await answer.getAttribute('title'),/Prm\[16\] = 2/);
  assert.equal(await page.locator('.current-save .pick.concealed').count(),2);
  assert.equal(await page.locator('.inferred.concealed,.inferred.picked').count(),0);
  assert.deepEqual(await page.evaluate(()=>snapshot().marks),[shrine]);
  assert.equal(await page.locator('#world .pick:enabled,#world .pick.picked').count(),0);
  const old=page.locator('.mapbox [data-node="1st/day02_mp2#0"][data-option="4"]');
  assert.match(await old.textContent(),/神社 · 神无月/);
  assert.doesNotMatch(await old.getAttribute('class'),/concealed|inferred|picked/);
  assert.match(await old.getAttribute('title'),/手动标记/);
  await page.evaluate(()=>jumpOnAtlas(id1('day02_01a')));
  await answer.evaluate(b=>b.click());
  assert.deepEqual(await page.evaluate(()=>snapshot().marks),[shrine]);
  await page.selectOption('#statusSlot','1');
  assert.equal(await page.locator('.inferred,.inferred-tag,.inferred-dot').count(),0);
  assert.equal(await page.locator('#world .pick.picked').count(),0);
  assert.doesNotMatch(await answer.getAttribute('class'),/concealed/);
  assert.match(await answer.getAttribute('title'),/本机存档 #02/);
  assert.equal(await page.locator('.current-save .pick.concealed').count(),2);
  await page.selectOption('#statusSlot','2');
  assert.equal(await answer.isDisabled(),true);
  assert.match(await answer.getAttribute('class'),/inferred/);
  await page.click('[href="#trial"]');
  await page.waitForSelector('#trialPanel');
  assert.equal(await page.locator('.inferred,.inferred-tag,.inferred-dot,.picked').count(),0);
  await page.selectOption('#trialBase','2');
  const state=()=>page.evaluate(()=>[firstState().points['十香'],firstState().points['折纸'],firstState().complete]);
  const choice=page.locator('.trial-origin .pick').first();
  assert.deepEqual(await state(),[3,0,2]);
  assert.equal(await place.isDisabled(),true);
  assert.equal(await old.isEnabled(),true);
  assert.equal(await page.locator('[data-node="1st/day02_TOUKA1#0"]:enabled').count(),0);
  assert.equal(await page.locator('#possible .score').count(),6);
  assert(await page.evaluate(()=>{
    const mid=e=>e.offsetTop+e.offsetHeight/2;
    return [...$('possible').children].every(b=>Math.abs(mid(b)-mid(document.querySelector('.trial-controls>b')))<2)
  }));
  await choice.click();
  assert.deepEqual(await state(),[3,1,3]);
  assert.deepEqual(await page.evaluate(()=>runSnapshot().choices),[['1st/day02_ORIGAMI1#0',0]]);
  await page.click('#restart');
  assert.deepEqual(await state(),[3,0,2]);
  await page.click('#undo');
  assert.deepEqual(await state(),[3,1,3]);
  await page.evaluate(()=>jumpOnAtlas(firstMap(2,2)));
  await old.click();
  assert.equal(await old.getAttribute('aria-pressed'),'true');
  await page.click('[href="#guide"]');
  await page.waitForSelector('.current-save');
  await place.waitFor();
  assert.equal(await page.locator('#world .picked,.trial-origin').count(),0);
  assert.doesNotMatch(await old.getAttribute('class'),/concealed|picked|inferred/);
  records[1].prm[16]=6;
  records[1].prm[2]=9;
  records[1].mtime_ms++;
  await page.evaluate(()=>refreshLocations());
  await page.waitForSelector('.pick.inferred[data-node="1st/day02_01a#0"][data-option="2"]');
  assert.match(await answer.getAttribute('class'),/concealed/);
  assert.deepEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem(key)).marks),[shrine]);
  await page.click('[href="#trial"]');
  await page.waitForSelector('.trial-origin');
  await page.reload();
  await page.waitForSelector('.trial-origin');
  await page.waitForFunction(()=>$('trialBase').value==='snapshot');
  assert.deepEqual(await state(),[3,1,3]);
  assert.equal(await old.getAttribute('aria-pressed'),'true');
  await page.selectOption('#trialBase','2');
  assert.deepEqual(await state(),[9,0,2]);
  assert.equal(await old.getAttribute('aria-pressed'),'false');
  await page.click('#undo');
  assert.deepEqual(await state(),[3,1,3]);
  await page.selectOption('#trialBase','');
  assert.deepEqual(await state(),[0,0,0]);
  const checks=await page.evaluate(()=>{
    function start(id,prm,offset=null){
      const g=lookup.get(id).game;
      const values=Object.fromEntries(baseParams[g].map(i=>[i,0]));
      setBase(g,baseSnapshot({script:id.split('#')[0],nodeId:id,slot:4,saved_at:'2026-01-01',
        lineOffset:offset,prm:{...values,...prm}},g))
    }
    const question=id1('day02_ORIGAMI1');
    start(question,{3:1,10:2},'0xb6e');
    const past=[beforeBase(question),firstState().complete,firstState().points['折纸']];
    setBase(1,null);
    const event=id2('502_01_02');
    start(event,{259:1});
    const plus=lookup.get(event).items.findIndex(v=>v.points===1);
    answers.set(event,plus);
    const second=[beforeBase(secondMaps[0]),beforeBase(event),secondState().points['折纸']];
    answers.delete(event);
    start(id2('601_14_01'),{258:4,266:3});
    answers.set(id2('601_14_01'),0);
    const personal=secondState().endings['十香'].total;
    answers.delete(id2('601_14_01'));setBase(2,null);
    const endings=[];
    for(const [a,b] of [[1,3],[2,3],[2,4]]){
      start(id3('904_02_01'),{522:a,523:b});
      answers.set(id3('904_02_01'),1);
      endings.push([...thirdState().goals])
    }
    answers.delete(id3('904_02_01'));setBase(3,null);
    return {past,second,personal,endings}
  });
  assert.deepEqual(checks,{past:[true,3,1],second:[true,false,2],personal:4,
    endings:[['凛绪与凛祢'],['或守结局'],['鞠奈结局']]});
  await page.click('[href="#guide"]');
  await page.waitForSelector('.current-save');
  records.splice(0,2,save(1),save(2));
  await page.evaluate(()=>refreshLocations());
  await page.uncheck('#spoiler')
}

async function checkHistory(page,records){
  const menu='1st/day02_ORIGAMI1#0';
  const first=page.locator('.pick[data-node="'+menu+'"][data-option="0"]');
  const other=page.locator('.pick[data-node="'+menu+'"][data-option="1"]');
  const place=page.locator('.mapbox .pick[data-node="1st/day02_mp1#0"][data-option="3"]');
  const flags=(...bits)=>Array.from({length:636},(_,i)=>Number(bits.includes(i)));
  const refresh=async(...bits)=>{
    records[0].flags_8200=flags(...bits);
    await page.evaluate(()=>refreshLocations())
  };
  const hidden=async b=>b.evaluate(e=>e.classList.contains('concealed'));
  await page.check('#spoiler');
  await refresh(59,72);
  assert(!await hidden(place));
  assert.match(await place.getAttribute('title'),/0x8200\[72\]/);
  assert.match(await place.getAttribute('class'),/title-only/);
  assert(await hidden(first)&&await hidden(other));
  assert.doesNotMatch(await other.getAttribute('aria-label'),/偷懒|折纸/);
  assert.equal(await page.locator('.inferred,.inferred-tag,.inferred-dot,.picked').count(),0);
  assert.equal(await page.locator('.mapbox .pick:not(.concealed)').count(),2); // plus the manual shrine
  assert.equal(await page.locator('.mapbox').nth(2).locator('.map-progress').innerText(),'（1/11）');
  await page.fill('#query','一起偷懒');
  assert.equal(await page.locator('#toc button').count(),0);
  await page.fill('#query','');
  await refresh(128); // Written inside A only. B and all other menus stay hidden.
  assert(!await hidden(place)&&!await hidden(first)&&await hidden(other));
  assert.match(await first.getAttribute('title'),/0x8200\[128\]/);
  await refresh(59);
  assert(await hidden(place)&&await hidden(first)&&await hidden(other));
  await refresh(71);
  const kotori=page.locator('.mapbox .pick[data-node="1st/day02_mp1#0"][data-option="10"]');
  assert(!await hidden(kotori));
  assert.equal(await kotori.locator('.effect').isVisible(),false);
  assert.doesNotMatch(await kotori.getAttribute('title'),/路线分/);
  await refresh(59);
  assert.doesNotMatch(await page.locator('#toc').innerText(),/教学楼后/);
  await page.click('#overview');
  assert.doesNotMatch(await page.locator('#world').innerText(),/教学楼后|给折纸加油后/);
  await page.click('#expanded');
  const replay=await page.evaluate(()=>{
    const original=exportedPositions;
    applyLocations([{...activeSave(),script:'1st/day04_ORIGAMI1',nodeId:'1st/day04_ORIGAMI1#0',prm:{10:5}}]);
    const result=[directoryName(lookup.get(id1('day04_ORIGAMI1'))),canShow(firstMap(4,1),0),canShow(map5,6)];
    applyLocations(original);
    return result
  });
  assert.deepEqual(replay,['折纸 · 地点未揭晓',false,true]);
  const base=await page.evaluate(()=>runSnapshot());
  await page.evaluate(id=>jumpOnAtlas(id),menu);
  await page.click('#editSeen');
  await first.click();
  assert(!await hidden(place)&&!await hidden(first)&&await hidden(other));
  assert.equal(await first.getAttribute('aria-pressed'),'true');
  await page.click('#editSeen');
  assert(await first.isDisabled());
  assert.deepEqual(await page.evaluate(()=>runSnapshot()),base);
  assert.equal(await page.locator('.inferred,.picked').count(),0);
  await page.reload();
  await page.waitForSelector('.current-save');
  assert(!await hidden(first)&&await hidden(other));
  await page.evaluate(id=>jumpOnAtlas(id),menu);
  await page.click('#editSeen');
  await first.click();
  assert(await hidden(place)&&await hidden(first));
  await page.click('#editSeen');
  assert.deepEqual(await page.evaluate(()=>snapshot().marks),['1st/day02_mp2#0:4']);
  await page.uncheck('#spoiler');
  assert(!await hidden(other));
  assert.match(await page.locator('#toc').textContent(),/教学楼后/);
  const cases=await page.evaluate(()=>{
    function known(rows){
      return [...collectHistory(rows,[]).keys()].sort()
    }
    function system(...bits){
      return known([{flags_8200:Array.from({length:636},(_,i)=>Number(bits.includes(i)))}])
    }
    const event={script:'1st/day02_ORIGAMI1',nodeId:'1st/day02_ORIGAMI1#0',slot:2};
    return [
      known([{...event,lineOffset:'0x686'}]),known([{...event,lineOffset:'0x7ca'}]),
      known([{...event,lineOffset:'0xd80'}]),known([{...event,script:'1st/day02_01a',confidence:'高'}]),
      known([{script:'1st/day02_mp2',prm:{10:2},flags_8100:[0,0,1],slot:2},
        {script:'1st/day03_01a',prm:{10:3},flags_8100:[0,0,1],slot:1}]),
      system(37,59,483),system(36),system(299),system(611),
      known([{script:'1st/day03_ORIGAMI1',nodeId:'1st/day03_ORIGAMI1#1',confidence:'高',slot:1}])
    ]
  });
  const origami='1st/day02_mp1#0:3';
  assert.deepEqual(cases,[
    [origami],[menu+':0',origami],[origami],[],[origami],[],['1st/day01_mp1#0:6'],
    ['2nd/010_02_99#0:6','2nd/502_01_02#0:0'],['3rd/901_03_00#0:0'],
    ['1st/day03_ORIGAMI1#0:0','1st/day03_mp1#0:3']
  ])
}

async function checkStages(page){
  const results=await page.evaluate(()=>{
    const original=exportedPositions;
    const checks={rinne:{name:'凛祢线入口',ok:false}};
    for(const stage of ['rank','with','date','route'])firstCast.forEach((name,i)=>{
      checks[stage+i]={name,ok:false,flags_8100:stage==='date'?[22+i]:[],rule:'测试条件'}
    });
    checks.with0.fallback=true;
    const row={...activeSave(),checks,flags_8100:Array(164).fill(0),
      prm:{8:0,10:2,14:0,17:0,18:0,19:0,20:0,21:0}};
    function show(script,day,offset=null){
      const current={...row,script:'1st/'+script,lineOffset:offset,prm:{...row.prm,10:day}};
      applyLocations([current]);
      return ['date','route'].map(key=>plan.items.filter(p=>p.check?.startsWith(key)&&p.el.querySelector('.condition-tag')).length)
    }
    const result={};
    result.early=show('day02_ORIGAMI1',2);
    result.exportEarly=statusSnapshot().sheet.querySelectorAll('.unmet').length;
    result.hint=document.querySelector('[data-check=date1]').title;
    result.hover=plan.items.find(p=>p.check==='date1').el.querySelector('.in-head').title;
    result.beforeMap=show('day05_01d',5);
    result.onMap=show('day05_mp2',5);
    result.missing=document.querySelector('[data-check=date1]').title;
    result.during=show('day05_ORIGAMI2',5);
    result.beforeSwitch=show('day05_02',5,'0x132');
    result.afterSwitch=show('day05_02',5,'0x629');
    result.routeMissing=document.querySelector('[data-check=route1]').title;
    row.prm[8]=2;row.prm[18]=2;row.flags_8100[23]=1;
    checks.route1.ok=true;
    result.personal=show('day05_ORIGAMI3',5);
    result.completed=document.querySelector('[data-check=date1]').textContent;
    result.routeOk=document.querySelector('[data-check=route1]').classList.contains('met');
    result.raw=checks.date1.ok;
    result.reset=show('day02_01b',2);
    result.leaked=world.querySelectorAll('.condition-tag').length;
    const state=(script,key)=>grade(displayChecks({script,checks:{[key]:{ok:false}}})[key]);
    result.otherGames=[
      state('2nd/023_02_99','route0'),state('2nd/601_11_01','route0'),
      state('2nd/601_11_01','good0'),state('2nd/601_19_01','good0'),
      state('3rd/904_02_01','end0'),state('3rd/904_03_04','end0')
    ];
    applyLocations(original);
    return result
  });
  assert.deepEqual(results.early,[0,0]);
  assert.equal(results.exportEarly,0);
  assert.match(results.hint,/后续阶段/);
  assert.match(results.hover,/后续阶段/);
  assert.deepEqual(results.beforeMap,[0,0]);
  assert.deepEqual(results.onMap,[5,0]);
  assert.match(results.missing,/0x8100\[23\] 需为 1/);
  assert.match(results.missing,/Prm\[18\] 需为 1/);
  assert.deepEqual(results.during,[5,0]);
  assert.deepEqual(results.beforeSwitch,[5,0]);
  assert.deepEqual(results.afterSwitch,[5,5]);
  assert.match(results.routeMissing,/Prm\[17–21\].*等于 2/);
  assert.match(results.routeMissing,/Prm\[8\] 需为 2 · 折纸/);
  assert.deepEqual(results.personal,[5,5]);
  assert.equal(results.completed,'已通过');
  assert.equal(results.routeOk,true);
  assert.equal(results.raw,false);
  assert.deepEqual(results.reset,[0,0]);
  assert.equal(results.leaked,0)
  assert.deepEqual(results.otherGames,['pending','unmet','pending','unmet','pending','unmet'])
}

async function main(){
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try{
    const page = await browser.newPage({viewport:{width:1440,height:900}});
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(5000);
    let records = [save(1),save(2)];
    await page.route('**/app/saves.js*',route=>route.fulfill({
      contentType:'application/javascript',body:'window.SAVES_DATA='+JSON.stringify(records)
    }));
    await page.goto(entry('约战流程图.html'));
    const marker = page.locator('#world .save-position');
    const note = page.locator('#saveNote');
    const selected = async slot=>{
      await marker.waitFor();
      assert.equal(await marker.count(),1);
      assert.equal(await marker.getAttribute('data-slot'),String(slot))
    };
    await selected(2);
    await checkEvidence(page,records);
    await checkHistory(page,records);
    await checkStages(page);
    assert.equal(await page.locator('#detail,#inspect,#copyPanel,.tocpanel .trial,.bookmark').count(),0);
    await page.selectOption('#statusSlot','1');
    await selected(1);
    await note.fill('选项前');
    await page.click('#overview');
    await selected(1);
    await page.click('#expanded');
    await page.selectOption('#statusSlot','2');
    assert.equal(await note.inputValue(),'');
    await note.fill('另一份档案');
    await page.reload();
    await selected(2);
    assert.equal(await note.inputValue(),'另一份档案');
    await page.selectOption('#statusSlot','1');
    assert.equal(await note.inputValue(),'选项前');
    const text = await page.evaluate(()=>statusSnapshot().sheet.textContent);
    assert(text.includes('选项前')&&!text.includes('另一份档案'));
    assert(await page.locator('.current-save .pick').first().isDisabled());
    assert.equal(await page.locator('.current-save .picked').count(),0);
    await page.click('[href="#trial"]');
    await page.waitForSelector('#trialPanel');
    assert.equal(await page.locator('#world .save-position,#world .picked').count(),0);
    await page.locator('#world .chosen .pick').last().click();
    assert(await page.isEnabled('#undo'));
    await page.click('#undo');
    await page.click('[href="#guide"]');
    await selected(1);
    assert.equal(await page.locator('.current-save .picked').count(),0);
    records[0].mtime_ms++;
    await page.evaluate(()=>refreshLocations());
    await page.waitForFunction(()=>document.querySelector('#saveNote').value==='');
    records.shift();
    await page.evaluate(()=>refreshLocations());
    await selected(2);
    records[0].nodeId=null;
    await page.evaluate(()=>refreshLocations());
    assert.equal(await marker.count(),0);
    await page.goto(entry('路线推演.html'));
    await page.waitForSelector('#trialPanel');
    assert.deepEqual(errors,[]);
    console.log('Guide views, notes, local history, save evidence, stage checks, markers and trial isolation passed.')
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1});
