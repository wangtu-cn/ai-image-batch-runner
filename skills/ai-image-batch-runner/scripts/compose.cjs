// Optional headless driver for the same offline canvas used by studio.html.
// Usage: node compose.cjs WORKSPACE ORIGINAL [SHOT ...]. No shot numbers = preflight.
// --contact 1 checks a managed, already-composited tabletop image offline.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {pathToFileURL} = require('node:url');
const {isDeepStrictEqual} = require('node:util');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
function requireFile(file) {
  if (!fs.lstatSync(file).isFile()) throw Error('Expected local regular file');
  return fs.readFileSync(file);
}
function childDir(root, name) {
  const dir = path.join(root, name);
  if (!fs.lstatSync(dir).isDirectory()) throw Error('Unsafe workspace directory');
  return dir;
}
async function main([folder, source, ...targets]) {
  if (!folder || !source) throw Error('Expected workspace and original image');
  const {chromium} = require('playwright');
  const root = fs.realpathSync(folder);
  const previewBytes = requireFile(path.join(root,'previews.json'));
  const {placement:plan,series} = JSON.parse(previewBytes);
  const commerce = fs.existsSync(path.join(root,'.commerce-shot'));
  const binding = commerce ? {reference:hash(requireFile(source)),preview:hash(previewBytes)} : null;
  if (commerce && (plan?.sha256!==binding.reference || targets.includes('--blend') || plan.blend))
    throw Error('套图仅可使用计划原片和原构图');
  if (!plan || !['png','jpg'].includes(plan.ext) || !Array.isArray(plan.layouts)) throw Error('Missing product plan');
  const contact=targets[0]==='--contact';
  if(contact){
    if(!commerce || plan.presentation!=='tabletop' || plan.layouts.length!==1 ||
        targets.length!==2 || targets[1]!=='1') throw Error('落点检查仅适用于已合成的套图桌拍。');
    const layout=plan.layouts[0];
    if(!Array.isArray(layout) || layout.length!==3 || !layout.every(Number.isFinite) ||
       layout[1]<=0 || layout[1]>100 || layout[2]<=0 || layout[2]>2*Math.min(layout[0],100-layout[0]))
      throw Error('Invalid tabletop placement');
    if(!isDeepStrictEqual(JSON.parse(requireFile(path.join(root,'layout-check.json'))),binding))
      throw Error('Layout check mismatch');
    targets.shift();
  }
  if (targets[0]==='--blend') {plan.blend=true;targets.shift()}
  if(plan.blend && plan.presentation && plan.presentation!=='tabletop')
    throw Error('场景融合仅支持桌拍。');
  const proofs = targets.length===1 && targets[0]==='--proofs';
  const preview = proofs || !targets.length;
  const rows = preview ? plan.layouts.map((_,i)=>i+1) : targets.map(Number);
  if (!rows.length || rows.some(i=>!Number.isSafeInteger(i)||i<1||i>plan.layouts.length) || new Set(rows).size!==rows.length)
    throw Error('Invalid shot numbers');
  // Never execute the workspace copy of the HTML or any commands from the preview.
  const url = pathToFileURL(path.join(__dirname,'studio.html')).href;
  const pageHtml = requireFile(path.join(__dirname,'studio.html')).toString()
    .replace('/*FUSION*/',()=>requireFile(path.join(__dirname,'fusion.js')).toString())
    .replace('/*PLAN*/null',()=>JSON.stringify(plan).replaceAll('<','\\u003c'));
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try {
    const page = await browser.newPage({offline:true});
    await page.route(url, route=>route.fulfill({contentType:'text/html',body:pageHtml}));
    await page.goto(url);
    await page.setInputFiles('#source',source);
    const status = async () => {
      const notice=page.locator('#quality');
      return await page.locator('#status').textContent() +
        (await notice.isVisible() ? await notice.textContent() : '');
    };
    const ready = async () => {
      await page.waitForFunction(()=>!document.getElementById('status').textContent.startsWith('正在'));
      if (await page.locator('#status.error').count()) throw Error(await page.locator('#status').textContent());
    };
    await ready();
    const proofDir=proofs ? fs.mkdtempSync(path.join(root,'preflight-')) : null;
    for(const i of rows) {
      await page.selectOption('#shot',String(i-1));
      await ready();
      const n = String(i).padStart(2,'0');
      if(preview) {
        if(proofs) {
          const proof = path.join(proofDir,n+'.png');
          const bytes = await page.locator('#frame').screenshot();
          fs.writeFileSync(proof,bytes,{flag:'wx',mode:0o600});
          console.log(proof);
        }
        if(commerce && proofs){
          const check = path.join(root,'layout-check.json');
          if(fs.existsSync(check)){
            if(requireFile(check).toString()!==JSON.stringify(binding)) throw Error('Layout check mismatch');
          } else fs.writeFileSync(check,JSON.stringify(binding),{flag:'wx',mode:0o600});
        }
        console.log(n,await status());
        continue;
      }
      const bg = childDir(root,'backgrounds');
      const name = n+'.'+plan.ext;
      const bytes = requireFile(path.join(bg,name));
      const state = JSON.parse(requireFile(path.join(childDir(bg,'.image-batch'),hash(name)+'.json')));
      const expected = series.plan.items[i-1];
      if(expected.output!==name || !expected.signature || state.signature!==expected.signature ||
         state.phase!=='complete'||state.sha256!==hash(bytes)) throw Error('Background receipt mismatch');
      if(contact){
        const proof=JSON.parse(requireFile(path.join(root,'product-01.json')));
        const image=hash(requireFile(path.join(root,'product-01.png')));
        if(!state.order || image===state.sha256 ||
           !isDeepStrictEqual(proof,{...binding,order:state.order,background:state.sha256,image}))
          throw Error('Composite receipt mismatch');
      }
      await page.setInputFiles('#files',{name,mimeType:plan.ext==='png'?'image/png':'image/jpeg',buffer:bytes});
      await ready();
      if(await page.isDisabled('#save')) throw Error('No verified background');
      let info;
      if(contact){
        info=await page.locator('canvas').evaluate(c=>JSON.parse(c.dataset.contact));
        if(info.proposed===null){
          console.log(JSON.stringify({...info,sha256:null}));
          return;
        }
        await page.evaluate(()=>render(true));
        await ready();
        if(await page.isDisabled('#save') ||
           !isDeepStrictEqual(info, await page.locator('canvas').evaluate(c=>JSON.parse(c.dataset.contact))))
          throw Error('Placement changed during contact check');
      }
      if(plan.blend){
        const stats=await page.locator('canvas').getAttribute('data-fusion');
        if(!stats) throw Error('Scene blend unavailable');
        console.log(n,'placement',stats);
        const info=JSON.parse(stats);
        if(info.edge===null || info.uncertain) console.warn(n,await page.locator('#status').textContent());
      }
      if(!contact && await page.isVisible('#quality')) console.warn(n,await page.locator('#quality').textContent());
      const png = await page.locator('canvas').evaluate(c=>c.toDataURL('image/png'));
      if(!png.startsWith('data:image/png;base64,')) throw Error('Canvas export failed');
      const dest = path.join(root,(plan.blend?'blend-':'product-')+n+'.png');
      const output=Buffer.from(png.split(',')[1],'base64');
      if(contact){
        const candidate=path.join(root,'contact-01.png');
        if(fs.existsSync(candidate)){
          if(!requireFile(candidate).equals(output)) throw Error('已有落点校正版与本次结果不同，请核对原文件。');
        } else fs.writeFileSync(candidate,output,{flag:'wx',mode:0o600});
        console.log(JSON.stringify({...info,sha256:hash(output)}));
        return;
      }
      if(commerce){
        const proof=path.join(root,'product-'+n+'.json');
        const receipt=JSON.stringify({...binding,order:state.order,background:state.sha256,image:hash(output)});
        if(fs.existsSync(proof)){
          if(requireFile(proof).toString()!==receipt) throw Error('Composite receipt mismatch');
        } else fs.writeFileSync(proof,receipt,{flag:'wx',mode:0o600});
      }
      fs.writeFileSync(dest,output,{flag:'wx',mode:0o600});
      console.log(n,'saved',dest);
    }
  } finally {await browser.close()}
}
main(process.argv.slice(2)).catch(error=>{console.error(error.message);process.exitCode=1});
