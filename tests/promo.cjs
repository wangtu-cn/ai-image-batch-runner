// Run against the installed offline examples or pass an extracted examples/promo directory.
// Stub both paths through the Clipboard API. No interaction with the system clipboard.
'use strict';
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const root = path.resolve(process.argv[2] || path.join(__dirname, '../skills/ai-image-batch-runner/examples/promo'));
const start = pathToFileURL(path.join(root, 'index.html')).href;
const gallery = new URL('../gallery/index.html', start).href;
const titles = ['柠檬海港','日食腕表','潮线追光','末班车的余光','无花果可颂','一束祖母绿',
                '雨后赤陶','天光之庭','最后一班飞船','潮汐 03','纸鹤入云','春山有信'];

async function check(browser, width) {
  const mobile = width < 740;
  const context = await browser.newContext({
    offline: true, viewport: {width, height: mobile ? 844 : 880}, isMobile: mobile, hasTouch: mobile
  });
  const errors = [];
  context.on('page', page => page.on('pageerror', e => errors.push(e.message)));
  context.on('request', request => {
    if (!request.url().startsWith('file:') || request.method() !== 'GET') errors.push(request.url());
  });
  context.on('requestfailed', request => errors.push(request.url()));
  await context.addInitScript(denied => {
    Object.defineProperty(navigator, 'clipboard', {value: {writeText: async text => {
      if (denied) throw Error('blocked');
      window.copied = text;
    }}});
  }, mobile);

  const page = await context.newPage();
  await page.goto(start);
  await page.click('nav a[href="../gallery/index.html"]');
  await page.waitForURL(gallery, {waitUntil: 'load'});
  assert.equal(page.url(), gallery);
  assert.equal(await page.locator('button.card').count(), 11);
  await page.click('#promo');
  await page.waitForURL(start, {waitUntil: 'load'});
  assert.equal(page.url(), start);
  const shots = await page.evaluate(() => window.promoShots);
  assert.deepEqual(shots.map(s => s.title), titles);
  const frames = page.locator('#shots button');
  assert.equal(await frames.count(), 12);
  await page.locator('main img').evaluateAll(imgs => Promise.all(imgs.map(i => i.decode())));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  assert.equal(await frames.evaluateAll(buttons => buttons.filter(b => b.offsetTop === buttons[0].offsetTop).length),
    mobile ? 2 : 4);

  async function copy(key, expected) {
    await page.click('[data-copy="'+key+'"]');
    const result = await page.evaluate(fallback => fallback ? getSelection().toString() : window.copied, mobile);
    assert.equal(result, expected);
    const note = page.locator('#'+key).locator('..').locator(':scope > [role=status]');
    assert.match(await note.textContent(), mobile ? /手动复制/ : /已复制/);
    if (mobile) assert(await note.evaluate(el => {
      const box = el.getBoundingClientRect();
      return box.top >= 0 && box.bottom <= innerHeight && el.contains(document.elementFromPoint(box.left+2, box.top+2));
    }), 'Manual copy instructions must stay in view');
  }

  await frames.first().click();
  for (const [index, shot] of shots.entries()) {
    const id = String(index+1).padStart(2, '0');
    assert.equal(shot.id, id);
    const frame = frames.nth(index);
    const size = ['03','06','08','11'].includes(id) ? '2160x3840' : '2400x3456';
    assert.equal(shot.size, size);
    assert.equal(await page.textContent('#spec'), 'gpt-image-2.6-sunburst · max · '+size.replace('x',' × ')+' px');
    const ratio = await frame.locator('img').evaluate(i => i.width/i.height);
    const [w,h] = size.split('x').map(Number);
    assert(Math.abs(ratio-w/h)<0.01, 'Preview aspect ratio for shot '+id);
    assert.equal(await frame.locator('.num').textContent(), id);
    assert.equal(await frame.locator('b').textContent(), shot.title);
    assert.equal(await frame.locator('img').getAttribute('src'), shot.preview);
    assert.equal(await page.textContent('#title'), shot.title);
    assert.equal(await page.textContent('#counter'), id+' / 12');
    assert.equal(await page.getAttribute('#art', 'src'), shot.preview);
    assert.equal(await page.getAttribute('#view', 'href'), shot.preview);
    await page.locator('#art').evaluate(img => img.decode());
    assert.equal(await page.textContent('#prompt'), shot.prompt);
    assert.equal(await page.textContent('#method'), shot.method);
    assert.equal(await page.textContent('#instruction'), shot.instruction);
    assert.match(shot.instruction, /计费|收费/);
    assert.match(await page.textContent('#billing'), /不保证逐像素一致/);
    assert(await page.locator('dialog').evaluate(el => el.scrollWidth === el.clientWidth));
    assert(await page.isHidden('#transfer'));
    assert.deepEqual(await page.locator('dialog [role=status]').allTextContents(), ['', '']);
    await copy('instruction', shot.instruction);
    await copy('prompt', shot.prompt);
    await page.click('#swap summary');
    assert(await page.isVisible('#transfer'));
    assert.equal(await page.textContent('#transfer'), shot.transfer);
    assert(shot.transfer.includes('第 '+id+' 镜《'+shot.title+'》'));
    assert(shot.transfer.includes(size));
    assert.match(shot.transfer, /商品原图做 1 张.*上传这张原图.*按账户计费/);
    await copy('transfer', shot.transfer);
    assert.equal(await page.textContent('aside > [role=status]'), '');
    assert(await page.locator('dialog').evaluate(el => el.scrollWidth === el.clientWidth));
    if (mobile) await page.click('#next');
    else await page.keyboard.press('ArrowRight');
  }
  assert.equal(await page.textContent('#title'), titles[0]);
  await page.click('#prev');
  assert.equal(await page.textContent('#title'), titles[11]);
  await page.click('#swap summary');
  assert(await page.isVisible('#swap p'));
  await page.keyboard.press('Escape');
  assert(await page.isHidden('dialog'));
  await frames.nth(2).click();
  assert.equal(await page.textContent('#title'), titles[2]);
  assert(await page.isHidden('#swap p'));
  await page.click('#close');

  await page.click('nav a[href="#edits"]');
  await copy('dress', '用星途 AI，按宣传片服装三拍，给我附的服装原图做平铺、挂拍、成年模特上身各一张，共 3 张。Sunburst max，2400×3456，按账户计费。');
  await copy('perfume', '用星途 AI，按宣传片香水四格，为我附的商品换四种场景，排成一张四宫格。Sunburst max，2400×3456，按账户计费。');
  await context.close();
  assert.deepEqual(errors, []);
}

async function test() {
  const browser = await chromium.launch({channel:'chrome'});
  try {
    for (const width of [1240, 390, 320]) await check(browser, width);
    console.log('OK · offline promo, 12 shots, 1240px/390px/320px, navigation, copy, product transfer, manual fallback, edits and gallery');
  } finally {
    await browser.close();
  }
}
test().catch(e => { console.error(e); process.exitCode = 1 });
