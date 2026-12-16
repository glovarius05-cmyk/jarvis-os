// Real loopback browser, explicit confirmation and a downloadable ODS on a fresh synthetic fixture.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

async function check() {
  const [port, directory, executablePath, scenario, audioFile] = process.argv.slice(2);
  assert.ok(!scenario || ["amount-review","comma-review"].includes(scenario));
  if (audioFile) assert.ok(scenario === "amount-review" && fs.existsSync(audioFile));
  assert.ok(/^\d{4,5}$/.test(port));
  const base = "http://127.0.0.1:" + port;
  const fixture = JSON.parse(fs.readFileSync(path.join(directory, "fixture.json"), "utf8"));
  assert.equal(fixture.port, Number(port));
  const health = await fetch(base + "/api/health", { redirect: "error" });
  assert.equal(health.headers.get("X-Personal-Row-QA"), fixture.marker, "Use isolated personal_voice_row_qa.py");

  const browser = await chromium.launch({ executablePath, ...(audioFile && {args:[
    "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture="+path.resolve(audioFile)+"%noloop",
  ]}) });
  const context = await browser.newContext({ serviceWorkers: "block", locale: "ru-RU", viewport: {width: 1400, height: 920} });
  const page = await context.newPage();
  const confirms = [], previews = [], stt = [], outbound = [], unexpected = [], errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await context.route("**/*", route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin !== base) {
      outbound.push(url.origin);
      return route.abort();
    }
    if (req.method() === "POST") {
      if (url.pathname.endsWith("/rows/confirm")) confirms.push(req.postDataJSON());
      else if (url.pathname.endsWith("/rows/preview")) previews.push(req.postDataJSON());
      else if (url.pathname.endsWith("/stt-base64") && audioFile) {
        const data = req.postDataJSON();
        stt.push({localOnly:data.local_only,purpose:data.purpose});
      } else if (url.pathname.startsWith("/api/chat") || url.pathname.endsWith("/stt-base64")) unexpected.push(url.pathname);
    }
    return route.continue();
  });
  page.setDefaultTimeout(15000);
  const modal = page.getByRole("dialog", {name:"Строка из заметки"});
  const select = modal.getByRole("combobox",{name:"Валюта",exact:true});
  const buttons = name => modal.getByRole("button",{name,exact:true});
  const readWorkbook = async () => {
    const response = await page.request.get(base+"/api/brain/rows/calc.ods");
    return response.status()===404 ? null : await response.body();
  };
  try {
    await page.goto(base,{waitUntil:"domcontentloaded"});
    let noteIndex = 0;
    const show = async (text) => {
      if (text) {
        await page.getByRole("button",{name:"Второй мозг",exact:true}).click();
        const title = "CurrencyFixture" + ++noteIndex;
        await page.getByRole("button",{name:"Новая заметка",exact:true}).click();
        await page.getByLabel("Название заметки").fill(title);
        await page.getByLabel("Текст заметки").fill(text);
        const created = page.waitForResponse(r => r.url().includes("/api/brain/notes") && r.request().method() === "POST");
        await page.locator("form").filter({has:page.getByLabel("Текст заметки")}).getByRole("button",{name:"Сохранить"}).click();
        const response = await created;
        assert.ok(response.ok());
        const { path: notePath } = await response.json();
        await page.locator('button[title="'+notePath+'"]').click();
      } else {
        await page.getByRole("button",{name:"Локальная диктовка",exact:true}).click();
      }
      await page.getByRole("button",{name:"В таблицу",exact:true}).click();
      await modal.waitFor();
    };
    assert.equal(await readWorkbook(),null,"Run only with a fresh output workbook");

    if (scenario === "amount-review" || scenario === "comma-review") {
      const comma = scenario === "comma-review";
      const rawAmount = comma ? "15, 685" : "150-285";
      const confirmedAmount = comma ? "15685" : "150285";
      // Reproduce the structured transcription with a fictional customer name.
      const rawDate = comma ? "пятнадцатый ноль восьмое двадцать восьмое" : "14 декабря 2027 года";
      const shownDate = comma ? "15.08.2028" : "14.12.2027";
      const isoDate = comma ? "2028-08-15" : "2027-12-14";
      const observed = "Клиент Тест Моторс, дата "+rawDate+", в сумма "+rawAmount+", валюта белорусские рубли.";
      if (audioFile) {
        await show("");
        await buttons("Диктовать строку").click();
        await buttons("Остановить запись").waitFor();
        await page.waitForTimeout(15500);
        const [response] = await Promise.all([
          page.waitForResponse(r=>r.url().endsWith("/api/voice/stt-base64"),{timeout:90000}),
          buttons("Остановить запись").click(),
        ]);
        assert.ok(response.ok());
        const raw=(await response.json()).text;
        assert.match(raw,/150|сто пятьдесят/iu);
        assert.match(raw,/285|двести восемьдесят пять/iu);
        console.log("Offline STT of the full synthetic phrase:",raw);
        const transcript=modal.getByLabel("Распознанный текст");
        await transcript.waitFor();
        assert.equal(await transcript.inputValue(),raw.trim());
        assert.deepEqual(previews,[]);
        assert.deepEqual(confirms,[]);
        assert.deepEqual(stt,[{localOnly:true,purpose:"spreadsheet_row"}]);
        await transcript.fill(observed);
        await buttons("Обновить поля из текста").click();
      } else {
        await show(observed);
      }
      const field = name => modal.getByRole("textbox",{name,exact:true});
      assert.equal(await field("Клиент").inputValue(),"Тест Моторс");
      assert.equal(await field("Дата").inputValue(),shownDate);
      assert.equal(await select.inputValue(),"BYN");
      assert.equal(await field("Сумма").inputValue(),rawAmount);
      const check = buttons("Проверить строку");
      await modal.getByText(/похоже на диапазон|разделять тысячи/i).first().waitFor();
      assert.equal(await check.isEnabled(),false);
      assert.equal(await buttons("Подтвердить запись").count(),0);
      assert.deepEqual(previews,[]);
      assert.deepEqual(confirms,[]);
      assert.equal(await readWorkbook(),null);
      await modal.screenshot({path:path.join(directory,"неоднозначная-сумма.png")});

      // An explicitly entered number is not a software interpretation of the range.
      assert.equal(await field("Сумма").getAttribute("aria-invalid"),"true");
      await buttons("Исправить сумму").click();
      assert.ok(await field("Сумма").evaluate(node=>document.activeElement===node &&
        node.selectionStart===0 && node.selectionEnd===node.value.length));
      if (comma) {
        await buttons(/Да, 15\s685/u).click();
        assert.equal(await field("Сумма").inputValue(), confirmedAmount);
        assert.deepEqual(previews,[]);
        assert.deepEqual(confirms,[]);
        assert.equal(await readWorkbook(),null);
      } else {
        await field("Сумма").fill(confirmedAmount);
      }
      const keepDate=buttons("Оставить "+shownDate);
      if (await keepDate.isVisible()) await keepDate.click();
      await check.click();
      const confirm = buttons("Подтвердить запись");
      await confirm.waitFor();
      assert.deepEqual(await modal.locator("tbody td").allTextContents(),["Тест Моторс",isoDate,confirmedAmount,"BYN"]);
      assert.equal(previews[0].fields.amount,confirmedAmount);
      assert.deepEqual(confirms,[]);
      assert.equal(await readWorkbook(),null);
      await modal.screenshot({path:path.join(directory,"явно-введенная-сумма.png")});
      await confirm.dblclick();
      await modal.getByText("Записана одна строка.",{exact:true}).waitFor();
      assert.equal(confirms.length,1);
      assert.equal(confirms[0].confirmed,true);
      assert.equal(confirms[0].fields.amount,confirmedAmount);
      const [file] = await Promise.all([page.waitForEvent("download"),modal.getByRole("link",{name:"Скачать .ods"}).click()]);
      await file.saveAs(path.join(directory,"amount-reviewed.ods"));
      assert.deepEqual(fs.readFileSync(path.join(directory,"amount-reviewed.ods")),await readWorkbook());
      assert.deepEqual(outbound,[]);
      assert.deepEqual(unexpected,[]);
      assert.deepEqual(errors,[]);
      console.log("PASS ambiguous "+rawAmount+" blocked; "+confirmedAmount+" previewed, then one confirmed ODS write");
      return;
    }

    // An ambiguous or mixed phrase is never silently converted. Manual choice
    // is available and still does not write a row.
    for (const [index, raw] of ["рубли","RUB; валют EUR","EUR; рубли","BYN; EUR и USD"].entries()) {
      await show("Клиент Аварийное испытание, дата 14.12.2026, сумма 100, валюта "+raw);
      await select.waitFor();
      assert.deepEqual(new Set(await select.locator("option").evaluateAll(opts=>opts.map(opt=>opt.value))), new Set(["","BYN","RUB","USD","EUR","PLN"]));
      assert.equal(await select.inputValue(),"",raw);
      const checkNow = buttons("Проверить строку");
      if (await checkNow.isEnabled()) await checkNow.click();
      assert.equal(await buttons("Подтвердить запись").count(),0);
      if (index===0) await select.selectOption("BYN");
      assert.equal(await readWorkbook(),null);
      assert.equal(confirms.length,0);
      await buttons("Отмена").click();
      await modal.waitFor({state:"hidden"});
    }

    const examples = [
      ["BYN","Крент Юг, дата 14 декабря 2026 года, сумма 100 валюта белоруски рубли.","Юг",100],
      ["RUB","Клиент Север, дата 14.12.2026, сумма 101, валюта российский рубль.","Север",101],
      ["USD","Клиент Маяк, дата 14.12.2026, сумма 102, валюта долларов США.","Маяк",102],
      ["EUR","Клиент Липа, дата 14.12.2026, сумма 103, валюта евро.","Липа",103],
      ["PLN","Клиент Бор, дата 14.12.2026, сумма 104, валюта польских злотых.","Бор",104],
    ];

    for (const [i,[code, phrase, name, amount]] of examples.entries()) {
      const before = await readWorkbook();
      await show(phrase);
      assert.equal(await select.inputValue(),code);
      assert.equal(await modal.getByRole("textbox",{name:"Клиент",exact:true}).inputValue(),name);
      assert.equal(await modal.getByRole("textbox",{name:"Сумма",exact:true}).inputValue(),String(amount));
      await buttons("Проверить строку").click();
      const commit = buttons("Подтвердить запись");
      await commit.waitFor();
      assert.deepEqual(await modal.locator("tbody td").allTextContents(),[name,"2026-12-14",String(amount),code]);
      assert.deepEqual(await readWorkbook(),before);
      assert.equal(confirms.length,i);
      if (i===0) await modal.screenshot({path:path.join(directory,"проверка-валюты-BYN.png")});
      await commit.dblclick();
      await modal.getByText("Записана одна строка.",{exact:true}).waitFor();
      assert.equal(confirms.length,i+1);
      assert.equal(confirms[i].fields.currency,code);
      assert.equal(confirms[i].confirmed,true);
      assert.notDeepEqual(await readWorkbook(),before);
      if (i===4) {
        const [file] = await Promise.all([page.waitForEvent("download"),modal.getByRole("link",{name:"Скачать .ods"}).click()]);
        await file.saveAs(path.join(directory,"currency-rows.ods"));
        assert.deepEqual(fs.readFileSync(path.join(directory,"currency-rows.ods")),await readWorkbook());
      }
      await buttons("Закрыть").click();
      await modal.waitFor({state:"hidden"});
      console.log("PASS",code,"selection and exact preview, no workbook change before confirm, one confirmed write");
    }

    assert.deepEqual(outbound,[]);
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(errors,[]);
    console.log("PASS five supported currency values, manual selector, ambiguous rubles not auto-guessed; no cloud or chat");
  } catch (error) {
    await page.screenshot({path:path.join(directory,"currency-qa-error.png")});
    throw error;
  } finally {
    await browser.close();
  }
}

check().catch(error=>{ console.error(error); process.exitCode=1; });
