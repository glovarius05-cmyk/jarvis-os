const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

async function main() {
  const [port, state, executablePath] = process.argv.slice(2);
  const base = "http://127.0.0.1:" + port;
  const fixture = JSON.parse(fs.readFileSync(path.join(state, "fixture.json"), "utf8"));
  assert.equal(fixture.port, Number(port));
  assert.equal((await fetch(base + "/api/health", { redirect: "error" })).headers.get("X-Personal-Row-QA"), fixture.marker);
  const browser = await chromium.launch({ executablePath });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, locale: "ru-RU" });
    const outside = [], writes = [], errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", route => {
      const request = route.request();
      if (new URL(request.url()).origin !== base) {
        outside.push(request.url());
        return route.abort();
      }
      if (!["GET", "HEAD"].includes(request.method())) writes.push(new URL(request.url()).pathname);
      return route.continue();
    });
    await page.goto(base, { waitUntil: "domcontentloaded" });
    const nav = page.locator("nav").filter({ has: page.getByRole("button", { name: "Локальная диктовка", exact: true }) });
    const item = nav.getByRole("button", { name: "Локальная диктовка", exact: true });
    await item.waitFor();
    assert.equal(await item.locator("xpath=preceding-sibling::*[1]").innerText(), "Второй мозг");
    await item.click();
    const tools = page.getByRole("heading", { name: "Локальная диктовка", exact: true });
    await tools.waitFor();
    await page.getByText("Текст не отправляется в чат", { exact: false }).waitFor();
    for (const [name, dialogName] of [["Работа с заметкой", "Работа с заметкой"], ["В таблицу", "Строка из заметки"]]) {
      await page.getByRole("button", { name: new RegExp("^" + name) }).click();
      const dialog = page.getByRole("dialog", { name: dialogName });
      await dialog.waitFor();
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "hidden" });
    }
    assert.deepEqual(writes, [], "Opening and closing both tools must not make any writes");
    await nav.getByRole("button", { name: "Чат", exact: true }).click();
    const vps = page.getByRole("button", { name: "Только на VPS", exact: true });
    await vps.waitFor();
    for (const oldShortcut of ["Работа с заметкой", "В таблицу"]) {
      assert.equal(await page.getByRole("button", { name: oldShortcut, exact: true }).count(), 0, "Chat shortcut must be gone: " + oldShortcut);
    }
    for (const width of [1440, 850, 390]) {
      await page.setViewportSize({ width, height: 1000 });
      const ratio = await vps.evaluate(button => {
        const parent = button.parentElement;
        const style = getComputedStyle(parent);
        const available = parent.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
        return button.getBoundingClientRect().width / available;
      });
      assert.ok(ratio > .94, "Privacy button must use the available row width: " + ratio);
    }
    await vps.click();
    const privateDialog = page.getByRole("dialog", { name: "Только на VPS" });
    await privateDialog.waitFor();
    await privateDialog.getByRole("button", { name: "Закрыть", exact: true }).click();
    await privateDialog.waitFor({ state: "hidden" });
    assert.deepEqual(outside, []);
    assert.deepEqual(errors, []);
    assert.ok(!writes.some(x => x.includes("chat")), "No test text should go to chat");
    console.log("PASS sidebar order; both local dialogs; no writes; VPS button responsive at three widths and opens private dialog");
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
