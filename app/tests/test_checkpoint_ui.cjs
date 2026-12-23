// Playwright regression for auto-checkpoint UI overlays with a mocked service.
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
print(json.dumps([t.monitor.poll()]))
`],{cwd:root,encoding:'utf8'}));

const entry=(id,savedAt,scores,source='auto')=>({
  id,file:id+'.dat',target_id:'1st/day02_ORIGAMI1#0',node_id:'1st/day02_ORIGAMI1#0',
  work:'1st',type:'choice',source,script:'1st/day02_ORIGAMI1',code_off:0x686-0x3c,
  saved_at:savedAt,captured_at:savedAt.replace(' ','T'),preview:'≪选项≫\n一起收拾东西如何？\n一起偷懒回去如何？',
  prm:{2:scores[0],3:scores[1],4:scores[2],5:scores[3],6:scores[4],7:scores[5]},
  flags_8100:Array(756).fill(0),state_hash:'hash-'+id
});

async function main(){
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    const errors=[],liveCalls=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(6000);
    let status={ok:true,available:true,ready:true,calibrated:true,auto_enabled:false,
      transfer_slot:17,transfer_slot_path:'C:\\Users\\Player\\Documents\\Idea Factory\\DATE A LIVE  RIO-REINCARNATION\\Game_016.dat',
      map_mode:'auto',map_fallback_targets:[],restore_cooldown_remaining:0,
      last_status:'ready',last_skip_reason:'',count:0,checkpoints:[],error:null};
    let payload={state:'disconnected'};
    const posts=[];
    await page.route('http://127.0.0.1:8765/live',async route=>{
      liveCalls.push(Date.now());
      if(!payload)return route.abort();
      await route.fulfill({json:payload,headers:{'Access-Control-Allow-Origin':'*'}})
    });
    await page.route('http://127.0.0.1:8765/checkpoints',async route=>{
      await route.fulfill({json:status,headers:{'Access-Control-Allow-Origin':'*'}})
    });
    await page.route('http://127.0.0.1:8765/checkpoint/**',async route=>{
      const req=route.request(),url=new URL(req.url()),headers={
        'Access-Control-Allow-Origin':'*','Access-Control-Allow-Methods':'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers':'Content-Type'
      };
      if(req.method()==='OPTIONS')return route.fulfill({status:204,headers});
      const body=req.postDataJSON()||{};
      posts.push([url.pathname,body]);
      if(url.pathname.endsWith('/toggle')){
        status={...status,auto_enabled:!!body.enabled};
        return route.fulfill({json:status,headers})
      }
      if(url.pathname.endsWith('/manual')){
        const cp=entry('manual_capture','2026-12-23 11:00:00',[5,1,0,0,0,0],'manual');
        status={...status,count:status.checkpoints.length+1,checkpoints:[cp,...status.checkpoints]};
        return route.fulfill({json:status,headers})
      }
      if(url.pathname.endsWith('/restore')){
        return route.fulfill({json:{...status,ok:true,backed_up:true,slot:17,
          message:'已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）'},headers})
      }
      return route.fulfill({status:404,json:{ok:false,error:'no'},headers})
    });
    await page.goto(pathToFileURL(path.join(root,'约战流程图.html')).href);
    await page.waitForSelector('.current-save');
    assert.equal(posts.length,0);
    assert.equal(await page.locator('#checkpointBar').isHidden(),true);
    // Uncalibrated status shows a hint and disables toggle/manual.
    status={...status,ready:false,calibrated:false,error:'尚未完成坐标校准，请先运行 calibrate_checkpoint.py 记录 Save / #017 / “是”的位置。'};
    payload=frames[0];
    await page.selectOption('#statusSlot','live');
    await page.waitForSelector('.current-save .live-badge');
    await page.waitForSelector('#checkpointBar:not([hidden])');
    await page.waitForFunction(()=>!checkpointState.calibrated);
    assert.match(await page.innerText('#checkpointCount'),/已归档 0/);
    assert.equal(await page.isChecked('#autoCheckpoint'),false);
    assert.equal(await page.isDisabled('#autoCheckpoint'),true);
    assert.equal(await page.isDisabled('#manualCheckpoint'),true);
    assert.match(await page.innerText('#checkpointNotice'),/校准/);

    // Existing checkpoint appears as a compact badge on the option card.
    status={...status,ready:true,calibrated:true,error:null,count:1,
      checkpoints:[entry('cp_a','2026-12-23 10:30:00',[3,1,0,0,0,2])]};
    await page.evaluate(()=>refreshCheckpoints(true));
    await page.waitForFunction(()=>checkpointState.calibrated&&!document.getElementById('manualCheckpoint').disabled);
    await page.waitForSelector('.in-head .cp-badge');
    assert.equal((await page.innerText('.in-head .cp-badge')).trim(),'◷ 1');
    assert.match(await page.innerText('#checkpointCount'),/已归档 1/);
    const before=await page.evaluate(()=>[current,snapshot(),runSnapshot()]);
    await page.click('.in-head .cp-badge');
    await page.waitForSelector('#checkpointDialog[open]');
    assert.match(await page.innerText('#checkpointDialog'),/2026-12-23 10:30:00/);
    assert.match(await page.innerText('#checkpointDialog'),/十香3 折纸1 四糸乃0 狂三0 琴里0 凛祢2/);
    assert.equal(await page.locator('#checkpointDialog .cp-restore').count(),1);
    assert.equal((await page.innerText('#checkpointDialog .cp-restore')).trim(),'写入 #017');
    assert.deepEqual(await page.evaluate(()=>[current,snapshot(),runSnapshot()]),before);
    await page.click('#checkpointDialog .cp-restore');
    await page.waitForFunction(()=>document.getElementById('notice').textContent.includes('已写入中转槽 #017'));
    assert.equal(await page.innerText('#notice'),'已写入中转槽 #017，切回游戏 Load 读取 #017 即可');
    assert.equal(await page.locator('#checkpointDialog').evaluate(d=>d.open),false);
    assert.deepEqual(posts.at(-1),['/checkpoint/restore',{id:'cp_a'}]);

    // Toggle auto-checkpoint and manual capture update status/counter/badge.
    await page.check('#autoCheckpoint');
    await page.waitForFunction(()=>checkpointState.auto===true);
    assert.deepEqual(posts.at(-1),['/checkpoint/toggle',{enabled:true}]);
    await page.click('#manualCheckpoint');
    await page.waitForFunction(()=>checkpointState.items.length===2);
    await page.waitForFunction(()=>document.querySelector('.in-head .cp-badge')?.textContent.trim()==='◷ 2');
    assert.deepEqual(posts.at(-1),['/checkpoint/manual',{}]);
    assert.match(await page.innerText('#checkpointCount'),/已归档 2/);
    await page.click('.in-head .cp-badge');
    await page.waitForSelector('#checkpointDialog[open]');
    assert.equal(await page.locator('#checkpointDialog .cp-row').count(),2);
    assert.match(await page.innerText('#checkpointDialog'),/十香5 折纸1/);
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#checkpointDialog').evaluate(d=>d.open),false);

    // Overview summary box gets a sibling badge and opens the same dialog.
    await page.click('#overview');
    await page.waitForSelector('.summary-cp');
    assert.match(await page.innerText('.summary-cp'),/◷ 2/);
    await page.click('.summary-cp');
    await page.waitForSelector('#checkpointDialog[open]');
    await page.keyboard.press('Escape');
    await page.click('#expanded');

    // A map checkpoint must match only its exact map node card, never the
    // map-direct place result cards (物理准备室/楼梯平台 etc.).
    await page.evaluate(()=>{
      const mapId='1st/day02_mp1#0';
      const cp={id:'cp_map',file:'cp_map.dat',target_id:mapId,node_id:mapId,
        work:'1st',type:'map',source:'auto',script:'1st/day02_01b',
        saved_at:'2026-12-23 20:41:50',captured_at:'2026-12-23T20:41:50+08:00',
        preview:'日期：６月２７日　周二',prm:{2:3,3:0,4:0,5:0,6:0,7:0},flags_8100:[]};
      applyCheckpointData({ok:true,ready:true,calibrated:true,auto_enabled:false,
        count:1,checkpoints:[cp],error:null});
    });
    assert.equal(await page.locator('.cp-badge').count(),1);
    assert.equal(await page.locator('.in-head .cp-badge').count(),1);
    assert.equal((await page.innerText('.in-head .cp-badge')).trim(),'◷ 1');
    const mapHead=await page.locator('.in-head').filter({hasText:'6/27 · 地图 1 · 选择地点'}).innerText();
    assert.match(mapHead,/◷ 1/);
    const placeBadges=await page.evaluate(()=>plan.items
      .filter(p=>p.placeCard&&p.placeMaps?.includes('1st/day02_mp1#0'))
      .map(p=>({who:p.who,ids:p.ids,placeId:p.placeId,badges:p.el?.querySelectorAll('.cp-badge').length||0})));
    assert.equal(placeBadges.length,2);
    assert(placeBadges.every(p=>p.ids.length===0&&p.placeId&&p.badges===0));

    // Trial view hides live/checkpoint controls and badges.
    await page.click('[href="#trial"]');
    await page.waitForSelector('#trialPanel');
    assert.equal(await page.locator('.cp-badge').count(),0);

    // Viewport sanity at both required sizes: notification bar stays inside panel.
    await page.click('[href="#guide"]');
    await page.waitForSelector('.current-save');
    for(const [w,h] of [[1440,900],[1920,1080]]){
      await page.setViewportSize({width:w,height:h});
      await page.waitForTimeout(120);
      const box=await page.locator('#checkpointBar').boundingBox();
      assert(box&&box.width>150&&box.height<110,JSON.stringify(box));
      const statusBox=await page.locator('#saveStatus').boundingBox();
      assert(box.x>=statusBox.x-1&&box.x+box.width<=statusBox.x+statusBox.width+1);
    }
    assert.deepEqual(errors,[]);
    console.log('Checkpoint bar, badges, dialog, restore toast, manual capture and layout passed.');
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1});
