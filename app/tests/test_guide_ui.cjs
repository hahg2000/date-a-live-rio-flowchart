// Optional browser regression test. Run with Node, Playwright and Chrome.
// All version changes happen in a mocked JS feed in a fresh browser context.
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const entry = name => pathToFileURL(path.resolve(__dirname, '../..', name)).href;
const save = slot => ({
  slot, file:'Game_'+String(slot-1).padStart(3,'0')+'.dat', saved_at:'2026-01-01 10:00:'+String(slot).padStart(2,'0'),
  mtime_ms:1000+slot, script:'1st/day02_01a', nodeId:'1st/day02_01a#0',
  preview:'选项', chapter:'6 月 27 日', method:'选项', confidence:'高', prm:{}
});

async function checkSpoiler(page){
  const toggle=page.locator('#spoiler');
  assert(await toggle.isChecked());
  await page.locator('#stage').click({position:{x:2,y:2}});
  await page.keyboard.press('F11');
  assert.deepEqual(await page.evaluate(()=>[document.activeElement.id,getComputedStyle(stage).outlineStyle]),['stage','none']);
  await page.keyboard.press('Tab');
  assert(await page.evaluate(()=>document.activeElement.matches('button:focus-visible')&&getComputedStyle(document.activeElement).outlineStyle!=='none'));

  const concealed=await page.evaluate(()=>{
    const style=b=>{
      const s=getComputedStyle(b);
      return [s.backgroundColor,s.borderColor,s.borderStyle,getComputedStyle(b.querySelector('.word')).visibility]
    };
    return ['.pick.concealed:not(.danger,.conflict)','.independent-be.concealed','.to-memory159.concealed']
      .map(selector=>style(world.querySelector(selector)))
  });
  assert.equal(concealed[0][3],'hidden');
  assert.deepEqual(concealed[1],concealed[0]);
  assert.deepEqual(concealed[2],concealed[0]);
  assert(await page.isHidden('#riskLegend'));
  assert.equal(await page.locator('.pick[aria-label*="BE"],.pick[aria-label*="Memory 159"]').count(),0);
  // A legacy record has no preference. Even previously seen answers get no ending hints.
  await page.evaluate(()=>{
    const old=snapshot();
    delete old.spoiler;
    for(const b of [world.querySelector('.independent-be'),world.querySelector('.to-memory159')])
      old.marks.push(b.dataset.node+':'+b.dataset.option);
    localStorage.setItem(key,JSON.stringify(old))
  });
  await page.reload();
  assert(await toggle.isChecked());
  for(const selector of ['.independent-be','.to-memory159']){
    const answer=page.locator(selector).first();
    assert(await answer.locator('.word').isVisible());
    assert(await answer.locator('.effect').isHidden());
    assert.doesNotMatch(await answer.getAttribute('title')+await answer.getAttribute('aria-label'),/BE|断线|坏结局|Memory 159/)
  }
  await page.click('#overview');
  assert.equal(await page.locator('.flowbox.risk,[title*="含独立 BE"]').count(),0);
  await page.keyboard.press('Escape');
  assert(await page.isHidden('#overviewDialog'));
  await page.evaluate(()=>marks.clear());
  await toggle.uncheck();
  await page.click('#overview');
  assert(await page.locator('#overviewWorld .flowbox.risk').count()>0);
  await page.mouse.click(6,6);
  assert(await page.isHidden('#overviewDialog'));
  await page.reload();
  assert(!await toggle.isChecked());
  assert(await page.isVisible('#riskLegend'));
  assert(await page.locator('.independent-be .effect').first().isVisible());
  // Re-enabling protection must not fade out the old red borders over several frames.
  const instant=await page.evaluate(()=>{
    $('spoiler').click();
    const border=getComputedStyle(world.querySelector('.concealed:not(.danger,.conflict)')).borderColor;
    return [...world.querySelectorAll('.danger.concealed:not(.conflict)')].every(b=>getComputedStyle(b).borderColor===border)
  });
  assert(instant);
  await toggle.uncheck()
}

async function checkGuideNavigation(page,records){
  assert.equal(await page.locator('#levels,#expanded').count(),0);
  assert.equal(await page.innerText('.zoomset #overview'),'总览');
  assert(await page.locator('#world .inlinebox').count()>0);
  const originalCount=records.length;
  while(records.length<24)records.push(save(records.length+1));
  records.at(-1).flags_8100=Array(164).fill(0);
  await page.evaluate(()=>refreshLocations());
  const centered=async expected=>{
    await page.waitForFunction(()=>!world.getAnimations().length);
    const result=await page.evaluate(()=>{
      const r=world.querySelector('.chosen').getBoundingClientRect(),s=stage.getBoundingClientRect();
      return [zoom,Math.round(r.left+r.width/2-s.left-s.width/2),Math.round(r.top+r.height/2-s.top-s.height/2)]
    });
    assert.equal(result[0],expected);
    assert(result.slice(1).every(d=>Math.abs(d)<=1),'card centre '+result)
  };
  for(const [width,height] of [[1920,1080],[1440,900],[1280,800]]){
    await page.setViewportSize({width,height});
    const aligned=await page.evaluate(()=>{
      const bar=$('saveActions'),mark=$('editSeen').getBoundingClientRect();
      const first=$('guideScores').firstElementChild.getBoundingClientRect();
      const left=first.top>=mark.bottom?bar.querySelector('.toggle').getBoundingClientRect().left
        :mark.right+parseFloat(getComputedStyle(bar).columnGap);
      return Math.abs(first.left-left)<1
    });
    assert(aligned,'guide scores align left at '+width);
    const small=await page.evaluate(()=>{scaleBy(.55/zoom);return zoom});
    await page.locator('#toc').getByText('给十香加油后',{exact:true}).click();
    await centered(small);
    await page.locator('#world .in-head').filter({hasText:'加油对象'}).click();
    await centered(small);
    assert(await page.evaluate(()=>{
      const event=plan.items.find(p=>p.inline&&p.placeCard&&positionOf(planNodeIds(p)[0])!==p);
      event.el.querySelector('.in-head').click();
      return event.el.classList.contains('chosen')
    }),'centre the clicked event even when it shares the map ID');
    await centered(small);
    await page.click('#center');
    await centered(small);
    await page.locator('#toc').getByText('加油对象',{exact:true}).click();
    const large=await page.evaluate(()=>{scaleBy(1.5/zoom);return zoom});
    await page.click('#world .chosen .in-head');
    await centered(large);
    const chartState=()=>page.evaluate(()=>[current,zoom,dx,dy,statusSnapshot().sheet.lastElementChild.textContent]);
    const before=await chartState();
    await page.click('#overview');
    assert(await page.isVisible('#overviewDialog[open]'));
    const overview=await page.evaluate(()=>{
      const dialog=overviewDialog.getBoundingClientRect(),frame=overviewStage.getBoundingClientRect();
      const boxes=overviewPlan.items.filter(p=>p.el.matches('.flowbox,.date'));
      const fits=boxes.every(p=>{
        const b=p.el.getBoundingClientRect();
        return p.el.matches('button')&&b.top>=frame.top&&b.bottom<=frame.bottom&&b.left>=frame.left&&b.right<=frame.right
      });
      const common=boxes.find(p=>p.title.startsWith('6/26 · 地图 2 后')).el;
      const css=getComputedStyle(common);
      const locked=boxes.filter(p=>p.who==='凛祢'&&(p.placeMaps||p.kind==='special'));
      return {
        fits:fits&&dialog.left>0&&dialog.top>0&&dialog.right<innerWidth&&dialog.bottom<innerHeight,
        stone:css.backgroundColor===getComputedStyle(boxes.find(p=>p.title==='加油后汇合').el).backgroundColor&&
          css.borderStyle==='solid'&&common.clientWidth>common.firstElementChild.offsetWidth,
        locks:locked.map(p=>p.el.classList.contains('ruledout')&&getComputedStyle(p.el).borderTopStyle==='solid'),
        cheer:boxes.find(p=>p.ids.includes('1st/day02_RINNE0#scene')).el.classList.contains('ruledout'),
        unlocked:locked.every(p=>!cardRoundLock(p,Array(30).fill(1))),
        intact:plan.detail&&plan.root===world&&overviewPlan.root!==world
      }
    });
    assert.deepEqual(overview,{fits:true,stone:true,locks:Array(5).fill(true),cheer:false,unlocked:true,intact:true});
    await page.click('#overviewDialog form button');
    assert.deepEqual(await chartState(),before);
    await page.click('#overview');
    await page.locator('#overviewWorld .role').filter({hasText:'楼梯平台 / 天宫塔'}).click();
    assert(await page.isHidden('#overviewDialog'));
    await page.waitForFunction(()=>!world.classList.contains('live-pan'));
    assert.deepEqual(await page.evaluate(()=>[current,plan.chosen.who,plan.chosen.sub]),['1st/day02_mp1#0','凛祢','楼梯平台']);
    await centered(large);
    await page.click('#overview');
    await page.locator('#overviewWorld .date').filter({hasText:'6 / 28'}).click();
    await page.waitForFunction(()=>!world.classList.contains('live-pan'));
    assert(await page.evaluate(()=>current===firstMap(3,1)&&plan.chosen.el.matches('.mapbox.chosen')));
    await centered(large);
    // Some dates also have a matching non-interactive label on the detailed chart.
    await page.click('#overview');
    await page.locator('#overviewWorld .date').filter({hasText:'路线选择'}).press('Enter');
    await page.waitForFunction(()=>!world.classList.contains('live-pan'));
    assert(await page.evaluate(()=>current===id1('day04_03')&&plan.chosen.el.matches('.flowbox.chosen')));
    await centered(large);

    await page.click('#saveList');
    const fixed=await page.evaluate(()=>{
      const dialog=$('saveOverview'),list=$('saveRows');
      const positions=()=>[dialog.querySelector('button'),$('saveListTitle'),$('saveSummary'),$('saveSource')]
        .map(e=>e.getBoundingClientRect().top);
      const before=positions();
      list.scrollTop=list.scrollHeight;
      return list.scrollTop>0&&dialog.scrollHeight===dialog.clientHeight&&
        positions().every((y,i)=>y===before[i])
    });
    assert(fixed,'only the save list scrolls at '+width);
    await page.click('#saveOverview form button');
    assert(await page.isHidden('#saveOverview'))
  }
  records.length=originalCount;
  await page.setViewportSize({width:1440,height:900});
  await page.reload();
  await page.waitForSelector('.current-save')
}

async function checkDirectory(page,records){
  // #10 is deliberately newer than the selected #11. The dot and the
  // selected slot must not change either the representative or the total.
  const samples=[
    [5,'01a'],[6,'01a'],[17,'01a'],[7,'TOUKA0'],[11,'01b'],[10,'01b'],[13,'ORIGAMI1'],[14,'ORIGAMI1']
  ].map(([slot,event],order)=>{
    const script='1st/day02_'+event;
    return {...save(slot),script,nodeId:script+(['01b','TOUKA0'].includes(event)?'#scene':'#0'),
      saved_at:'2026-01-01 10:00:0'+order,prm:{16:2}}
  });
  const rows=await page.evaluate(({samples,records})=>{
    applyLocations(samples);
    pinnedSlot=11;
    renderList();
    const rows=[...$('toc').querySelectorAll('button:has(.toc-slot)')].map(b=>{
      const name=b.querySelector('.toc-title'),badge=b.querySelector('.toc-slot');
      const t=name.getBoundingClientRect(),s=badge.getBoundingClientRect();
      const dot=b.querySelector('.inferred-dot')?.getBoundingClientRect();
      return [name.textContent,badge.textContent,badge.classList.contains('selected'),badge.title,
        s.top>=t.bottom&&Math.abs(t.left-s.left)<1, s.left>=t.right&&s.top<t.bottom,
        t.width>0&&name.scrollWidth<=name.clientWidth&&b.title.includes(name.textContent),
        !!dot&&dot.top>=t.top&&dot.bottom<=t.bottom]
    });
    pinnedSlot=null;
    applyLocations(records);
    return rows
  },{samples,records});
  assert.deepEqual(rows.map(r=>r.slice(0,7)),[
    ['加油对象','#17 等 3 个存档',false,'#17、#06、#05',true,false,true],
    ['给十香加油后','#07',false,'',false,true,true],
    ['加油后汇合','#10 等 2 个存档',true,'#10、#11\n当前存档 #11',true,false,true],
    ['折纸 · 教学楼后','#14 等 2 个存档',false,'#14、#13',true,false,true]
  ]);
  assert(rows[0][7],'inference dot stays beside the title');
}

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
  // KOTORI1 requires the real day01 gate 0x8100[29] as well as its menu state.
  assert.deepEqual(await evidence('1st/day01_mp2',{15:2},[5]),[]);
  assert.deepEqual(await evidence('1st/day01_mp2',{15:2},[5,29]),[
    ['1st/day01_mp1#0','1st/day01_KOTORI1'],['1st/day01_KOTORI1#0','还是不能不管她']
  ]);
  // 6/26 constraint deduction: Prm[2]=3 + 0x8100[8,16] has one legal path.
  assert.deepEqual(await evidence('1st/day02_01a',
    {2:3,3:0,4:0,5:0,6:0,8:0,9:1,10:2},[8,16]),[
    ['1st/day01_mp1#0','1st/day01_TOUKA1'],
    ['1st/day01_TOUKA1#0','那就去面包店吧'],
    ['1st/day01_mp2#0','1st/day01_TOUKA2'],
    ['1st/day01_TOUKA2#0','十香会被香气吸引，前往餐饮店']
  ]);
  assert.deepEqual(await evidence('1st/day02_01a',
    {2:3,3:0,4:0,5:0,6:0,8:0,9:1,10:2},[16]),[]);
  // Equal scores from different 6/26 routes stay unguessed except the
  // afternoon map both legal paths necessarily share.
  const ambiguous=await page.evaluate(()=>{
    const flags_8100=Array.from({length:513},(_,i)=>Number(i===8));
    const row={script:'1st/day02_01a',nodeId:'1st/day02_01a#0',
      prm:{2:0,3:0,4:1,5:0,6:0,8:0,9:3,10:2},flags_8100,
      flags_8200:Array(636).fill(1)};
    const incomplete=inferChoices(row);
    const result=inferChoices({...row,prm:{...row.prm,11:0,12:0}});
    return {keys:[...result.keys()],unknown:incomplete.inference.paths,
      unknownKeys:[...incomplete.keys()],
      paths:result.inference?.paths,amb:[...(result.ambiguity?.keys()||[])]}
  });
  assert.deepEqual(ambiguous.keys,['1st/day01_mp2#0:1']);
  assert.equal(ambiguous.paths,2);
  // Missing location fields also admit 75 orders of prior side visits,
  // but never turn an optional side visit into selected evidence.
  assert.equal(ambiguous.unknown,150);
  assert.deepEqual(ambiguous.unknownKeys,ambiguous.keys);
  assert(ambiguous.amb.includes('1st/day01_mp1#0'));
  assert(ambiguous.amb.includes('1st/day01_YOSHINO2#0'));
  const returnToMap=await page.evaluate(()=>{
    const row={script:'1st/day01_mp1',nodeId:'1st/day01_mp1#0',
      flags_8100:Array.from({length:513},(_,i)=>Number([8,10,11,27].includes(i))),
      prm:{...Object.fromEntries(data.transitionDag.prmFields.map(i=>[i,0])),10:1,11:13,12:1,24:2}};
    const result=inferChoices(row);
    row.flags_8100[15]=1;row.prm[24]=3;
    return [result.inference.paths,[...result.keys()].sort(),inferChoices(row).inference.paths]
  });
  assert.deepEqual(returnToMap,[1,[4,6].map(i=>'1st/day01_mp1#0:'+i),0]);
  // Identical local scores on either side of the zero-point Touka answer.
  // Only the later Mes proves B. Shared history cannot move this boundary.
  const stops=await page.evaluate(()=>{
    const row={script:'1st/day02_TOUKA2',nodeId:'1st/day02_TOUKA2#0',
      flags_8100:Array.from({length:513},(_,i)=>Number([2,16,18].includes(i))),
      prm:{...Object.fromEntries(data.transitionDag.prmFields.map(i=>[i,0])),2:3,9:1,10:2,16:2}};
    return ['0x1e8','0x95b'].map((lineOffset,i)=>[...inferChoices({...row,lineOffset,
      flags_8200:Array(636).fill(1-i)}).keys()])
  });
  assert.equal(stops[0].length,8);
  assert(stops[0].includes('1st/day02_ORIGAMI1#0:1'));
  assert(stops[0].includes('1st/day02_mp2#0:0'));
  assert(!stops[0].some(k=>k.startsWith('1st/day02_TOUKA2#0:')));
  assert.deepEqual(stops[1],[...stops[0],'1st/day02_TOUKA2#0:1']);
  const route=await page.evaluate(()=>{
    const unique=new Map(['1st/day01_mp1#0:1','1st/day01_TOUKA1#0:1',
      '1st/day01_mp2#0:0','1st/day01_TOUKA2#0:0'].map(k=>[k,'test']));
    const focus=derivedRouteFocus(unique);
    const edges=[...focus.edges].map(e=>[e.a.title,e.a.sub,e.b.title,e.b.sub]);
    const cards=[...focus.cards].map(p=>p.title+'|'+p.sub).sort();
    const partial=derivedRouteFocus(new Map([['1st/day01_mp2#0:1','test']]));
    const lit=[...partial.edges].map(e=>e.a.title+' -> '+e.b.title);
    return {active:focus.active,edges,cards,lit};
  });
  assert.equal(route.active,true);
  assert.deepEqual(route.edges,[
    ['6/26 · 地图 1 · 选择地点','','十香','校门口'],
    ['十香','校门口','6/26 · 地图 2 · 选择地点',''],
    ['6/26 · 地图 2 · 选择地点','','十香','住宅街'],
    ['十香','住宅街','6/26 · 地图 2 后的共通剧情','']
  ]);
  // No flags were supplied in this fixture. All sibling cards are present,
  // including the four whose round locks are checked separately below.
  assert.deepEqual(route.cards,['折纸|教学楼后','折纸|校门口','四糸乃|五河家','四糸乃|走廊',
    '琴里|楼梯平台','琴里|走廊 / 楼梯平台','凛祢|教室','凛祢|车站前'].sort());
  assert.deepEqual(route.lit,[
    '6/26 · 地图 2 · 选择地点 -> 四糸乃',
    '四糸乃 -> 6/26 · 地图 2 后的共通剧情'
  ]);
  const commonBe=await page.evaluate(()=>{
    const card=plan.items.find(p=>p.title==='共通坏结局');
    const edge=plan.paths.find(e=>e.b===card);
    const n=lookup.get(map5),i=n.items.findIndex(v=>v.event.startsWith('1st/day04_'));
    const b=world.querySelector('.pick[data-node="'+map5+'"][data-option="'+i+'"]');
    return {sub:card.sub,kind:card.kind,ids:planNodeIds(card).length,
      source:edge?.a.ids,style:edge?.style,side:edge?.side,
      stroke:edge?.el.getAttribute('stroke'),dash:edge?.el.getAttribute('stroke-dasharray'),
      tag:b.querySelector('.effect')?.textContent,danger:b.classList.contains('danger'),
      title:b.title};
  });
  assert.equal(commonBe.sub,'Memory 159');
  assert.equal(commonBe.kind,'tiny bad');
  assert.equal(commonBe.ids,0);
  assert.deepEqual(commonBe.source,['1st/day05_mp2#0']);
  assert.equal(commonBe.style,'be');
  assert.equal(commonBe.side,true);
  assert.equal(commonBe.stroke,'#b5443e');
  assert.equal(commonBe.dash,'5 4');
  assert.equal(commonBe.tag,'断线 / BE');
  assert.equal(commonBe.danger,true);
  assert.match(commonBe.title,/非入线事件：选择后无法进入个人线，将触发共通坏结局（Memory 159）/);
  const endings=await page.evaluate(()=>({
    common:data.endingRules.common,
    options:data.endingRules.memory159Options,
    independent:Object.keys(data.endingRules.independent).length,
    pond:[0,1].map(i=>{
      const b=world.querySelector('.pick[data-node="1st/day04_TOUKA2#0"][data-option="'+i+'"]');
      return {tag:b.querySelector('.effect')?.textContent||'',cls:b.className,title:b.title};
    }),
    origami:(()=>{const b=world.querySelector('.pick[data-node="1st/day05_ORIGAMI2#0"][data-option="0"]');
      return {tag:b.querySelector('.effect').textContent,cls:b.className,title:b.title}})(),
    replay:(()=>{const n=lookup.get(map5),i=n.items.findIndex(v=>v.event==='1st/day04_TOUKA2');
      const b=world.querySelector('.mapbox .pick[data-node="'+map5+'"][data-option="'+i+'"]');
      return {cls:b.className,title:b.title}})(),
    companions:[...world.querySelectorAll('.pick[data-node="1st/day04_03#0"]')].map(b=>b.className),
    palette:(()=>{
      const style=b=>{const e=b?.querySelector('.effect'),l=b?.querySelector('.letter');
        return b&&{tag:e?.textContent||'',cls:b.className,effectCls:e?.className||'',
          bg:getComputedStyle(b).backgroundColor,effectBg:e&&getComputedStyle(e).backgroundColor,
          effectColor:e&&getComputedStyle(e).color,
          letterColor:l&&getComputedStyle(l).color,letterBg:l&&getComputedStyle(l).backgroundColor}};
      const card=world.querySelector('.mapbox');
      const head=card?.querySelector('.in-head');
      const word=world.querySelector('.mapbox .word');
      const lines=node=>{const range=document.createRange();range.selectNodeContents(node);
        let count=0,last=-Infinity;
        for(const r of [...range.getClientRects()].filter(r=>r.width>0&&r.height>0).sort((a,b)=>a.top-b.top))
          if(r.top-last>2){count++;last=r.top}
        return count};
      const longPick=world.querySelector('.pick[data-node="1st/day04_TOUKA1#0"][data-option="2"]');
      const longCard=longPick?.closest('.inlinebox');
      const longWord=longPick?.querySelector('.word'), longEffect=longPick?.querySelector('.effect');
      const mapWord=world.querySelector('.mapbox .pick[data-node="1st/day04_mp1#0"][data-option="2"] .word');
      const chipWidths=[...world.querySelectorAll('.mapbox .chips')].map(c=>
        new Set([...c.querySelectorAll('.pick')].map(p=>Math.round(p.getBoundingClientRect().width))).size);
      const gridCols=id=>{const c=world.querySelector('.mapbox .pick[data-node="'+id+'"]')?.closest('.mapbox')?.querySelector('.chips');
        return c?getComputedStyle(c).gridTemplateColumns.split(' ').length:0};
      const badgeCentered=(()=>{if(!longPick||!longEffect)return null;
        const p=longPick.getBoundingClientRect(),e=longEffect.getBoundingClientRect();
        return Math.abs((p.top+p.bottom)/2-(e.top+e.bottom)/2)})();
      const rowWidths=(()=>{if(!longCard)return[];const mid=longCard.offsetTop+longCard.offsetHeight/2;
        return [...world.querySelectorAll('.inlinebox')].filter(b=>b.querySelector('.responses > .pick')
          &&/role|special/.test(b.className)&&Math.abs(b.offsetTop+b.offsetHeight/2-mid)<36)
          .map(b=>parseFloat(b.style.width))})();
      return {
        neg:style(world.querySelector('.pick[data-node="1st/day01_TOUKA1#0"][data-option="0"]')),
        zero:style(world.querySelector('.pick[data-node="1st/day01_ORIGAMI1#0"][data-option="2"]')),
        side:style(world.querySelector('.mapbox .pick[data-node="1st/day01_mp2#0"][data-option="4"]')),
        mapCard:card&&{bg:getComputedStyle(card).backgroundColor,border:getComputedStyle(card).borderColor,
          headBg:head&&getComputedStyle(head).backgroundColor,headColor:head&&getComputedStyle(head).color},
        defaultWire:plan.paths.filter(e=>!e.who&&e.style!=='be').every(e=>e.el.getAttribute('stroke')==='#a8a29e'),
        wordWS:word&&getComputedStyle(word).whiteSpace,
        mapDisplay:getComputedStyle(world.querySelector('.mapbox .chips')).display,
        chipWidths,
        cols11:gridCols('1st/day02_mp1#0'),
        cols10:gridCols('1st/day01_mp2#0'),
        mapPlaceLine:mapWord&&lines(mapWord),
        dotKeep:world.querySelectorAll('.mapbox .keep-before-dot').length,
        longLines:longWord&&lines(longWord),
        longWidth:longCard&&parseFloat(longCard.style.width),
        longCls:longPick?.className||'',
        longBadgeCentered:badgeCentered,
        rowWidths,
        longEffect:longEffect&&{ws:getComputedStyle(longEffect).whiteSpace,shrink:getComputedStyle(longEffect).flexShrink},
        normalized:[0,1,2].map(i=>world.querySelector('.pick[data-node="1st/day04_TOUKA1#0"][data-option="'+i+'"] .word')?.textContent),
        rawFullWidth:data.nodes.find(n=>n.id==='1st/day04_TOUKA1#0').items.every(v=>v.text.includes('\u3000')),
        scene:(()=>{const box=[...world.querySelectorAll('.inlinebox.scene-card')].find(b=>b.textContent.includes('地图 2 后的共通剧情'));
          if(!box)return null;const h=box.querySelector('.in-head'),b=box.getBoundingClientRect(),r=h.getBoundingClientRect();
          return {top:r.top-b.top,bottom:b.bottom-r.bottom,radius:getComputedStyle(h).borderRadius}})()
      }
    })()
  }));
  assert.equal(endings.common.script,'1st/day05_02');
  assert.equal(endings.common.label,'>BAD-ENDルート');
  assert.deepEqual(endings.options,{'1st/day05_mp2#0':[0,1,5,6,11]});
  assert.equal(endings.independent,14);
  assert.deepEqual(endings.pond.map(b=>b.tag),['','']);
  assert(endings.pond.every(b=>!b.cls.includes('danger')&&/Memory 159/.test(b.title)));
  assert.equal(endings.origami.tag,'独立 BE');
  assert.match(endings.origami.cls,/independent-be/);
  assert.match(endings.origami.title,/1st\/day05_ORIGAMI2.*day05_折紙02.*不进入 Memory 159/);
  assert.match(endings.replay.cls,/to-memory159/);
  assert.match(endings.replay.title,/非入线事件：选择后无法进入个人线，将触发共通坏结局（Memory 159）/);
  assert(endings.companions.every(c=>!c.includes('danger')));
  assert.equal(endings.palette.neg.tag,'-1 分');
  assert.equal(endings.palette.neg.cls.includes('danger'),false);
  assert.match(endings.palette.neg.effectCls,/negative/);
  assert.equal(endings.palette.neg.effectBg,'rgb(254, 242, 242)');
  assert.equal(endings.palette.neg.effectColor,'rgb(185, 28, 28)');
  assert.equal(endings.palette.neg.letterColor,'rgb(71, 85, 105)');
  assert.equal(endings.palette.zero.tag,'0 分');
  assert.match(endings.palette.zero.effectCls,/zero/);
  assert.equal(endings.palette.zero.effectBg,'rgb(241, 245, 249)');
  assert.equal(endings.palette.zero.effectColor,'rgb(100, 116, 139)');
  assert.equal(endings.palette.side.tag,'支线');
  assert.match(endings.palette.side.effectCls,/side/);
  assert.equal(endings.palette.side.effectBg,'rgb(241, 245, 249)');
  assert.equal(endings.palette.side.effectColor,'rgb(71, 85, 105)');
  assert.equal(endings.palette.mapCard.bg,'rgb(251, 250, 247)');
  assert.equal(endings.palette.mapCard.border,'rgb(214, 211, 203)');
  assert.equal(endings.palette.mapCard.headBg,'rgb(243, 242, 238)');
  assert.equal(endings.palette.mapCard.headColor,'rgb(47, 46, 42)');
  assert.equal(endings.palette.defaultWire,true);
  assert.equal(endings.palette.wordWS,'nowrap');
  assert.equal(endings.palette.mapDisplay,'grid');
  assert(endings.palette.chipWidths.every(n=>n===1));
  assert.equal(endings.palette.cols11,6);
  assert.equal(endings.palette.cols10,5);
  assert.equal(endings.palette.mapPlaceLine,1);
  assert((await page.locator('.mapbox .keep-before-dot').count())>0);
  assert(endings.palette.longLines>=2&&endings.palette.longLines<=3);
  assert.equal(endings.palette.longWidth,250);
  assert.equal(endings.palette.rowWidths.every(w=>w===endings.palette.longWidth),true);
  assert.doesNotMatch(endings.palette.longCls,/long-option/);
  assert(endings.palette.longBadgeCentered<3);
  assert.deepEqual(endings.palette.longEffect,{ws:'nowrap',shrink:'0'});
  assert.deepEqual(endings.palette.normalized,[
    '３Ｄ超大作！ 科幻冒险电影！','绝对催人泪下！ 纯情派爱情电影！','在黑暗中悄然接近！ 夏天必看的恐怖电影！'
  ]);
  assert.equal(endings.palette.rawFullWidth,true);
  assert(Math.abs(endings.palette.scene.top-endings.palette.scene.bottom)<0.5);
  assert.equal(endings.palette.scene.radius,'13px');
  const locks=await page.evaluate(()=>{
    const mk=bits=>roundLocksFromRow({flags_8100:Array.from({length:164},(_,i)=>Number(bits.includes(i)))});
    const reason=(bits,id,i)=>roundLockReason(lookup.get(id),i,mk(bits));
    return {
      first:[reason([8,16],'1st/day01_mp1#0',2),reason([8,16],'1st/day01_mp1#0',8)],
      second:[reason([8,16,29],'1st/day01_mp1#0',2),reason([8,16,29],'1st/day01_mp1#0',8)],
      third:[reason([8,16,28,29],'1st/day01_mp1#0',2),reason([8,16,28,29],'1st/day01_mp1#0',8)],
      day403:[reason([8,16],'1st/day04_03#0',2),reason([8,16],'1st/day04_03#0',0)]
    }
  });
  assert.deepEqual(locks.first,['首轮尚未开放','五人 FLAG END 后重开']);
  assert.deepEqual(locks.second,['','五人 FLAG END 后重开']);
  assert.deepEqual(locks.third,['','']);
  assert.deepEqual(locks.day403,['首轮尚未开放','']);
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
  assert.equal(await page.locator('#undo,#patchAdvanced').count(),0);
  assert.equal(await page.locator('#trialBase option[value=""]').innerText(),'空白存档');
  assert.equal(await page.innerText('#restart'),'清空本轮');
  assert(await page.isVisible('#openPatch'));
  assert.equal(await page.locator('.inferred,.inferred-tag,.inferred-dot,.picked').count(),0);
  assert.equal(await page.locator('.toc-actions button').count(),2);
  assert(await page.evaluate(()=>{
    const q=$('query').getBoundingClientRect(), a=document.querySelector('.toc-actions').getBoundingClientRect();
    return a.top-q.bottom>=4
  }));
  assert.equal(await page.locator('#toc .toc-slot,#toc .toc-base').count(),0);
  assert.equal(await page.locator('#filter').isHidden(),true);
  assert((await page.locator('#toc button[data-depth="1"]').count())>0);
  assert((await page.locator('#toc button[data-depth="2"]').count())>0);
  await page.click('#tocCollapse');
  assert.equal(await page.locator('#toc details[open]').count(),0);
  await page.evaluate(()=>renderList());
  assert.equal(await page.locator('#toc details[open]').count(),0);
  await page.click('#tocExpand');
  assert.equal(await page.locator('#toc details:not([open])').count(),0);
  await page.evaluate(()=>{tocAllMode='auto';renderList()});
  await page.selectOption('#trialBase','2');
  assert.equal(await page.innerText('#restart'),'复原到基线');
  const baseRun=await page.evaluate(()=>runSnapshot());
  await page.click('#overview');
  assert.equal(await page.locator('#overviewWorld .trial-origin').count(),1);
  assert.equal(await page.locator('#overviewWorld .save-position').count(),0);
  await page.keyboard.press('Escape');
  assert.deepEqual(await page.evaluate(()=>runSnapshot()),baseRun);
  const state=()=>page.evaluate(()=>[firstState().points['十香'],firstState().points['折纸'],firstState().complete]);
  const choice=page.locator('.trial-origin .pick').first();
  assert.deepEqual(await state(),[3,0,2]);
  assert.equal(await page.locator('#toc .toc-slot,#toc .toc-base').count(),0);
  assert((await page.locator('#toc .toc-choice').count())>0);
  assert.equal(await place.isDisabled(),false);
  assert.equal(await old.isEnabled(),true);
  assert.equal(await page.locator('[data-node="1st/day02_TOUKA1#0"]:disabled').count(),0);
  // A first-round save baseline greys second-playthrough routes even above
  // the baseline (Kurumi/Kotori/Rinne), while valid above-baseline nodes stay clickable.
  const locked=page.locator('.pick[data-node="1st/day02_mp1#0"][data-option="0"]').first();
  assert.match(await locked.getAttribute('class'),/conflict/);
  assert.match(await locked.getAttribute('title'),/首轮尚未开放/);
  assert.equal(await page.locator('[data-node="1st/day02_mp1#0"][data-option="1"]').first().evaluate(b=>b.classList.contains('conflict')),false);
  assert.equal(await page.locator('#possible .score').count(),6);
  assert(await page.evaluate(()=>{
    const mid=e=>e.offsetTop+e.offsetHeight/2;
    return [...$('possible').children].every(b=>Math.abs(mid(b)-mid(document.querySelector('.trial-controls>b')))<2)
  }));
  await choice.click();
  assert.deepEqual(await state(),[3,1,3]);
  assert.deepEqual(await page.evaluate(()=>runSnapshot().choices),[['1st/day02_ORIGAMI1#0',0]]);
  assert((await page.locator('#toc .toc-choice').allInnerTexts()).includes('已选'));
  await page.click('#restart');
  assert.deepEqual(await state(),[3,0,2]);
  assert.equal(await page.inputValue('#trialBase'),'2');
  assert.equal(await page.isDisabled('#restart'),true);
  await choice.click();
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
  await page.selectOption('#trialBase','');
  assert.equal(await page.innerText('#restart'),'清空本轮');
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
    const past=[beforeBase(question),baseHistory(question),firstState().complete,firstState().points['折纸']];
    setBase(1,null);
    const event=id2('502_01_02');
    start(event,{259:1});
    const plus=lookup.get(event).items.findIndex(v=>v.points===1);
    answers.set(event,plus);
    const second=[beforeBase(secondMaps[0]),beforeBase(event),baseHistory(secondMaps[0]),baseHistory(event),secondState().points['折纸']];
    answers.delete(event);
    start(id2('601_14_01'),{258:4,266:3});
    answers.set(id2('601_14_01'),0);
    const personal=secondState().endings['十香'].total;
    answers.delete(id2('601_14_01'));setBase(2,null);
    const endings=[];
    for(const [a,b] of [[0,2],[1,2],[1,3]]){
      start(id3('904_02_01'),{522:a,523:b});
      answers.set(id3('904_02_01'),1);
      endings.push([...thirdState().goals])
    }
    answers.delete(id3('904_02_01'));setBase(3,null);
    const scoreRow={script:'1st/day02_01a',nodeId:'1st/day02_01a#0',slot:4,saved_at:'2026-01-01',
      prm:{2:3,3:0,4:0,5:0,6:0,7:0,8:0,9:1,10:2},
      flags_8100:Array.from({length:513},(_,i)=>Number(i===8||i===16))};
    setBase(1,baseSnapshot(scoreRow,1));
    const initial=firstState().points['十香'];
    answers.set('1st/day01_TOUKA1#0',0);
    const menuChanged=firstState().points['十香'];
    answers.clear();
    answers.set('1st/day01_mp1#0',0);
    const mapChanged=firstState().points['十香'];
    answers.set('1st/day01_YOSHINO1#0',0);
    const mapAndMenu=[firstState().points['十香'],firstState().points['四糸乃']];
    answers.clear();
    answers.set('1st/day01_TOUKA1#0',1);
    const sameChoice=firstState().points['十香'];
    answers.clear();
    answers.set('1st/day01_TOUKA1#0',0);
    const blockedHistory=[synthBaseHistoryChanges().length,synthTrialDecisions().length];
    answers.clear();
    answers.set('1st/day01_TOUKA1#0',1);
    const sameHistory=[synthBaseHistoryChanges().length,synthTrialDecisions().length];
    answers.clear();setBase(1,null);
    const scores={initial,menuChanged,mapChanged,mapAndMenu,sameChoice};
    return {past,second,personal,endings,scores,blockedHistory,sameHistory}
  });
  assert.deepEqual(checks,{past:[false,true,3,1],second:[false,false,true,false,2],personal:4,
    endings:[['凛绪与凛祢'],['或守结局'],['鞠奈结局']],
    scores:{initial:3,menuChanged:0,mapChanged:1,mapAndMenu:[1,2],sameChoice:3},
    blockedHistory:[1,0],sameHistory:[0,0]});
  // Auto-Rebase path builder: a changed historical choice is replayed from the
  // initial state, keeping inferred history + the override and dropping any
  // inferred decision left on a dead branch. No server is needed for this part.
  const rebase=await page.evaluate(()=>{
    const flags=Array.from({length:164},(_,i)=>Number(i===8||i===16));
    const row={script:'1st/day02_01a',nodeId:'1st/day02_01a#0',slot:4,saved_at:'2026-01-01',
      // The cheer selector is written only after this menu.
      prm:{2:3,3:0,4:0,5:0,6:0,7:0,8:0,9:1,10:2,16:0},flags_8100:flags};
    setBase(1,baseSnapshot(row,1));
    const known=baseStates[1].known;
    answers.clear();answers.set('1st/day01_TOUKA1#0',0);
    const menuPath=synthRebaseDecisions();
    const menuChanges=synthBaseHistoryChanges().length;
    answers.clear();answers.set('1st/day01_mp2#0',7);
    const mapPath=synthRebaseDecisions();
    answers.clear();setBase(1,null);
    const ids=p=>p.map(d=>d.node_id);
    return {knownMp2:known.get('1st/day01_mp2#0'),knownTouka2:known.get('1st/day01_TOUKA2#0'),
      menuChanges,menuPrologue:ids(menuPath).slice(0,2),
      menuHasOverride:menuPath.some(d=>d.node_id==='1st/day01_TOUKA1#0'&&d.option_index===0),
      menuKeepsDownstream:ids(menuPath).includes('1st/day01_TOUKA2#0'),
      mapPrologue:ids(mapPath).slice(0,2),
      mapHasOverride:mapPath.some(d=>d.node_id==='1st/day01_mp2#0'&&d.option_index===7),
      mapDropsDead:!ids(mapPath).includes('1st/day01_TOUKA2#0')};
  });
  assert.equal(rebase.knownMp2,0);
  assert.equal(rebase.knownTouka2,0);
  assert.equal(rebase.menuChanges,1);
  assert.deepEqual(rebase.menuPrologue,['1st/start01#0','1st/start02#0']);
  assert.deepEqual(rebase.mapPrologue,['1st/start01#0','1st/start02#0']);
  assert.equal(rebase.menuHasOverride,true);
  assert.equal(rebase.menuKeepsDownstream,true);
  assert.equal(rebase.mapHasOverride,true);
  assert.equal(rebase.mapDropsDead,true);
  // Round-lock graying is node-level: the common Rinne cheer scene stays
  // reachable in a first playthrough; only real route nodes/places are locked.
  const gray=await page.evaluate(()=>{
    const byNode=id=>plan.items.filter(p=>planNodeIds(p).includes(id));
    const cheer=byNode('1st/day02_RINNE0#scene')[0];
    const rinne=byNode('1st/day01_RINNE2#0')[0];
    const flags=(a,b)=>{const f=[];f[28]=a;f[29]=b;return f};
    return {cheer:cardRoundLock(cheer,flags(0,0)),
      rinne1:cardRoundLock(rinne,flags(0,0)),rinne2:cardRoundLock(rinne,flags(1,0)),
      gatesCheer:'1st/day02_RINNE0#scene' in (data.roundGates||{}),
      gatesRinne:data.roundGates['1st/day01_RINNE2#0']};
  });
  assert.equal(gray.cheer,'');
  assert.equal(gray.gatesCheer,false);
  assert(gray.rinne1!=='');
  assert.equal(gray.rinne2,'');
  assert.deepEqual(gray.gatesRinne,[28]);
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
  assert.doesNotMatch(await page.locator('#overviewWorld').innerText(),/教学楼后|给折纸加油后/);
  await page.keyboard.press('Escape');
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
  assert(await page.isChecked('#spoiler'));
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

async function checkThresholds(page){
  const result=await page.evaluate(()=>{
    const row={script:'1st/day04_mp1',prm:{2:0,3:0,4:0,5:0,6:7,10:4,28:0},
      flags_8100:Array(40).fill(0),checks:Object.fromEntries(firstCast.map((name,i)=>
        ['rank'+i,{name,rule:'Prm[2] >= 0',ok:i!==4}]))};
    row.flags_8100[29]=1;
    const ranks=()=>Object.values(displayChecks(row)).map(c=>c.ok);
    const kotori=ranks();
    row.flags_8100[23]=row.flags_8100[24]=row.flags_8100[26]=1;
    const saved=ranks();
    const old={script:'3rd/904_03_05',prm:{522:1,523:3},
      checks:{end0:{rule:'最终选 B 后，Prm[523] > 3',ok:false}}};
    const oldEnd=displayChecks(old).end0;
    const id=firstMap(1,1),map=lookup.get(id);
    sidePicks.add(id+':4');sidePicks.add(id+':5');
    const limit=[!!sideLimitReason(map,id+':6'),!!sideLimitReason(map,id+':4')];
    sidePicks.clear();
    const base=id2('606_11_50');
    const prm=Object.fromEntries(baseParams[2].map(i=>[i,0]));
    setBase(2,baseSnapshot({script:base.split('#')[0],nodeId:base,slot:1,
      saved_at:'2026-01-01',prm:{...prm,263:2}},2));
    const twins=[];
    for(const i of [0,1]){
      answers.set(base,0);answers.set(id2('606_13_50'),i);
      const last=i?id2('606_13_23'):id2('606_13_50',1);
      for(const j of [0,1]){
        answers.set(last,j);
        const run=secondState();
        twins.push([!!run.blocked['八舞'],run.endings['八舞'].result])
      }
      answers.delete(last)
    }
    answers.clear();setBase(2,null);
    return {kotori,saved,oldEnd:oldEnd.ok,untouched:!old.checks.end0.ok&&row.checks.rank4.ok===false,
      limit,twins,priority:secondRoute([2,2,0,0,0,0,0]),limits:endingMenus.map(a=>a[0].endingThreshold)}
  });
  assert.deepEqual(result,{kotori:[true,true,false,false,true],saved:[false,true,true,false,true],
    oldEnd:true,untouched:true,limit:[true,false],priority:0,limits:[3,3,2,3,3,2,3],
    twins:[[false,'好结局'],[false,'普通'],[false,'好结局'],[false,'普通']]})
}

async function checkUnlocks(page){
  const result=await page.evaluate(()=>{
    const flags=(...bits)=>Array.from({length:636},(_,i)=>Number(bits.includes(i)));
    const old={script:'1st/day02_mp2',flags_8200:flags(1,2,3,4,5,6),flags_8100:flags(29),
      prm:{10:2},checks:{rinne:{ok:false,flags_8100:[32,33]}}};
    const first=displayChecks(old).rinne;
    const next={...old,flags_8100:flags(28,29,32,33),prm:{10:3},checks:{rinne:{ok:true}}};
    const evening=['day03_01b','day03_RINNE1'].map(s=>grade(displayChecks({...next,script:'1st/'+s}).rinne));
    const maria=id2('608_11_21'),start=id2('001_00_00');
    const second={script:'2nd/001_00_00',nodeId:start,slot:1,saved_at:'2026-01-01',
      prm:Object.fromEntries(baseParams[2].map(i=>[i,0])),flags_8200:flags(257,258,259,260,262,263,265,274),
      flags_8100:flags(),checks:{maria:{ok:false}}};
    const missing=displayChecks(second).maria.prerequisite;
    const locks=[];
    for(const local of [0,1]){
      const row={...second,flags_8200:flags(257,258,259,260,262,263,264,265,277),flags_8100:local?flags(303):flags()};
      const base=baseSnapshot(row,2);
      setBase(2,base);
      locks.push([!!invalidChoice(maria,0),base.flags_8100[303],!!base.flags_8200,inferChoices(row).size])
    }
    answers.set(maria,1);
    const late=id2('609_12_21',3);
    const changeable=!invalidChoice(maria,0)&&!!invalidChoice(id2('608_16_21'),0)&&!!invalidChoice(late,0);
    answers.delete(maria);
    const chapters=[maria,id2('608_16_21'),late].map(nodeId=>{
      const row={...second,nodeId,script:nodeId.split('#')[0],lineOffset:0x2ce,flags_8100:flags(303)};
      setBase(2,baseSnapshot(row,2));
      return [data.roundGates[nodeId],!!secondState().blocked['十香'],displayChecks(row).maria.why]
    });
    setBase(2,null);
    const prev=round;round=2;
    const run=()=>{
      const state=firstState();
      return [!!invalidChoice(firstMap(2,1),9,state),!!invalidChoice(id1('day03_RINNE1'),1,state)]
    };
    answers.set(firstMap(1,1),1);
    const trial=[run()];
    answers.set(firstMap(1,1),8);answers.set(firstMap(2,1),9);
    for(const i of [8,0,6]){answers.set(firstMap(2,2),i);trial.push(run())}
    answers.clear();round=prev;
    return {pending:first.pending,why:first.prerequisite,evening,missing,locks,changeable,chapters,trial}
  });
  assert.equal(result.pending,'后续阶段');
  assert.match(result.why,/全局收集 5\/5/);
  assert.match(result.why,/全局已解锁，此档未开放/);
  assert.deepEqual(result.evening,['unmet','met']);
  assert.match(result.missing,/全局收集 7\/8，还缺夕弦/);
  assert.deepEqual(result.locks,[[true,0,false,0],[false,1,false,0]]);
  assert(result.changeable);
  assert.deepEqual(result.chapters,[[[303],false,'本轮已到达鞠亚线入口。'],
    [[303],true,'本轮已进入鞠亚线。'],[[303],true,'本轮已进入鞠亚线。']]);
  assert.deepEqual(result.trial,[[true,true],[false,true],[false,false],[false,false]])
}

async function checkSideNames(page){
  for(const [game,count,example,name] of [[2,32,'车站前 · 亚衣她们','美纪惠'],[3,8,'高台 · 殿町','真那']]){
    await page.locator('#games button').nth(game-1).click();
    const sides=await page.evaluate(()=>[...world.querySelectorAll('.mapbox .pick')].filter(b=>
      b.querySelector('.effect.side')).map(b=>{
      const item=lookup.get(b.dataset.node).items[b.dataset.option],word=b.querySelector('.word');
      return [word.textContent,item.text,word.scrollWidth<=word.clientWidth+1,b.getAttribute('aria-label')]
    }));
    assert.equal(sides.length,count);
    assert(sides.some(([text])=>text===example));
    for(const [text,raw,fits,aria] of sides){
      assert(!raw.includes(' · ')&&text.startsWith(raw+' · ')&&aria.includes(text),text);
      assert(fits,'map word overlaps badge '+text)
    }
    await page.fill('#query',name);
    assert(await page.locator('#toc .toc-title').count()>0);
    await page.check('#spoiler');
    assert.equal(await page.locator('#toc .toc-title').count(),0);
    assert.equal(await page.locator('.mapbox .pick[aria-label*="'+name+'"]').count(),0);
    await page.uncheck('#spoiler');await page.fill('#query','');
    await page.click('#overview');
    await page.locator('#overviewWorld .flowbox').filter({hasText:game===2?'八舞线':'鞠亚与凛祢'}).click();
    await page.waitForFunction(()=>!world.classList.contains('live-pan'));
    assert(await page.isHidden('#overviewDialog'));
    assert.equal(await page.evaluate(()=>plan.chosen.title),game===2?'八舞线':'鞠亚与凛祢')
  }
  await page.locator('#games button').first().click()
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

async function checkDayThree(page,records){
  for(const [width,height] of [[1920,1080],[1440,900]]){
    await page.setViewportSize({width,height});
    const report=await page.evaluate(async template=>{
      // VM prefix 8,2,1,1,1,1,6 in gate 3. No data is sent to a service.
      const row=(name,flags,prm={},extra={})=>({
        ...template,script:'1st/day03_'+name,nodeId:'1st/day03_'+name+'#0',
        prm:{...Object.fromEntries(Object.keys(data.params).map(i=>[i,0])),
          2:2,7:2,9:1,10:3,13:3,16:2,22:1,...prm},
        flags_8100:Array.from({length:513},(_,i)=>+flags.includes(i)),
        flags_8200:Array(636).fill(0),...extra
      });
      const errors=[];
      const expect=(ok,why)=>{if(!ok)errors.push(why)};
      const plain=[7,8,17,18,28,29,32,36], lunch='1st/day03_01c2#0';
      const map=row('mp1',plain);
      for(const bit of [0,1]){
        map.flags_8200[8]=bit;
        const proof=inferChoices(map);
        expect(proof.ambiguity.get(lunch)?.options===2&&!proof.has(lunch+':2'),'shared history')
      }
      const repeat=row('YOSHINO0',plain);
      applyLocations([repeat]);
      expect(inferChoices(repeat).inference.paths===2,'inspection orders');
      expect(positionOf(repeat.nodeId).el.querySelectorAll('.inferred').length===2,'inspection highlights');
      const terminal=row('01c2r',plain,{}, {nodeId:null,lineOffset:'0x5cd'});
      applyLocations([terminal]);
      expect(activeSave().nodeId===lunch&&!!positionOf(lunch).el.querySelector('.inferred.independent-be'),'lunch BE');
      expect(!plan.paths.some(e=>e.a===positionOf(lunch)&&e.routeFlow.classList.contains('on')),'BE outgoing');
      const rinne=row('RINNE1',[6,7,17,18,28,29,32,33],{2:0,8:6,9:6,10:2,13:4,22:0},{file_off:0x24e8});
      applyLocations([rinne]);
      expect(!!positionOf(rinne.nodeId).el.querySelector('.independent-be.inferred'),'Rinne BE');
      for(const [name,flags,prm,pc,bypass] of [
        ['ORIGAMI1',[...plain,2,34],{1:1},0x38c,0x632],
        ['TOUKA2',[2,7,17,18,28,29,32,34,36],{},0x979,0xe45]
      ]){
        const m=row(name,flags,prm,{file_off:pc}), first=m.nodeId, second=first.replace('#0','#1');
        const explicit={...m,file_off:undefined,nodeId:second};
        expect(inferEarlyChoices(explicit).stage===second,name+' ordinal');
        const jump={...m,file_off:bypass,nodeId:second};
        expect(dagPosition(jump).nodeId===first&&inferChoices(jump).has(first+':1'),name+' bypass');
        expect(dagPosition({...m,anchor:{kind:'SetChoice',offset:pc-11}}).nodeId===second,name+' live');
        expect(inferEarlyChoices({...m,file_off:pc-11}).stage===second,name+' SetChoice');
        applyLocations([m]);
        const proof=inferChoices(activeSave()),a=positionOf(first),b=positionOf(second);
        expect(activeSave().nodeId===second&&b.el.classList.contains('current-save'),name+' location');
        expect(proof.has(first+':0')&&!proof.has(second+':0')&&!proof.has(second+':1'),name+' evidence');
        expect(proof.has(lunch+':2'),name+' local evidence');
        const link=plan.paths.find(e=>e.a===a&&e.b===b);
        expect(link?.routeFlow.classList.contains('on')&&getComputedStyle(link.routeFlow).animationName==='route-flow',name+' flow');
        expect(!plan.paths.some(e=>e.a===b&&e.routeFlow.classList.contains('on')),name+' outgoing')
      }
      await document.fonts.ready;
      const cols=['.tocpanel','#stage','#saveStatus'].map(x=>document.querySelector(x).getBoundingClientRect());
      expect(cols[0].right<=cols[1].left&&cols[1].right<=cols[2].left&&cols[2].right<=innerWidth,'panels');
      for(const grid of world.querySelectorAll('.mapbox .chips')){
        const cells=[...grid.children];
        expect(cells.every(c=>Math.abs(c.offsetWidth-cells[0].offsetWidth)<=1&&c.scrollWidth<=c.clientWidth+1),'grid')
      }
      for(const edge of plan.paths){
        const {a,b,el,side}=edge;
        const start=el.getPointAtLength(0),end=el.getPointAtLength(el.getTotalLength());
        const dist=(p,k)=>side?Math.abs(Math.abs(p.x-k.x)-k.width/2):Math.abs(Math.abs(p.y-k.y)-k.height/2);
        expect(dist(start,a)<1&&dist(end,b)<1,'wire '+a.title+'->'+b.title)
      }
      const png=await statusPng(statusSnapshot().sheet),image=await createImageBitmap(png);
      const size=[image.width,image.height];image.close();
      return {errors,size,panels:cols.map(r=>Math.round(r.width)),wires:plan.paths.length}
    },records[0]);
    await page.evaluate(r=>applyLocations(r),records);
    assert.deepEqual(report.errors,[]);
    assert(report.size[0]>0&&report.size[1]>report.size[0]);
    console.log(width,height,report)
  }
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
    await checkSpoiler(page);
    await checkGuideNavigation(page,records);
    await checkDirectory(page,records);
    await checkEvidence(page,records);
    await checkHistory(page,records);
    await checkThresholds(page);
    await checkUnlocks(page);
    await checkSideNames(page);
    await checkStages(page);
    await checkDayThree(page,records);
    assert.equal(await page.locator('#detail,#inspect,#copyPanel,.tocpanel .trial,.bookmark').count(),0);
    await page.selectOption('#statusSlot','1');
    await selected(1);
    await note.fill('选项前');
    await page.click('#overview');
    await selected(1);
    assert.equal(await page.getAttribute('#overviewWorld .save-position','data-slot'),'1');
    await page.keyboard.press('Escape');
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
    assert(await page.isEnabled('#restart'));
    await page.click('#restart');
    assert.equal(await page.locator('#world .picked').count(),0);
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
