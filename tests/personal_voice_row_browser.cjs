// Synthetic loopback-only QA. Requires a *fresh* Personal server, fake-mic WAV and Playwright.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

async function check() {
  const [port, audio, destination, executablePath, scenario] = process.argv.slice(2);
  assert.ok(!scenario || ["spoken-100","year-review","financial-scale","sheets-only"].includes(scenario));
  const sheetsOnly = scenario === "sheets-only";
  const words = scenario === "spoken-100";
  const yearReview = scenario === "year-review";
  const scale = scenario === "financial-scale";
  const currentYear = new Date().getFullYear();
  assert.ok(/^\d{4,5}$/.test(port) && (sheetsOnly || fs.existsSync(audio)) && fs.statSync(destination).isDirectory());
  const base = "http://127.0.0.1:" + port;
  const fixture = JSON.parse(fs.readFileSync(path.join(destination, "fixture.json"), "utf8"));
  assert.equal(fixture.port, Number(port));
  if (sheetsOnly) assert.equal(fixture.mock, true, "Sheets-only QA requires --mock-google");
  const checkMarker = await fetch(base + "/api/health", { redirect: "error" });
  assert.equal(checkMarker.headers.get("X-Personal-Row-QA"), fixture.marker, "Use tests/personal_voice_row_qa.py");
  const browser = await chromium.launch({ executablePath, args: sheetsOnly ? [] : [
    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + path.resolve(audio) + "%noloop",
  ] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1024 }, locale: "ru-RU" });
  const writeRequests = [], outbound = [], audioRequests = [], pageErrors = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  page.setDefaultTimeout(12000);
  try {
    await page.route("**/*", route => {
      const r = route.request(), url = new URL(r.url());
      if (url.origin !== base) {
        outbound.push(url.origin); return route.abort();
      }
      if (url.pathname === "/api/voice/stt-base64") {
        const stt = r.postDataJSON();
        audioRequests.push({local_only:stt.local_only,purpose:stt.purpose});
      }
      if (url.pathname.endsWith("/rows/confirm")) writeRequests.push(r.postDataJSON());
      return route.continue();
    });
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Локальная диктовка", exact: true }).click();
    const open = page.getByRole("button", { name: "В таблицу", exact: true });
    const dialog = page.getByRole("dialog", { name: "Строка из заметки" });
    const btn = name => dialog.getByRole("button", { name, exact: true });
    const input = name => dialog.getByRole(name === "Валюта" ? "combobox" : "textbox", { name, exact: true });
    const preview = () => btn("Проверить строку").click();
    const confirm = btn("Подтвердить запись");
    const download = () => page.request.get(base + "/api/brain/rows/calc.ods");
    assert.equal((await download()).status(), 404, "Only run this test in a fresh isolated instance");
    const names = ["Клиент", "Дата", "Сумма", "Валюта"];
    if (sheetsOnly) {
      await checkGoogle();
      assert.deepEqual(outbound, []);
      assert.deepEqual(pageErrors, []);
      return;
    }
    await open.click();
    await input("Клиент").fill("Отмена");
    await input("Сумма").fill("текст");
    await input("Валюта").selectOption("EUR");
    await preview();
    await dialog.getByText(/Проверьте дату/).waitFor();
    await dialog.getByText(/Укажите положительную сумму/).waitFor();
    assert.equal(await confirm.count(), 0);
    await input("Дата").fill("15.12.2026");
    await input("Сумма").fill("123");
    await preview();
    await confirm.waitFor();
    await btn("Отмена").click();
    assert.equal(writeRequests.length, 0);
    assert.equal((await download()).status(), 404);
    console.log("PASS mandatory date, bad amount, cancellation after valid preview: zero writes");
    await open.click();
    await btn("Диктовать строку").click();
    await btn("Остановить запись").waitFor();
    // Capture the entire nine-second synthetic recording and final silence.
    await page.waitForTimeout(scale ? 14500 : 10000);
    const captured = page.waitForResponse(r => r.url().endsWith("/api/voice/stt-base64"), { timeout: 60000 });
    await btn("Остановить запись").click();
    const response = await captured;
    assert.equal(response.status(), 200);
    const { text } = await response.json();
    console.log("STT:", text);
    assert.ok(text.trim().length > 10);
    const transcript=dialog.getByLabel("Распознанный текст");
    await transcript.waitFor();
    assert.equal(await transcript.inputValue(),text.trim());
    await dialog.getByText(/Распознавание может ошибиться в имени или годе/).waitFor();
    const actual = await Promise.all(names.map(name => input(name).inputValue()));
    console.log("Draft from recording:", JSON.stringify(actual));
    assert.ok(actual.filter(Boolean).length >= 2);
    if (yearReview) {
      assert.deepEqual(actual.slice(1),["14.12.2026","100","RUB"]);
      console.log("PASS installed offline Base heard the actual spoken year 2026 before simulated correction");
    }
    assert.deepEqual(audioRequests, [{local_only:true, purpose:"spreadsheet_row"}]);
    if (scale) {
      assert.deepEqual(actual.slice(1,3),["12.10.2027","158000"]);
      assert.ok(["","BYN"].includes(actual[3]));
      console.log("PASS actual local Base speech gives an explicit year and full amount");
    }
    const desired = scale ? ["Север", "12.10.2027", "158000", "BYN"]
      : yearReview ? ["юг", "14.12.2016", "100", "RUB"]
      : words ? ["юг", "15.12.2006", "100", "RUB"] : ["Север", "15.12.2026", "125", "EUR"];
    if (words || yearReview || scale) {
      // Keep real STT evidence above. Separately reproduce the exact wording that
      // exposed the parser issue, independent of transcription numerals/commas.
      const exact = scale
        ? "Крент Север, дата 12 октября 2027 года, сумма 158 тысяч, колонка валюта белорусские рубли."
        : yearReview ? "Клиент, юг, дата, 14 декабря 2016 года, сумма, сто, валюта, российский рубль."
        : "Клиент, юг, дата, 15 декабря 2006 года, сумма, сто, валюта, российский рубль.";
      if ((await transcript.inputValue()) !== exact) {
        await transcript.fill(exact);
        assert.equal(await btn("Проверить строку").isEnabled(), false);
        await btn("Обновить поля из текста").click();
      }
      assert.deepEqual(await Promise.all(names.map(name => input(name).inputValue())),desired);
      assert.equal(writeRequests.length,0);
      assert.equal(await confirm.count(),0);
      console.log(scale ? "PASS exact screenshot phrase: 158 тысяч -> 158000, 2027 unchanged, no write"
        : "PASS verbatim screenshot phrase: spoken сто -> 100, explicitly captured year unchanged, no write");
      if (scale) {
        const keep = btn("Оставить 12.10.2027");
        if (await keep.isVisible()) await keep.click();
        assert.equal(await input("Дата").inputValue(),"12.10.2027");
      } else if (yearReview) {
        assert.equal((await download()).status(),404);
        await btn("Оставить 14.12.2016").waitFor();
        assert.equal(await btn("Проверить строку").isEnabled(),false);
        await dialog.screenshot({ path: path.join(destination, "date-review.png") });
        await btn("Поставить 14.12."+currentYear).click();
        assert.equal(await input("Дата").inputValue(),"14.12."+currentYear);
        assert.equal(writeRequests.length,0);
        assert.equal((await download()).status(),404);
        console.log("PASS 2016 kept until explicit date choice; using current year changes only the draft");
      } else {
        const keepHistorical = btn("Оставить 15.12.2006");
        if (await keepHistorical.isVisible()) await keepHistorical.click();
        assert.equal(await input("Дата").inputValue(),"15.12.2006");
      }
    } else {
      for (const [i, name] of names.entries()) if (actual[i] !== desired[i]) {
        if (name === "Валюта") await input(name).selectOption(desired[i]);
        else await input(name).fill(desired[i]);
        console.log("Manual edit:", name);
      }
    }
    await dialog.getByRole("combobox", { name: /^Колонка A/ }).selectOption("date");
    await preview();
    await confirm.waitFor();
    const before = await dialog.locator("tbody td").allTextContents();
    assert.deepEqual(before, scale ? ["2027-10-12","Север","158000","BYN"]
      : yearReview ? [currentYear+"-12-14","юг","100","RUB"]
      : words ? ["2006-12-15", "юг", "100", "RUB"] : ["2026-12-15", "Север", "125", "EUR"]);
    assert.match(await dialog.innerText(), /Jarvis-Test\.ods/);
    assert.equal((await download()).status(), 404);
    await dialog.screenshot({ path: path.join(destination, "preview.png") });
    await confirm.dblclick();
    await dialog.getByText("Записана одна строка.", { exact: true }).waitFor();
    assert.equal(writeRequests.length, 1);
    assert.equal(writeRequests[0].confirmed, true);
    assert.ok(!JSON.stringify(writeRequests[0]).includes(text));
    const [file] = await Promise.all([page.waitForEvent("download"), dialog.getByRole("link", {name:"Скачать .ods"}).click()]);
    await file.saveAs(path.join(destination, "download.ods"));
    await dialog.screenshot({ path: path.join(destination, "saved.png") });
    console.log("PASS visible preview, re-mapping, no file beforehand, double click → 1 POST, saved, ODS downloaded");
    if (fixture.mock) {
      await btn("Закрыть").click();
      await checkGoogle();
    }
    async function checkGoogle() {
      // Use the actual note creator/reader and the real integration executor.
      // Only the last hop to sheets.googleapis.com is replaced in the Python fixture.
      await page.getByRole("button", {name:"Второй мозг", exact:true}).click();
      await page.getByRole("button", {name:"Новая заметка", exact:true}).click();
      const note = "Клиент Тестовый маяк. Дата 15.12.2026. Сумма 125,50. Валюта EUR.\nВнутреннее: НЕ_ЭКСПОРТИРОВАТЬ";
      await page.getByLabel("Название заметки").fill("DemoRowSheet");
      await page.getByLabel("Текст заметки").fill(note);
      const created = page.waitForResponse(r => r.url().includes("/api/brain/notes") && r.request().method() === "POST");
      await page.locator("form").filter({has:page.getByLabel("Текст заметки")}).getByRole("button",{name:"Сохранить"}).click();
      const notePath = (await (await created).json()).path;
      const noteUrl = base + "/api/brain/file?path=" + encodeURIComponent(notePath);
      const original = await (await page.request.get(noteUrl)).json();
      assert.ok(original.content.includes("НЕ_ЭКСПОРТИРОВАТЬ"));
      await page.locator("button[title]").filter({hasText:"DemoRowSheet"}).first().click();
      await open.click();
      assert.deepEqual(await Promise.all(names.map(name => input(name).inputValue())), ["Тестовый маяк", "15.12.2026", "125,50", "EUR"]);
      await dialog.getByRole("combobox", {name:/^Таблица/}).selectOption("sheets");
      await dialog.getByRole("combobox", {name:/^Аккаунт Google/}).selectOption("test-qa");
      await dialog.getByLabel("Ссылка или ID таблицы").fill("https://docs.google.com/spreadsheets/d/QA-test-id/edit?usp=internal");
      await dialog.getByLabel("Название листа").fill("Пример");
      await preview();
      await confirm.waitFor();
      const journal = path.join(destination, "mock.jsonl");
      assert.equal(fs.existsSync(journal), false);
      assert.ok(!(await dialog.innerText()).includes("НЕ_ЭКСПОРТИРОВАТЬ"));
      await confirm.dblclick();
      await dialog.getByText("Записана одна строка. Диапазон: Пример!A2:D2.", {exact:true}).waitFor();
      assert.equal(writeRequests.length, sheetsOnly ? 1 : 2);
      const calls = fs.readFileSync(journal, "utf8").trim().split("\n").map(v=>JSON.parse(v));
      assert.deepEqual(calls, [{ values: [["Тестовый маяк","2026-12-15",125.5,"EUR"]] }]);
      assert.equal((await (await page.request.get(noteUrl)).json()).sha256, original.sha256);
      console.log("PASS synthetic Obsidian note unchanged; mock Sheets HTTP only one RAW row, no internal text or tracking query");
    }
    assert.deepEqual(outbound, []);
    assert.deepEqual(pageErrors, []);
  } catch (e) {
    console.error("QA diagnostics:", (await page.locator("body").innerText()).slice(-1350), pageErrors, outbound);
    await page.screenshot({ path: path.join(destination, "qa-error.png") });
    throw e;
  } finally {
    await browser.close();
  }
}
check().catch(error => { console.error(error); process.exitCode = 1; });
