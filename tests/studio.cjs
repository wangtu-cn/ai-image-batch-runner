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
    input.protect=[[325,410,675,570]];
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
    // Managed commerce exports must be tied to the checked layout and actual order.
    const managed=path.join(temp,'commerce');
    fs.mkdirSync(managed);
    fs.writeFileSync(path.join(managed,'.commerce-shot'),'C1');
    const previewBytes=fs.readFileSync(path.join(folder,'previews.json'));
    fs.writeFileSync(path.join(managed,'previews.json'),previewBytes);
    const verify=(...args)=>run(process.execPath,[path.join(scripts,'compose.cjs'),managed,product,...args]);
    verify('--proofs');
    const binding={reference:hash(ref),preview:hash(previewBytes)};
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(managed,'layout-check.json'))),binding);
    state.order=crypto.randomUUID();
    fs.mkdirSync(path.join(managed,'backgrounds','.image-batch'),{recursive:true});
    fs.writeFileSync(path.join(managed,'backgrounds','01.png'),bg);
    fs.writeFileSync(path.join(managed,'backgrounds','.image-batch',path.basename(journal)),JSON.stringify(state));
    verify('1');
    const composed=fs.readFileSync(path.join(managed,'product-01.png'));
    assert.deepEqual(composed,output);
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(managed,'product-01.json'))),
      {...binding,background:state.sha256,order:state.order,image:hash(composed)});
    console.log('OK · commerce layout, original, background, order and composite matched');
    // A flat field has no support edge. Never claim detection or move it.
    await page.check('#blend');
    await page.waitForSelector('canvas[data-fusion]');
    const stateOf=()=>page.locator('canvas').evaluate(c=>JSON.parse(c.dataset.fusion));
    assert.equal((await stateOf()).edge,null);
    assert.equal((await stateOf()).baseline,75);
    const planFile=path.join(folder,'previews.json');
    const invalid=JSON.parse(JSON.stringify(preview));
    invalid.placement.protect.push([0,0,10,10]);
    fs.writeFileSync(planFile,JSON.stringify(invalid));
    assert.match(compose(['--blend','1'],false),/第 2 个保护区.*未覆盖商品/);
    assert(!fs.existsSync(path.join(folder,'blend-01.png')));
    fs.writeFileSync(planFile,JSON.stringify(preview));
    assert.match(compose(['--blend','1']),/未找到可靠桌沿.*人工确认摆位/);
    fs.renameSync(path.join(folder,'blend-01.png'),path.join(folder,'flat.png'));
    const table=await page.evaluate(()=>{
      const c=document.createElement('canvas'); c.width=c.height=240;
      const ctx=c.getContext('2d');
      ctx.fillStyle='#6795bf';ctx.fillRect(0,0,240,240);
      ctx.fillStyle='#fff';ctx.fillRect(0,132,240,10); // a narrow rail
      ctx.fillStyle='#ecad72';ctx.fillRect(0,168,240,72);
      return c.toDataURL();
    });
    const tableBytes=Buffer.from(table.split(',')[1],'base64');
    await page.setInputFiles('#files',{name:'01.png',mimeType:'image/png',buffer:tableBytes});
    await page.waitForSelector('canvas[data-fusion]');
    const info=await stateOf();
    assert(info.edge!==null && Math.abs(info.edge-70)<=1 && info.baseline>75,JSON.stringify(info));
    const result=await page.evaluate(async ref=>{
      const c=document.querySelector('canvas'),ctx=c.getContext('2d');
      const {x,y}=JSON.parse(c.dataset.fusion);
      const bytes=Uint8Array.from(atob(ref.split(',')[1]),s=>s.charCodeAt(0));
      const img=new Image();img.src=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
      await img.decode();URL.revokeObjectURL(img.src);
      const a=document.createElement('canvas');a.width=a.height=240;
      const original=a.getContext('2d');original.drawImage(img,0,0);
      const label=ctx.getImageData(x+20,y+20,80,35).data;
      const before=original.getImageData(80,100,80,35).data;
      return [label.every((v,i)=>v===before[i]),ctx.getImageData(x+4,y+4,1,1).data[0],
              ctx.getImageData(120,y+81,1,1).data[0]];
    },fixtures[0]);
    assert(result[0] && result[1]>0 && result[2]<236,'check original lettering, warm body and contact shadow');
    await page.locator('#baseline').evaluate(e=>{e.value='90';e.dispatchEvent(new Event('change'))});
    await page.waitForSelector('canvas[data-fusion]');
    assert.equal((await stateOf()).baseline,90);
    await page.click('#reset');await page.waitForSelector('canvas[data-fusion]');
    assert.equal((await stateOf()).baseline,info.baseline);
    fs.writeFileSync(file,tableBytes);
    fs.writeFileSync(journal,JSON.stringify({...state,sha256:hash(tableBytes)}));
    assert.match(compose(['--blend','1']),/placement/);
    assert(fs.statSync(path.join(folder,'blend-01.png')).size>0);
    assert.deepEqual(output,fs.readFileSync(path.join(folder,'product-01.png')));
    assert.match(compose(['--blend','1'],false),/EEXIST/);
    await page.uncheck('#blend');await page.waitForSelector('#save:enabled');
    assert.equal(await page.locator('canvas').getAttribute('data-fusion'),null);
    await page.setInputFiles('#files',{name:'01.png',mimeType:'image/png',buffer:Buffer.from('invalid')});
    await page.waitForSelector('#status.error');
    assert(await page.isDisabled('#save'));
    // A static WebP with opaque body, soft alpha shadow, low detail and a 2x target.
    const webp=await page.evaluate(()=>{
      const c=document.createElement('canvas');c.width=c.height=120;
      const g=c.getContext('2d');
      g.fillStyle='#333';g.fillRect(30,20,60,50);
      g.fillStyle='rgba(0,0,0,.12)';g.fillRect(30,70,60,20);
      return c.toDataURL('image/webp',1);
    });
    const source=path.join(temp,'soft.webp'),work=path.join(temp,'shadow');
    fs.writeFileSync(source,Buffer.from(webp.split(',')[1],'base64'));
    run(process.env.PYTHON||'python3',['-B',path.join(scripts,'creative_plan.py'),'--preserve','--blend',
      '--brief',brief,'--reference',source,'--workspace',work,'--size','240x240']);
    await page.goto(pathToFileURL(path.join(work,'studio.html')).href);
    await page.setInputFiles('#source',source);await page.waitForSelector('canvas:visible');
    assert.match(await page.textContent('#quality'),/纹理少.*2\.00.*120 px/);
    await page.setInputFiles('#files',file);await page.waitForSelector('canvas[data-fusion]');
    const placed=await stateOf();
    assert(placed.hasShadow && !placed.uncertain && placed.contact>=placed.edge+4,JSON.stringify(placed));
    const thin=await page.evaluate(()=>{
      const pixels=new Uint8Array(100*100*4);
      for(let i=0;i<10000;i++) if(i<7000 || i%100===50) pixels[i*4+3]=255;
      return Fusion.analyze(pixels,100,{x:0,y:0,w:100,h:100});
    });
    assert(!thin.softTail && thin.foot===.7);
    const mark=await page.locator('#regions span').boundingBox();
    const frame=await page.locator('canvas').boundingBox();
    const overlay=await page.locator('#regions').boundingBox();
    for(const key of ['x','y','width','height']) assert(Math.abs(overlay[key]-frame[key])<1);
    assert(mark && Math.abs(mark.x-frame.x-(placed.x+18)*frame.width/240)<1);
    assert(Math.abs(mark.y-frame.y-(placed.y+58.4)*frame.height/240)<1);
    const withoutOverlay=await page.locator('canvas').evaluate(c=>c.toDataURL());
    const [download]=await Promise.all([page.waitForEvent('download'),page.click('#save')]);
    assert.deepEqual(fs.readFileSync(await download.path()),Buffer.from(withoutOverlay.split(',')[1],'base64'));
    await page.uncheck('#boxes');
    assert(await page.isHidden('#regions'));
    assert.equal(await page.locator('canvas').evaluate(c=>c.toDataURL()),withoutOverlay);
    input.presentation='flatlay';
    input.product='连衣裙';
    input.shots[0].visual='俯拍纯色布面';
    fs.writeFileSync(brief,JSON.stringify(input));
    const flat=path.join(temp,'flat');
    run(process.env.PYTHON||'python3',['-B',path.join(scripts,'creative_plan.py'),'--preserve',
      '--brief',brief,'--reference',source,'--workspace',flat,'--size','240x240']);
    await page.goto(pathToFileURL(path.join(flat,'studio.html')).href);
    assert(await page.isHidden('#blend'));
    assert.match(run(process.execPath,[path.join(scripts,'compose.cjs'),flat,source,'--blend','1'],false),/仅支持桌拍/);
    assert.deepEqual(errors,[]);
    console.log('OK · offline, 390px, preview, file guards, receipt identity, no overwrite, all 9600 label pixels identical');
  } finally {await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>fs.rmSync(temp,{recursive:true,force:true}));
