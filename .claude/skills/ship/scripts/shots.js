// Screenshot every view at the two required sizes and report page errors and overflow.
// usage: NODE_PATH=~/code/shots/node_modules node shots.js <url> <outdir>
const { chromium } = require('playwright');
(async () => {
  const [url, out] = process.argv.slice(2);
  if (!url || !out) { console.error('usage: shots.js <url> <outdir>'); process.exit(2); }
  const browser = await chromium.launch();
  let bad = 0;
  for (const [w, h] of [[1920, 950], [2560, 1080]]) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(7000);
    const snap = async (name) => {
      await page.waitForTimeout(900);
      await page.screenshot({ path: `${out}/${name}-${w}.png` });
      const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, sh: document.documentElement.scrollHeight, w: innerWidth, h: innerHeight }));
      const over = o.sw > o.w + 1 || o.sh > o.h + 1;
      if (over) bad++;
      console.log(`${name} ${w}x${h}: ${over ? 'OVERFLOW ' + JSON.stringify(o) : 'fits'}`);
    };
    const on = (cls) => page.evaluate((c) => document.body.classList.contains(c), cls);
    if (!(await on('engine-on'))) await page.click('#engine-toggle');
    await page.click('#en-views [data-v="net"]');
    await snap('engine');
    await page.click('#en-views [data-v="research"]');
    await snap('research');
    await page.click('#en-views [data-v="net"]');
    await page.click('#engine-toggle');            // back to the guild hall
    await snap('guild');
    await page.click('#engine-toggle');            // leave the page on the default view
    if (errors.length) { bad++; console.log(`page errors at ${w}: ${JSON.stringify(errors.slice(0, 5))}`); }
    else console.log(`no page errors at ${w}`);
    await page.close();
  }
  await browser.close();
  process.exit(bad ? 1 : 0);
})();
