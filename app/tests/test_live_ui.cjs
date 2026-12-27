// Playwright regression for file://. Only the two browser feeds are mocked.
const assert=require('node:assert/strict');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'../..');
const frames=JSON.parse(execFileSync('python',['-B','-X','utf8','-c',String.raw`
import json
from app.tests.test_live_server import LiveTests
LiveTests.setUpClass()
t=LiveTests()
t.setUp()
frames=[t.monitor.poll()]
t.memory.values[0x50E04+12]=1
t.memory.banks[0x50DA4][1]=0
t.memory.banks[0x600FC][16]=1
frames.append(t.monitor.poll())
t.memory.block=t.index.story.blocks["1st/day02_mp2"]
t.memory.words[0x30008]=0x400A2
frames.append(t.monitor.poll())
print(json.dumps(frames))
`],{cwd:root,encoding:'utf8'}));

async function main(){
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    const errors=[],calls=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(6000);
    const saves=[1,2].map(slot=>({...frames[0],slot,file:'Game_00'+(slot-1)+'.dat',
      saved_at:'2026-01-01 11:00:0'+slot,chapter:'6 月 27 日',preview:'预览',confidence:'高',
      script:'1st/day02_01a',nodeId:'1st/day02_01a#0',mtime_ms:slot}));
    let payload={state:'disconnected'};
    await page.route('**/app/saves.js*',route=>route.fulfill({
      contentType:'application/javascript',body:'window.SAVES_DATA='+JSON.stringify(saves)
    }));
    await page.route('http://127.0.0.1:8765/live',async route=>{
      calls.push(Date.now());
      if(!payload)return route.abort();
      await route.fulfill({json:payload,headers:{'Access-Control-Allow-Origin':'*'}})
    });
    const open=()=>page.goto(pathToFileURL(path.join(root,'约战流程图.html')).href);
    await open();
    await page.waitForSelector('.current-save');
    const guide=page.locator('#guideScores .score');
    const origami=guide.nth(1);
    assert.equal(await guide.count(),6);
    assert.match(await guide.last().getAttribute('title'),/Prm\[7\].*事件计数.*不计入/);
    await origami.click();
    assert.equal(await page.inputValue('#actor'),'折纸');
    assert.equal(await origami.getAttribute('aria-pressed'),'true');
    await origami.click();
    assert.equal(await page.inputValue('#actor'),'');
    await page.selectOption('#statusSlot','1');
    assert.match(await origami.getAttribute('title'),/存档 #01/);
    await page.fill('#saveNote','只属于 #01');
    await page.check('#spoiler');
    const records=()=>page.evaluate(()=>[snapshot(),runSnapshot(),localStorage.getItem(key)]);
    const original=await records();
    assert.equal(calls.length,0);
    const follow=()=>page.selectOption('#statusSlot','live');
    await follow();
    await page.waitForFunction(()=>live.state==='disconnected');
    assert.equal(await page.inputValue('#saveNote'),'只属于 #01');
    payload=frames[0];
    await page.waitForSelector('.current-save .live-badge');
    assert.equal(await page.locator('#saveNote').count(),0);
    assert.equal(await page.locator('.current-save .pick.concealed').count(),2);
    assert.equal(await page.locator('#statusBody .stat-debug .stat-line').count(),59);
    assert.equal(await page.locator('#statusBody [data-check]').count(),21);
    await page.click('[data-check="date1"]');
    const at=await page.evaluate(()=>[current,dx,dy,zoom]);
    payload={...frames[1],code_off:frames[1].code_off+1};
    await page.waitForFunction(()=>live.row.prm[3]===1);
    assert.equal(await page.locator('.score-tile b').nth(1).innerText(),'1');
    assert.equal(await origami.locator('b').innerText(),'1');
    assert.match(await origami.getAttribute('title'),/实时/);
    assert.equal(await page.locator('[data-check="date1"]').getAttribute('aria-expanded'),'true');
    assert.equal(await page.locator('.current-save .pick.concealed').count(),1);
    assert.equal(await page.locator('.current-save .pick.inferred').count(),0);
    assert.match(await page.locator('#statusBody .flag-bits .on').allTextContents().then(a=>a.join(' ')),/#128 = 1/);
    assert.doesNotMatch(await page.locator('#statusBody').innerText(),/#8 = 1|NaN|undefined/);
    assert.deepEqual(await page.evaluate(()=>[current,dx,dy,zoom]),at);
    assert.match(await page.evaluate(()=>statusSnapshot().name),/实时状态/);
    payload={state:'idle',last_valid:frames[1]};
    await page.waitForFunction(()=>live.state==='idle');
    assert.match(await page.innerText('#liveNotice'),/读档过渡中/);
    assert.equal(await page.locator('.current-save .live-badge').count(),1);
    payload=frames[2];
    await page.waitForFunction(()=>current==='1st/day02_mp2#0');
    assert.equal(await page.locator('.current-save.mapbox').count(),1);
    assert.deepEqual(await records(),original);
    saves[1].mtime_ms++;
    await page.evaluate(()=>refreshLocations());
    assert.equal(await page.evaluate(()=>current),'1st/day02_mp2#0');
    await page.click('[href="#trial"]');
    await page.waitForSelector('#trialPanel');
    assert.equal(await page.locator('.live-badge').count(),0);
    const paused=calls.length;
    await page.waitForTimeout(600);
    assert.equal(calls.length,paused);
    await page.click('[href="#guide"]');
    await page.waitForSelector('.current-save.mapbox');
    payload=null;
    await page.waitForFunction(()=>live.state==='disconnected');
    assert.equal(await page.locator('.save-position').getAttribute('data-slot'),'1');
    assert.equal(await origami.locator('b').innerText(),String(saves[0].prm[3]));
    assert.equal(await page.inputValue('#saveNote'),'只属于 #01');
    assert.deepEqual(await records(),original);
    await page.selectOption('#statusSlot','2');
    assert.equal(await page.evaluate(()=>live.enabled),false);
    assert.equal(await page.inputValue('#saveNote'),'');
    // No save files are needed to start following, even during a load.
    saves.length=0;
    await page.evaluate(()=>refreshLocations());
    payload={state:'idle',last_valid:frames[1]};
    await follow();
    await page.waitForSelector('.current-save .live-badge');
    assert.equal(await page.locator('.score-tile b').nth(1).innerText(),'1');
    assert.match(await page.innerText('#liveNotice'),/保留上次位置/);
    payload={state:'idle',last_valid:null};
    await page.waitForTimeout(400);
    assert.equal(await page.locator('.current-save').count(),1);
    payload={state:'disconnected'};
    await page.waitForFunction(()=>live.state==='disconnected');
    assert.equal(await page.locator('.current-save').count(),0);
    assert.equal(await guide.count(),0);
    assert(await page.isDisabled('#saveStatusImage'));
    await page.selectOption('#statusSlot','');
    assert.equal(await page.evaluate(()=>live.enabled),false);
    // Cold start with an empty feed must leave browsing and blank trials usable.
    await page.reload();
    await page.waitForFunction(()=>lastSnapshot&&exportedPositions.length===0);
    assert.match(await page.innerText('#statusBody'),/暂无存档/);
    assert.equal(await guide.count(),0);
    assert(await page.isDisabled('#printStatus'));
    await page.click('#saveList');
    assert.match(await page.innerText('#saveSummary'),/暂无普通存档/);
    await page.keyboard.press('Escape');
    await page.click('[href="#trial"]');
    await page.waitForSelector('#trialPanel');
    assert.equal(await page.innerText('#trialBase option:checked'),'空白存档');
    assert.equal(await page.locator('#possible .score').count(),6);
    assert(await page.locator('#world .chosen .pick').first().isEnabled());
    assert.deepEqual(errors,[]);
    console.log('Live, idle, resume, fallback, saved records and trial isolation passed.');
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1});
