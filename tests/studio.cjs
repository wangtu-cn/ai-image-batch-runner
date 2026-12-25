// Run with Node, Playwright, Chrome and Python on PATH. Synthetic pixels only.
'use strict';
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const {tmpdir}=require('node:os'), {pathToFileURL}=require('node:url');
const {spawnSync}=require('node:child_process'), crypto=require('node:crypto');
const {chromium}=require('playwright');
const scripts=path.resolve(__dirname,'../skills/ai-image-batch-runner/scripts');
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const temp=fs.mkdtempSync(path.join(tmpdir(),'studio-'));
const product=path.join(temp,'商品.png'), folder=path.join(temp,'plan');
const brief=path.join(temp,'creative.json');
function run(cmd,args,ok=true){
  const r=spawnSync(cmd,args,{encoding:'utf8',timeout:45000});
  if(r.error) throw r.error;
  assert.equal(r.status===0,ok,r.stderr);
  return r.stdout+r.stderr;
}
function compose(args=[],ok=true){
  return run(process.execPath,[path.join(scripts,'compose.cjs'),folder,product,...args],ok);
}
async function test(){
  const browser=await chromium.launch({channel:'chrome'});
  try {
    const page=await browser.newPage({offline:true,viewport:{width:390,height:900}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('network')});
    // Known opaque label inside a transparent border, plus an empty background.
    const fixtures=await page.evaluate(()=>{
      const c=document.createElement('canvas'); c.width=c.height=240;
      const ctx=c.getContext('2d');
      ctx.fillStyle='black';ctx.fillRect(60,80,120,80);
      ctx.fillStyle='white';ctx.font='bold 22px sans-serif';ctx.fillText('35mm',80,125);
      const ref=c.toDataURL();
      ctx.fillStyle='lightgray';ctx.fillRect(0,0,240,240);
      return [ref,c.toDataURL()];
    });
    const [ref,bg]=fixtures.map(s=>Buffer.from(s.split(',')[1],'base64'));
    fs.writeFileSync(product,ref);
    const input=JSON.parse(fs.readFileSync(path.join(scripts,'../examples/creative/brief.json')));
    input.cutout='alpha';
    input.shots=[{title:'demo',check:'35mm',visual:'empty gray background',layout:[50,75,50]}];
    fs.writeFileSync(brief,JSON.stringify(input));
    run(process.env.PYTHON||'python3',['-B',path.join(scripts,'creative_plan.py'),'--preserve',
      '--brief',brief,'--reference',product,'--workspace',folder,'--size','240x240']);
    const preview=JSON.parse(fs.readFileSync(path.join(folder,'previews.json')));
    assert.match(compose(['--proofs']),/预检/);
    const proofs=fs.readdirSync(folder).find(s=>s.startsWith('preflight-'));
    assert(fs.statSync(path.join(folder,proofs,'01.png')).size>0);
    const dir=path.join(folder,'backgrounds'), records=path.join(dir,'.image-batch');
    fs.mkdirSync(records,{recursive:true});
    const file=path.join(dir,'01.png'), journal=path.join(records,hash('01.png')+'.json');
    fs.writeFileSync(file,bg);
    const state={phase:'complete',sha256:hash(bg),signature:hash('another order')};
    fs.writeFileSync(journal,JSON.stringify(state));
    assert.match(compose(['1'],false),/receipt mismatch/);
    state.signature=preview.series.plan.items[0].signature;
    fs.writeFileSync(journal,JSON.stringify(state));
    compose(['1']);
    const output=fs.readFileSync(path.join(folder,'product-01.png'));
    assert.match(compose(['1'],false),/EEXIST/);
    await page.goto(pathToFileURL(path.join(folder,'studio.html')).href);
    await page.setInputFiles('#source',file);
    await page.waitForSelector('#status.error');
    assert(await page.isDisabled('#save'));
    await page.setInputFiles('#source',product);
    await page.waitForSelector('canvas:visible');
    assert(await page.isDisabled('#save'));
    await page.setInputFiles('#files',file);
    await page.waitForSelector('#save:enabled');
    assert(await page.evaluate(()=>document.documentElement.scrollWidth===390));
    const pixels=await page.evaluate(async ([ref,actual])=>{
      function region(ctx,y){return Array.from(ctx.getImageData(60,y,120,80).data)}
      const values=[region(document.querySelector('canvas').getContext('2d'),100)];
      for(const [uri,y] of [[ref,80],[actual,100]]){
        const bytes=Uint8Array.from(atob(uri.split(',')[1]),s=>s.charCodeAt(0));
        const img=new Image();img.src=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
        await img.decode();URL.revokeObjectURL(img.src);
        const c=document.createElement('canvas'); c.width=c.height=240;
        const ctx=c.getContext('2d');ctx.drawImage(img,0,0);values.push(region(ctx,y));
      }
      return values.map(v=>v.join(','));
    },[fixtures[0],'data:image/png;base64,'+output.toString('base64')]);
    assert(pixels[0]===pixels[1] && pixels[1]===pixels[2],'label pixels changed');
    await page.setInputFiles('#files',{name:'01.png',mimeType:'image/png',buffer:Buffer.from('invalid')});
    await page.waitForSelector('#status.error');
    assert(await page.isDisabled('#save'));
    assert.deepEqual(errors,[]);
    console.log('OK · offline, 390px, preview, file guards, receipt identity, no overwrite, all 9600 label pixels identical');
  } finally {await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>fs.rmSync(temp,{recursive:true,force:true}));
