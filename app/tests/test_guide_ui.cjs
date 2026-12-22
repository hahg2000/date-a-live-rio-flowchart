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
    await page.locator('.current-save .pick').first().click();
    assert.equal(await page.locator('.current-save .picked').count(),1);
    await page.click('[href="#trial"]');
    await page.waitForSelector('#trialPanel');
    assert.equal(await page.locator('#world .save-position,#world .picked').count(),0);
    await page.locator('#world .chosen .pick').last().click();
    assert(await page.isEnabled('#undo'));
    await page.click('#undo');
    await page.click('[href="#guide"]');
    await selected(1);
    assert.equal(await page.locator('.current-save .picked').count(),1);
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
    console.log('Guide views, notes, markers and trial isolation passed.')
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1});
