// Playwright regression for checkpoint archive UI and patch dialog with a mocked service.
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

const entry=(id,savedAt,scores,source='archive')=>({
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
    let status={ok:true,available:true,ready:true,
      transfer_slot:17,transfer_slot_path:'C:\\Users\\Player\\Documents\\Idea Factory\\DATE A LIVE  RIO-REINCARNATION\\Game_016.dat',
      restore_cooldown_remaining:0,last_status:'ready',count:0,checkpoints:[],error:null};
    let patchBackup=false;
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
    await page.route('http://127.0.0.1:8765/patch/meta',async route=>{
      const cp=status.checkpoints[0]||entry('cp_a','2026-12-23 10:30:00',[3,1,0,0,0,2]);
      const templates=[{
        id:cp.id,file:cp.file,target_id:cp.target_id,node_id:cp.node_id,script:cp.script,
        saved_at:cp.saved_at,captured_at:cp.captured_at,source:cp.source,type:cp.type,
        label:cp.label||'6 月 27 日 · 折纸·教学楼后 01',
        prm:{2:cp.prm?.[2]??0,3:cp.prm?.[3]??0,4:cp.prm?.[4]??0,5:cp.prm?.[5]??0,6:cp.prm?.[6]??0,
          7:cp.prm?.[7]??0,17:0,18:0,19:0,20:0,21:0},
        flags_set:[8,16]
      }];
      const prm_fields=[2,3,4,5,6].map((index,i)=>({
        index,label:['十香','折纸','四糸乃','狂三','琴里'][i]+'路线分 / 好感',
        short:['十香','折纸','四糸乃','狂三','琴里'][i],group:'first_scores',
        address:'0x'+(0x1210+4*index).toString(16).toUpperCase(),value_type:'int32'
      })).concat([17,18,19,20,21].map((index,i)=>({
        index,label:['十香','折纸','四糸乃','狂三','琴里'][i]+' 6/29–30 约会进度',
        short:['十香','折纸','四糸乃','狂三','琴里'][i]+'进度',group:'first_progress',
        address:'0x'+(0x1210+4*index).toString(16).toUpperCase(),value_type:'int32'
      })));
      const flag_fields=[[22,'十香候选'],[23,'折纸候选'],[24,'四糸乃候选'],[25,'狂三候选'],[26,'琴里候选'],
        [28,'后续周目 / 凛祢入口'],[29,'二周目开放'],[32,'凛祢前置 A'],[33,'凛祢前置 B']].map(([id,label])=>({
        id,label,short:label,address:'0x'+(0x11B0+Math.floor(id/8)).toString(16).toUpperCase(),bit:id%8
      }));
      await route.fulfill({json:{ok:true,ready:true,transfer_slot:17,
        backup_available:patchBackup,backup_name:'_last_before_patch.dat',backup_updated_at:null,
        templates,prm_fields,flag_fields,allowed_prm_indices:[2,3,4,5,6,7,13,17,18,19,20,21],
        allowed_flag_range:{min:0,max:755},
        forbidden:{prm_indices:[10],script_offset:'0x1DF0'}},
        headers:{'Access-Control-Allow-Origin':'*'}})
    });
    await page.route('http://127.0.0.1:8765/checkpoint/**',async route=>{
      const req=route.request(),url=new URL(req.url()),headers={
        'Access-Control-Allow-Origin':'*','Access-Control-Allow-Methods':'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers':'Content-Type'
      };
      if(req.method()==='OPTIONS')return route.fulfill({status:204,headers});
      const body=req.postDataJSON()||{};
      posts.push([url.pathname,body]);
      if(url.pathname.endsWith('/restore')){
        return route.fulfill({json:{...status,ok:true,backed_up:true,slot:17,
          message:'已写入中转槽 #017，切回游戏 Load 读取 #017 即可（原 #017 已备份）'},headers})
      }
      if(url.pathname.endsWith('/patch')){
        patchBackup=true;
        return route.fulfill({json:{...status,ok:true,backed_up:true,slot:17,backup_available:true,
          message:'已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）'},headers})
      }
      if(url.pathname.endsWith('/undo_patch')){
        return route.fulfill({json:{...status,ok:true,slot:17,backup_available:true,
          message:'已还原原 #017（_last_before_patch.dat），切回游戏 Load #017 即可'},headers})
      }
      return route.fulfill({status:404,json:{ok:false,error:'no'},headers})
    });
    await page.goto(pathToFileURL(path.join(root,'约战流程图.html')).href);
    await page.waitForSelector('.current-save');
    assert.equal(posts.length,0);
    assert.equal(await page.locator('#checkpointBar').isHidden(),true);
    assert.equal(await page.locator('#autoCheckpoint,#manualCheckpoint').count(),0);
    // Not-ready status shows a non-blocking hint; no auto/capture controls exist.
    status={...status,ready:false,error:'未加载存档掩码：测试错误'};
    payload=frames[0];
    await page.selectOption('#statusSlot','live');
    await page.waitForSelector('.current-save .live-badge');
    await page.waitForSelector('#checkpointBar:not([hidden])');
    await page.waitForFunction(()=>!checkpointState.ready);
    assert.match(await page.innerText('#checkpointCount'),/已归档 0/);
    assert.equal(await page.locator('#checkpointBar input,#checkpointBar button').count(),0);
    assert.match(await page.innerText('#checkpointNotice'),/未加载存档掩码/);

    // Existing checkpoint appears as a compact badge on the option card.
    status={...status,ready:true,error:null,count:1,
      checkpoints:[entry('cp_a','2026-12-23 10:30:00',[3,1,0,0,0,2])]};
    await page.evaluate(()=>refreshCheckpoints(true));
    await page.waitForFunction(()=>checkpointState.ready);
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
    assert.equal(await page.locator('#checkpointDialog .cp-patch').count(),1);
    assert.deepEqual(await page.evaluate(()=>[current,snapshot(),runSnapshot()]),before);
    await page.click('#checkpointDialog .cp-restore');
    await page.waitForFunction(()=>document.getElementById('notice').textContent.includes('已写入中转槽 #017'));
    assert.equal(await page.innerText('#notice'),'已写入中转槽 #017，切回游戏 Load 读取 #017 即可');
    assert.equal(await page.locator('#checkpointDialog').evaluate(d=>d.open),false);
    assert.deepEqual(posts.at(-1),['/checkpoint/restore',{id:'cp_a'}]);

    // Multiple archived checkpoints on a node update the count, badge and dialog.
    status={...status,ready:true,error:null,count:2,
      checkpoints:[entry('cp_b','2026-12-23 11:00:00',[5,1,0,0,0,0]),...status.checkpoints]};
    await page.evaluate(()=>refreshCheckpoints(true));
    await page.waitForFunction(()=>checkpointState.items.length===2);
    await page.waitForFunction(()=>document.querySelector('.in-head .cp-badge')?.textContent.trim()==='◷ 2');
    assert.match(await page.innerText('#checkpointCount'),/已归档 2/);
    await page.click('.in-head .cp-badge');
    await page.waitForSelector('#checkpointDialog[open]');
    assert.equal(await page.locator('#checkpointDialog .cp-row').count(),2);
    assert.match(await page.innerText('#checkpointDialog'),/十香5 折纸1/);
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#checkpointDialog').evaluate(d=>d.open),false);

    // Overview summary box gets a sibling badge and opens the same dialog.
    await page.click('#overview');
    const summary=page.locator('#overviewWorld > .summary-cp');
    assert.match(await summary.innerText(),/◷ 2/);
    assert.equal(await page.locator('#world .inline-cp').count(),1);
    await summary.click();
    await page.waitForSelector('#checkpointDialog[open]');
    await page.keyboard.press('Escape');
    assert(await page.isVisible('#overviewDialog'));
    await page.keyboard.press('Escape');
    await page.waitForSelector('#overviewWorld .summary-cp',{state:'detached'});

    // A map checkpoint must match only its exact map node card, never the
    // map-direct place result cards (物理准备室/楼梯平台 etc.).
    // Update the mock endpoint too, so a concurrent poll cannot restore
    // the previous two-entry response during the map assertions.
    const mapId='1st/day02_mp1#0';
    const cp={id:'cp_map',file:'cp_map.dat',target_id:mapId,node_id:mapId,
        work:'1st',type:'map',source:'archive',script:'1st/day02_01b',
        saved_at:'2026-12-23 20:41:50',captured_at:'2026-12-23T20:41:50+08:00',
        preview:'日期：６月２７日　周二',prm:{2:3,3:0,4:0,5:0,6:0,7:0},flags_8100:[]};
    status={...status,count:1,checkpoints:[cp]};
    await page.waitForFunction(()=>!checkpointState.loading);
    await page.evaluate(()=>refreshCheckpoints(true));
    await page.waitForFunction(()=>checkpointState.items[0]?.id==='cp_map');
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

    // Trial view hides live/checkpoint controls and badges, but offers the
    // template-patch panel (explicit click only; no request on load).
    await page.click('[href="#trial"]');
    await page.waitForSelector('#trialPanel');
    assert.equal(await page.locator('.cp-badge').count(),0);
    assert.equal(await page.locator('#openSynthesize').isVisible(),true);
    assert.equal(await page.locator('#undo,#patchAdvanced').count(),0);
    assert.equal(await page.locator('#openPatch').isVisible(),true);
    assert.equal(posts.some(([path])=>path==='/checkpoint/synthesize'),false);
    // A newly archived copy can be discovered without leaving the preview.
    const target='1st/day02_01a#0';
    let supplied=false;
    await page.route('http://127.0.0.1:8765/checkpoint/synthesize',async route=>{
      const req=route.request();
      const headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Methods':'POST, OPTIONS',
        'Access-Control-Allow-Headers':'Content-Type'};
      if(req.method()==='OPTIONS')return route.fulfill({status:204,headers});
      posts.push(['/checkpoint/synthesize',req.postDataJSON()]);
      const location={target_node_id:target,target_node_label:'6/27 · 加油对象'};
      if(!supplied)return route.fulfill({status:404,headers,json:{...location,ok:false,
        code:'template_missing',error:'缺少真实模板档',available_templates:[]}});
      return route.fulfill({headers,json:{...location,ok:true,base:{id:'start01'},
        template:{id:'copy:7',source:'save_assistant',source_slot:6,script:'1st/day02_01a',target_id:target},
        decisions:[],changes:[],backup_available:true}})
    });
    await page.click('#openSynthesize');
    await page.waitForSelector('.synth-template-help');
    assert.match(await page.innerText('#synthBody'),/1st\/day02_01a#0/);
    assert.match(await page.innerText('#synthBody'),/保存为节点模板/);
    assert(await page.isDisabled('#synthApply'));
    supplied=true;
    await page.getByRole('button',{name:'重新检查模板'}).click();
    await page.waitForSelector('.synth-meta');
    assert.match(await page.innerText('.synth-meta'),/空白存档/);
    assert.match(await page.innerText('.synth-meta'),/存档助手节点副本/);
    assert(await page.isEnabled('#synthApply'));
    assert(await page.isEnabled('#synthUndo'));
    const previews=posts.filter(([path])=>path==='/checkpoint/synthesize').map(([,body])=>body);
    assert.equal(previews.length,2);
    assert.equal(previews[0].dry_run,true);
    assert.deepEqual(previews[0],previews[1]);
    await page.keyboard.press('Escape');
    const patchCallsBefore=posts.length;
    await page.click('#openPatch');
    await page.waitForSelector('#patchDialog[open]');
    await page.waitForFunction(()=>document.querySelectorAll('#patchScores input').length===5);
    assert.equal(await page.locator('#patchScores input').count(),5);
    assert.equal(await page.locator('#patchProgress input').count(),5);
    assert.equal(await page.locator('#patchFlags input').count(),9);
    assert.equal(await page.isDisabled('#patchApply'),false);
    await page.fill('#patchPrm3','2');
    await page.check('#patchFlag28');
    const preview=await page.innerText('#patchPreview');
    assert.match(preview,/Prm\[3\].*→ 2/);
    assert.match(preview,/0x8100\[28\].*0 → 1/);
    assert.equal(await page.isDisabled('#patchApply'),false);
    await page.click('#patchApply');
    await page.waitForFunction(()=>document.getElementById('notice').textContent.includes('已写入 #017'));
    assert.equal(await page.innerText('#notice'),
      '已写入 #017，切回游戏 Load #017 即可（原 #017 可一键撤销）');
    assert.equal(await page.locator('#patchDialog').evaluate(d=>d.open),false);
    const patchPost=posts.slice(patchCallsBefore).find(([path])=>path==='/checkpoint/patch');
    assert(patchPost);
    assert.deepEqual(patchPost[1].prm, {'3':2});
    assert.deepEqual(patchPost[1].flags_8100, {'28':1});
    // Reopen and undo the patch backup.
    await page.click('#openPatch');
    await page.waitForSelector('#patchDialog[open]');
    await page.waitForFunction(()=>document.querySelectorAll('#patchTemplate option').length>0);
    await page.click('#patchUndo');
    await page.waitForFunction(()=>document.getElementById('notice').textContent.includes('已还原原 #017'));
    assert(posts.some(([path])=>path==='/checkpoint/undo_patch'));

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
    assert.equal(await page.locator('#autoCheckpoint,#manualCheckpoint').count(),0);
    assert.equal(await page.locator('#checkpointBar input,#checkpointBar button').count(),0);
    assert.doesNotMatch(await page.innerText('body'),/自动检查点|抓拍/);
    assert.deepEqual(errors,[]);
    console.log('Checkpoint bar, badges, dialog, restore, template patch and layout passed.');
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1});
