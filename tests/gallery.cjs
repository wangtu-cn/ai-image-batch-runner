// Check installed previews or an extracted HD portfolio offline. Never write to the OS clipboard.
'use strict';
const {chromium}=require('playwright');
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const {pathToFileURL,fileURLToPath}=require('node:url');
const root=path.resolve(process.argv[2] || path.join(__dirname,'../skills/ai-image-batch-runner/examples/gallery'));
const hd=fs.existsSync(path.join(root,'images'));
async function test(){
 const browser=await chromium.launch({channel:'chrome'});
 try {
  const page=await browser.newPage({offline:true});
  const issues=[];
  page.on('pageerror',e=>issues.push(e.message));
  page.on('request',r=>{if(!r.url().startsWith('file:'))issues.push('nonlocal request')});
  await page.addInitScript(()=>{
    Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{
      if(window.denyCopy)throw Error('blocked');
      window.copied=text;
    }}});
  });
  await page.goto(pathToFileURL(path.join(root,'index.html')).href);
  const pick=group=>page.click('nav [data-group="'+group+'"]');
  const checkImages=()=>page.evaluate(()=>Promise.all(Array.from(document.querySelectorAll('main img'),i=>i.decode())));
  await checkImages();
  assert.equal(await page.locator('main img').count(),12);
  for(const width of [1240,390]){
   await page.setViewportSize({width,height:880});
   for(const [group,n] of [['brand',3],['film',3],['art',2],['all',11],['dress',3]]){
    await pick(group);
    assert.equal(await page.locator('button.card:visible').count(),n);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
   }
   for(const zoom of ['chest','bow','full']){
    await page.click('[data-view="'+zoom+'"]');
    assert.equal(await page.locator('#looks img').evaluateAll(imgs=>imgs.every(i=>!!i.style.transform)),zoom!=='full');
   }
   await page.locator('#looks button').first().click();
   for(const id of ['09-flatlay','10-hanging','11-model']){
    const prompt=fs.readFileSync(path.join(root,'prompts',id+'.txt'),'utf8').trim();
    assert.equal(await page.textContent('#prompt'),prompt);
    const image=hd?'images/'+id+'.png':'previews/'+id+'.jpg';
    assert.equal(await page.getAttribute('#art','src'),image);
    await page.locator('#art').evaluate(i=>i.decode());
    assert.equal(await page.isVisible('#original'),hd);
    if(hd){
     const [tab]=await Promise.all([page.context().waitForEvent('page'),page.click('#original')]);
     await tab.waitForLoadState();
     const source=fileURLToPath(tab.url());
     assert.equal(source,path.join(root,image));
     assert.deepEqual(fs.readFileSync(source),fs.readFileSync(path.join(root,image)));
     assert.deepEqual(await tab.locator('img').evaluate(i=>[i.naturalWidth,i.naturalHeight]),[2400,3456]);
     await tab.close();
     assert(await page.isVisible('#panel'));
    }
    await page.click('#ref');
    assert.equal(await page.getAttribute('#art','src'),'tartan-dress.webp');
    assert(await page.isHidden('#original'));
    await page.click('#ref');
    await page.evaluate(block=>{window.denyCopy=block},width===390);
    await page.click('#copy');
    await page.waitForFunction(()=>document.getElementById('note').textContent.includes('tartan-dress.webp'));
    assert.equal(await page.evaluate(()=>window.denyCopy?getSelection().toString():window.copied),prompt);
    await page.keyboard.press('ArrowRight');
   }
   assert.equal(await page.textContent('#title'),'平铺');
   await page.click('#close');
   await pick('brand');
   await page.locator('#works button:visible').last().click();
   await page.click('#ref');
   assert.match(await page.getAttribute('#art','src'),/01-tide\./);
   await page.click('#close');
   await pick('all');
  }
  assert.deepEqual(issues,[]);
  console.log('OK · offline gallery, 11 works, 390px/1240px, filters, detail, copy and fallback, references, HD='+hd);
 }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1});
