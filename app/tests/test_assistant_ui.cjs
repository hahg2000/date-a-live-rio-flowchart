// Exercise the real loopback page and session checks against disposable synthetic saves.
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const {resolve}=require('node:path');
const {createInterface}=require('node:readline');
const {chromium}=require('playwright');
const root=resolve(__dirname,'../..');
const fixture=String.raw`
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread, Event
import sys
from save_assistant import Vault, assistant_page, make_server
from tests.test_template_catalog import TemplateCatalog, KEY, FIRST, SECOND, MAP, sample
with TemporaryDirectory() as folder:
    base=Path(folder)
    catalog=TemplateCatalog(base, key=KEY)
    first=base/"Game_000.dat"
    expected=sample(catalog,FIRST)
    first.write_bytes(expected)
    (base/"Game_001.dat").write_bytes(sample(catalog,MAP,2))
    (base/"Game_016.dat").write_bytes(sample(catalog,SECOND,17))
    vault=Vault(base,base/"vault.sqlite3",catalog.nodes,lambda:False,catalog=catalog)
    vault.put(MAP,vault.read(first.name),"conflict","node")
    with make_server(vault,assistant_page(catalog),port=0) as server:
        stop=Event()
        workers=[Thread(target=server.serve_forever),Thread(target=vault.monitor,args=(stop,))]
        for worker in workers:
            worker.start()
        try:
            print("http://127.0.0.1:%d/" % server.server_port,flush=True)
            for cmd in sys.stdin:
                if cmd.strip()=="new":
                    expected=sample(catalog,SECOND)
                    first.write_bytes(expected)
        finally:
            stop.set()
            server.shutdown()
            for worker in workers:
                worker.join()
        assert first.read_bytes()==expected
`;
async function test(){
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const server=spawn('python',['-B','-X','utf8','-u','-c',fixture],{cwd:root,stdio:['pipe','pipe','inherit'],
    env:{...process.env,PYTHONPATH:resolve(root,'app')}});
  const done=once(server,'exit');
  try{
    const rl=createInterface({input:server.stdout});
    const [url]=await Promise.race([once(rl,'line'),done.then(()=>{throw Error('fixture stopped')})]);
    const page=await browser.newPage();
    page.setDefaultTimeout(8000);
    const errors=[],other=[];
    page.on('pageerror',e=>errors.push(e.message));
    // External scripts can be injected by browser security software. Block
    // all outside traffic and check the application's own API calls.
    await page.route('**/*',route=>{
      const r=route.request();
      if(r.url().startsWith(url))return route.continue();
      if(['fetch','xhr'].includes(r.resourceType())||r.url().includes(':8765/'))other.push(r.url());
      return route.abort()
    });
    page.on('dialog',d=>d.accept());
    await page.goto(url);
    await page.waitForSelector('.node');
    assert.equal((await page.request.post(url+'saves',{data:{action:'capture',enabled:true}})).status(),403);
    assert.equal(await page.locator('#views,#trialPanel,#saveStatus').count(),0);
    assert.equal(await page.innerText('#total'),'0 / 64');
    for(const [width,height] of [[1440,900],[1920,1080]]){
      await page.setViewportSize({width,height});
      const fit=await page.evaluate(()=>{
        const panes=Array.from(document.querySelectorAll('main>.panel'),e=>e.getBoundingClientRect());
        return panes.length===3&&panes.every((r,i)=>r.bottom<=innerHeight&&(!i||panes[i-1].right<r.left))&&
          document.body.scrollHeight<=innerHeight&&[...document.querySelectorAll('.node,.panel,.tools,footer')].every(e=>e.scrollWidth<=e.clientWidth+1)
      });
      assert(fit,'layout '+width)
    }
    await page.click('#review');
    await page.click('#dialogBody .actions button');
    assert.match(await page.innerText('#details'),/ORIGAMI1#0/);
    assert.match(await page.locator('#source option:checked').innerText(),/副本/);
    await page.fill('#note','菜单一');
    await page.click('#save');
    await page.waitForFunction(()=>document.querySelector('#stored').textContent.includes('菜单一'));
    assert.equal(await page.innerText('#total'),'1 / 64');
    await page.click('#scan');
    await page.waitForSelector('dialog[open]');
    assert.equal(await page.locator('#dialogBody input:checked').count(),1);
    assert.doesNotMatch(await page.innerText('#dialogBody'),/#17/);
    await page.click('#dialogFoot button');
    await page.waitForFunction(()=>document.querySelector('#total').textContent==='2 / 64');
    await page.click('#chapters button:first-child');
    await page.check('#missing');
    assert.equal(await page.locator('.node').count(),62);
    await page.fill('#query','1st/day03_ORIGAMI1');
    assert.equal(await page.locator('.node').count(),1);
    assert.match(await page.innerText('#details'),/ORIGAMI1#1/);
    await page.click('#capture');
    await page.click('#dialogFoot button');
    await page.waitForSelector('#capture[aria-pressed=true]');
    server.stdin.write('new\n');
    await page.waitForFunction(()=>document.querySelector('#total').textContent==='3 / 64');
    assert.equal(await page.locator('.node').count(),0);
    await page.click('#advanced');
    assert(await page.locator('#dialogBody button').first().isDisabled());
    await page.click('#close');
    await page.click('#capture');
    await page.waitForSelector('#capture[aria-pressed=false]');
    await page.click('#history');
    assert.match(await page.innerText('#dialogBody'),/教学楼后 02 · 已归档/);
    await page.click('#close');
    await page.uncheck('#missing');
    await page.click('#once');
    await page.waitForSelector('#capture[aria-pressed=true]');
    assert.match(await page.innerText('#footnote'),/等待下一次普通保存/);
    await page.click('#capture');
    await page.waitForSelector('#capture[aria-pressed=false]');
    await page.evaluate(()=>localStorage.setItem('dal-guide-1',JSON.stringify({version:1,marks:[],books:[]})));
    await page.click('#advanced');
    assert.match(await page.innerText('#dialogFoot'),/导出旧版助手记录/);
    await page.click('#close');
    await page.selectOption('#game','2');
    assert.match(await page.innerText('#chapters'),/或守路线/);
    await page.selectOption('#game','3');
    assert.equal(await page.innerText('#total'),'0 / 8');
    await page.reload();
    await page.waitForSelector('.node');
    assert.equal(await page.innerText('#total'),'3 / 64');
    assert.deepEqual(other,[]);
    assert.deepEqual(errors,[]);
    console.log('Assistant UI, layout, legacy review, filters, batch, capture and isolation passed.')
  }finally{
    server.stdin.end();
    await browser.close();
    const [code]=await done;
    assert.equal(code,0)
  }
}
test().catch(e=>{console.error(e);process.exitCode=1});
