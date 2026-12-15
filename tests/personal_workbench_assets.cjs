// Local, generated QA images: no real receipt or site photograph is needed.
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const [destination, executablePath] = process.argv.slice(2);
if (!destination || !executablePath) throw new Error("Usage: personal_workbench_assets.cjs NEW_DIRECTORY CHROMIUM");
const out = path.resolve(destination);
fs.mkdirSync(out, { mode: 0o700 });
const receipt = scale => '<html lang="ru"><meta charset="utf-8"><body style="margin:0;background:white;padding:' + (scale ? 56 : 48) + 'px">'
  + '<section style="font:42px/1.5 Arial,sans-serif;color:black">'
  + '<header style="font-weight:bold">Магазин: Север</header><div>Чек № 901923</div><div>Дата: 15.12.2026</div>'
  + '<div style="border-top:3px solid #333;margin-top:26px;padding-top:8px">ИТОГО 246.00 BYN</div></section>';
const site = '<html lang="ru"><meta charset="utf-8"><body style="margin:0;background:#fff">'
  + '<svg xmlns="http://www.w3.org/2000/svg" width="760" height="520" viewBox="0 0 760 520">'
  + '<rect width="760" height="520" fill="#e4e8ee"/><rect x="40" y="80" width="680" height="385" fill="#c8d0d5" stroke="#274356" stroke-width="5"/>'
  + '<rect x="90" y="140" width="200" height="255" fill="#eaf6ff" stroke="#274356" stroke-width="5"/>'
  + '<rect x="375" y="140" width="270" height="255" fill="#eee" stroke="#274356" stroke-width="5"/>'
  + '<path d="M500 140v255M375 255h270" stroke="#274356" stroke-width="5"/>'
  + '<text x="40" y="52" font-family="Arial" font-size="32" fill="#172a34">Пилот · вымышленный объект</text>'
  + '<text x="113" y="272" font-family="Arial" font-size="26" fill="#172a34">щит</text>'
  + '<text x="518" y="230" font-family="Arial" font-size="26" fill="#172a34">окно</text>'
  + '</svg></body>';
(async () => {
  const browser = await chromium.launch({ executablePath });
  const context = await browser.newContext({serviceWorkers:"block"});
  await context.route("**/*", route => route.abort());
  try {
    const page = await context.newPage();
    for (const [file, w, h, html] of [
      ["Чек — Север.png", 800, 440, receipt(false)],
      ["Чек — Север повтор.png", 842, 475, receipt(true)],
      ["Объект — Север.png", 760, 520, site],
    ]) {
      await page.setViewportSize({width:w,height:h});
      await page.setContent(html);
      await page.screenshot({path:path.join(out,file), animations:"disabled"});
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
