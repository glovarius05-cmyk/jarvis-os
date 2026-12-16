// Browser acceptance against a FRESH isolated workbench fixture on this Mac.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

async function main() {
  const [port, directory, images, audio, executablePath, testGroup] = process.argv.slice(2);
  assert.ok(testGroup === undefined || ["knowledge","knowledge-media","estimate-voice","estimate-review","estimate-boundaries","estimate-stale","estimate-prices","receipt","dictation-note"].includes(testGroup));
  assert.ok(/^\d{4,5}$/.test(port) && fs.statSync(directory).isDirectory());
  const base = "http://127.0.0.1:" + port;
  const marker = JSON.parse(fs.readFileSync(path.join(directory, "fixture.json"), "utf8"));
  assert.equal(marker.port, Number(port));
  assert.equal(marker.workbench, true, "Use --workbench and a fresh directory");
  const result = await fetch(base + "/api/health", { redirect: "error" });
  assert.equal(result.headers.get("X-Personal-Row-QA"), marker.marker);

  const browser = await chromium.launch({executablePath, args:[
    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + path.resolve(audio) + "%noloop",
  ]});
  const context = await browser.newContext({ serviceWorkers:"block", locale:"ru-RU", viewport:{width:1450,height:1020} });
  const page = await context.newPage();
  const posted = [], outside = [], errors = [], popups = [];
  context.on("page", newPage => popups.push(newPage));
  page.on("pageerror", err => errors.push(err.message));
  await context.route("**/*", route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin !== base) {
      outside.push(url.origin);
      return route.abort();
    }
    if (req.method() === "POST") {
      posted.push({ path:url.pathname, body:req.postDataJSON() });
    }
    return route.continue();
  });
  page.setDefaultTimeout(20000);
  const button = (name, scope=page) => scope.getByRole("button", {name,exact:typeof name==="string"});
  const open = button("Работа с заметкой");
  const panel = page.getByRole("dialog", {name:"Работа с заметкой"});
  const mode = name => button(name,panel).click();
  const shot = name => panel.screenshot({path:path.join(directory,name+".png")});
  const tasks = async () => {
    const got = await page.request.get(base+"/api/work/tasks");
    assert.ok(got.ok());
    return (await got.json()).tasks;
  };
  const notePath = "wiki/notes/Пилот — Север.md";
  const noteUrl = base+"/api/brain/file?path="+encodeURIComponent(notePath);
  const original = await (await page.request.get(noteUrl)).json();
  assert.match(original.content,/DO_NOT_EXPORT_PRIVATE/);
  const cancel = async () => {
    await page.keyboard.press("Escape");
    if (await button("Выйти без сохранения",panel).isVisible()) await button("Выйти без сохранения",panel).click();
    await panel.waitFor({state:"hidden"});
  };
  const call = (path, trigger) => Promise.all([page.waitForResponse(r => new URL(r.url()).pathname===path,{timeout:90000}),trigger()]);
  const getDownload = async (name,file) => {
    const [download] = await Promise.all([page.waitForEvent("download",{timeout:110000}),button(name,panel).click()]);
    const target = path.join(directory,file);
    await download.saveAs(target);
    return fs.readFileSync(target);
  };
  try {
    await page.goto(base,{waitUntil:"domcontentloaded"});
    await button("Локальная диктовка").click();
    const estimateCase = {
      "estimate-prices":runEstimatePrices, "estimate-review":runEstimateReview, "estimate-boundaries":runEstimateBoundaries, "estimate-stale":runEstimateStale,
    }[testGroup];
    if (estimateCase) {
      await open.click();
      await estimateCase({page,panel,button,shot,call,getDownload,posted,base});
      assert.deepEqual(outside,[]);
      assert.deepEqual(errors,[]);
      assert.deepEqual(popups,[]);
      return;
    }
    if (testGroup === "dictation-note") {
      await open.click();
      await runDictationNote({page,panel,button,shot,getDownload,posted,base});
      assert.deepEqual(outside,[]);
      assert.deepEqual(errors,[]);
      assert.deepEqual(popups,[]);
      return;
    }
    if (testGroup === "receipt") {
      await open.click();
      await runReceipt({page,panel,mode,button,shot,images,posted,loseConnection:true});
      assert.deepEqual(outside,[]);
      assert.deepEqual(errors,[]);
      assert.deepEqual(popups,[]);
      return;
    }
    if (testGroup === "estimate-voice") {
      await open.click();
      await button("Диктовать",panel).click();
      await button("Остановить запись",panel).waitFor();
      await page.waitForTimeout(9300);
      const [recognized] = await call("/api/voice/stt-base64",()=>button("Остановить запись",panel).click());
      assert.ok(recognized.ok());
      const said=(await recognized.json()).text;
      assert.match(said,/12/);
      assert.match(said,/18/);
      assert.equal(posted.find(p=>p.path==="/api/voice/stt-base64").body.local_only,true);
      await button("Разобрать смету",panel).click();
      await panel.getByText(/Итого: 246(?:\.00)? USD/).waitFor();
      await shot("Смета из голоса");
      assert.deepEqual(outside,[]);
      assert.deepEqual(errors,[]);
      assert.deepEqual(popups,[]);
      console.log("PASS synthetic microphone → actual local Whisper → estimate positions and 246 USD (no request to a cloud provider)");
      return;
    }
    if (!testGroup) {
      await open.click();
      await runFinance({page, panel, mode, button, shot, getDownload, images, posted, call});
      await cancel();
    }
    assert.equal((await tasks()).length,0);

    await button("Второй мозг").click();
    const notes = page.locator('button[title="wiki/notes"]');
    await notes.waitFor();
    if (await notes.getAttribute("aria-expanded") === "false") await notes.click();
    await page.locator('button[title="'+notePath+'"]').click();
    await open.click();
    const linkedDescription = panel.getByLabel("Описание сметы");
    const compare = button("Сверить расходы с прошлыми работами",panel);
    assert.equal(await linkedDescription.inputValue(), "", "Linked note contents must not become estimate text");
    assert.equal(await panel.getByLabel("Работа 1", {exact:true}).inputValue(), "");
    assert.equal(await panel.getByLabel("Работа 2", {exact:true}).count(), 0);
    assert.equal(await compare.isEnabled(), false);
    await panel.getByText("Сверка станет доступна после успешной проверки текущей сметы.").waitFor();
    assert.ok(!(await panel.innerText()).includes("DO_NOT_EXPORT_PRIVATE"));
    await linkedDescription.fill("Клиент Север; монтаж 12 м по 18 USD; выезд 1 по 30 USD");
    await button("Разобрать смету",panel).click();
    await panel.getByText(/Итого: 246(?:\.00)? USD/).waitFor();
    await compare.click();
    await panel.getByText(/Подъём · Монтаж окон/).waitFor();
    assert.ok(!(await panel.innerText()).includes("Строительный кран"));
    await shot("Смета — урок из прошлого");
    await cancel();
    await open.click();
    await runKnowledge({page,panel,mode,button,shot,tasks,call});
    if (testGroup !== "knowledge") await runMedia({page,panel,mode,button,shot,getDownload,images,posted,call});
    assert.deepEqual(outside,[]);
    assert.deepEqual(errors,[]);
    assert.deepEqual(popups,[]);
    assert.equal((await (await page.request.get(noteUrl)).json()).sha256,original.sha256);
    console.log("PASS original Markdown unchanged; no external requests, popups or UI exceptions");
  } catch (error) {
    console.error("Browser QA diagnostics:",(await page.locator("body").innerText()).slice(-1100),errors,outside);
    await page.screenshot({path:path.join(directory,"workbench-error.png")});
    throw error;
  } finally {
    await browser.close();
  }
}

// Modules below each exercise the same visible workbench and local server, not component mocks.

async function runDictationNote({page,panel,button,shot,getDownload,posted,base}) {
  const field=panel.getByLabel("Описание сметы",{exact:true});
  const entry=button("Сохранить как заметку",panel);
  const note=panel.getByRole("region",{name:"Черновик заметки",exact:true});
  const draftTitle=note.getByLabel("Название заметки",{exact:true});
  const draftBody=note.getByLabel("Текст заметки",{exact:true});
  const confirm=button("Сохранить заметку",note);
  const writes=()=>posted.filter(p=>p.path==="/api/brain/notes");
  const noteTitle="Объект Север — диктовка";
  const responseFor=(pathname)=>page.waitForResponse(r=>new URL(r.url()).pathname===pathname && r.request().method()==="POST",{timeout:90000});
  assert.equal(await entry.isEnabled(),false);
  await button("Диктовать",panel).click();
  await button("Остановить запись",panel).waitFor();
  await page.waitForTimeout(11500);
  const [stt]=await Promise.all([responseFor("/api/voice/stt-base64"),button("Остановить запись",panel).click()]);
  assert.ok(stt.ok());
  const text=(await stt.json()).text;
  await entry.waitFor();
  assert.equal(await field.inputValue(),text);
  assert.match(text,/север/i);
  assert.match(text,/выезд 3 по 30/i);
  assert.match(text,/выезд 3 по 20/i);
  assert.equal(posted.find(p=>p.path==="/api/voice/stt-base64").body.local_only,true);

  await entry.click();
  await draftTitle.waitFor();
  assert.match(await draftTitle.inputValue(),/север/i);
  assert.equal(await draftBody.inputValue(),text);
  assert.equal(writes().length,0);
  await draftBody.fill("Не сохранять этот текст");
  await button("Отменить сохранение",note).click();
  await note.waitFor({state:"hidden"});
  assert.equal(await field.inputValue(),text);
  assert.equal(writes().length,0);
  await entry.click();
  await draftTitle.fill(" ");
  assert.equal(await confirm.isEnabled(),false);
  await draftTitle.fill(noteTitle);
  const edited=text+"\nТестовое уточнение владельца: сроки обсуждаем отдельно.";
  await draftBody.fill(edited);
  await shot("Диктовка — черновик заметки");

  const routeMask=/\/api\/brain\/notes\?brain=/;
  let failures=0;
  const loseServer=async route=>{
    if(route.request().method()!=="POST") return route.fallback();
    failures++;
    return route.fulfill({status:503,contentType:"application/json",body:'{"detail":"Synthetic outage"}'});
  };
  await page.route(routeMask,loseServer);
  const [outage]=await Promise.all([responseFor("/api/brain/notes"),confirm.click()]);
  assert.equal(outage.status(),503);
  await note.getByRole("alert").filter({hasText:/Черновик остался в форме/}).waitFor();
  assert.equal(await draftTitle.inputValue(),noteTitle);
  assert.equal(await draftBody.inputValue(),edited);
  assert.equal(await field.inputValue(),text);
  assert.equal(failures,1);
  const expectedPath="wiki/notes/"+noteTitle+".md";
  const noteUrl=base+"/api/brain/file?path="+encodeURIComponent(expectedPath);
  assert.equal((await page.request.get(noteUrl)).status(),404);
  assert.equal(writes().length,0);
  await page.unroute(routeMask,loseServer);
  await shot("Диктовка — ошибка записи без потери черновика");

  const [saved]=await Promise.all([responseFor("/api/brain/notes"),confirm.dblclick()]);
  assert.equal(saved.status(),201);
  assert.equal((await saved.json()).path,expectedPath);
  await note.waitFor({state:"hidden"});
  await panel.getByText(/Сохранено в «Личных заметках»/).waitFor();
  assert.equal(await field.inputValue(),text);
  assert.deepEqual(writes().map(p=>p.body),[{title:noteTitle,content:edited}]);
  const file=await(await page.request.get(noteUrl)).json();
  assert.equal(file.content,edited);
  assert.match(file.sha256,/^[0-9a-f]{64}$/);

  // Same active brain + title cannot overwrite a note even after re-opening.
  await entry.click();
  await draftTitle.fill(noteTitle);
  await draftBody.fill("Это не должно перезаписать сохранённое.");
  const [collision]=await Promise.all([responseFor("/api/brain/notes"),confirm.click()]);
  assert.equal(collision.status(),409);
  await note.getByRole("alert").filter({hasText:/таким названием уже есть/}).waitFor();
  assert.equal((await(await page.request.get(noteUrl)).json()).sha256,file.sha256);
  await button("Отменить сохранение",note).click();
  assert.equal(await field.inputValue(),text);

  await button("Разобрать смету",panel).click();
  await panel.getByText("Разные цены: «выезд»",{exact:true}).waitFor();
  assert.equal(await button("Скачать PDF сметы",panel).count(),0);
  await button("Оставить только №3: 3 × 20.00 BYN",panel).click();
  await button("Проверить смету",panel).click();
  await panel.getByText("Итого: 300.00 BYN",{exact:true}).waitFor();
  const pdf=await getDownload("Скачать PDF сметы","Смета после заметки — 300 BYN.pdf");
  assert.equal(pdf.subarray(0,5).toString(),"%PDF-");
  await button("Закрыть",panel).click();
  if (await button("Выйти без сохранения",panel).isVisible()) await button("Выйти без сохранения",panel).click();
  await panel.waitFor({state:"hidden"});
  await button("Второй мозг").click();
  await page.getByRole("searchbox",{name:"Поиск по заметкам"}).fill(noteTitle);
  await page.getByLabel("Результаты поиска",{exact:true}).getByRole("button").filter({hasText:expectedPath}).first().click();
  await page.getByText("Тестовое уточнение владельца: сроки обсуждаем отдельно.",{exact:false}).last().waitFor();
  assert.equal((await(await page.request.get(noteUrl)).json()).sha256,file.sha256);

  // The ordinary Library entry still uses the same title/body form.
  await button("Новая заметка").click();
  const libraryForm=page.locator("form").filter({has:page.getByLabel("Текст заметки",{exact:true})});
  assert.equal(await libraryForm.getByLabel("Название заметки",{exact:true}).inputValue(),"");
  await button("Закрыть",libraryForm).click();
  await libraryForm.waitFor({state:"hidden"});
  assert.equal(writes().length,2); // one creation, one deliberate title-collision rejection
  console.log("PASS real local microphone → explicit editable note → cancel/offline/double click/title collision → one note, found and opened; original transcript → 300 BYN PDF");
}

async function runEstimatePrices({panel,button,shot,call,getDownload,posted}) {
  const description = panel.getByLabel("Описание сметы",{exact:true});
  const pdf = button("Скачать PDF сметы",panel);
  const check = button("Проверить смету",panel);
  const sample = "Клиент Север, монтаж 12 метров по 20 BYN, выезд 3 по 30 BYN, выезд 3 по 20 BYN";
  const validate = async () => {
    const [response] = await call("/api/personal/estimate/draft",()=>check.click());
    assert.ok(response.ok());
    return response.json();
  };
  await description.fill(sample);
  await button("Разобрать смету",panel).click();
  await panel.getByText("Разные цены: «выезд»",{exact:true}).waitFor();
  assert.equal(await pdf.count(),0);
  assert.equal(await panel.getByLabel("Цена 2",{exact:true}).inputValue(),"30.00");
  assert.equal(await panel.getByLabel("Цена 3",{exact:true}).inputValue(),"20.00");
  assert.deepEqual((await validate()).price_conflicts,[[1,2]]);
  const choice = button("Оставить только №3: 3 × 20.00 BYN",panel);
  await choice.waitFor();
  await shot("Смета — разные цены");
  await choice.click();
  assert.equal(await description.inputValue(), sample);
  assert.equal(await panel.getByLabel("Работа 3",{exact:true}).count(),0);
  assert.equal(await pdf.count(),0);
  assert.equal((await validate()).total,"300.00");
  await panel.getByText("Итого: 300.00 BYN",{exact:true}).waitFor();
  const bytes = await getDownload("Скачать PDF сметы","Смета-300-BYN.pdf");
  assert.equal(bytes.subarray(0,5).toString(),"%PDF-");
  const sends = posted.filter(i=>i.path==="/api/personal/estimate/pdf");
  assert.equal(sends.length,1);
  assert.deepEqual(sends[0].body,{
    client:"Север",currency:"BYN",items:[
      {name:"монтаж (метров)",quantity:"12",price:"20.00"},
      {name:"выезд",quantity:"3",price:"20.00"},
    ],
  });

  await description.fill(sample + ".");
  assert.equal(await pdf.count(),0);
  assert.deepEqual((await validate()).price_conflicts,[[1,2]]);
  await panel.getByLabel("Работа 2",{exact:true}).fill("Выезд за город");
  assert.equal((await validate()).total,"390.00");
  await panel.getByText("Итого: 390.00 BYN",{exact:true}).waitFor();
  assert.equal(await pdf.count(),1);
  assert.equal(posted.filter(i=>i.path==="/api/personal/estimate/pdf").length,1);
  console.log("PASS conflicting prices block PDF after recheck; choose 20 → actual PDF 300 BYN, rename → 390 BYN");
}

async function runEstimateReview({page,panel,button,shot,call,getDownload,posted,base}) {
  const exact = "Кленд Север, монтаж 12 метров по 18 белорусских рублей, выезд 1 по 30 белорусских рублей.";
  const endpoint = "/api/personal/estimate/draft";
  const pdfPath = "/api/personal/estimate/pdf";
  const field = name => panel.getByLabel(name,{exact:true});
  const pdfButton = button("Скачать PDF сметы",panel);
  await panel.getByLabel("Описание сметы").fill(exact);
  const [parsed] = await call(endpoint,()=>button("Разобрать смету",panel).click());
  assert.ok(parsed.ok());
  assert.deepEqual(await parsed.json(),{
    client:"Север",currency:"BYN",items:[
      {name:"монтаж (метров)",quantity:"12",price:"18.00",total:"216.00"},
      {name:"выезд",quantity:"1",price:"30.00",total:"30.00"},
    ],total:"246.00",issues:[],
  });
  await panel.getByText(/Итого: 246(?:\.00)? BYN/).waitFor();
  assert.equal(await field("Клиент сметы").inputValue(),"Север");
  assert.equal(await field("Количество 1").inputValue(),"12");
  assert.equal(await field("Цена 2").inputValue(),"30.00");
  assert.equal(await field("Работа 3").count(),0);
  assert.equal(posted.filter(i=>i.path===pdfPath).length,0);
  console.log("PASS exact «Кленд Север, монтаж 12 ...» became customer Север and two positions totalling 246 BYN");

  // Let the genuine endpoint calculate. Holding only the response delivery makes
  // progress feedback observable independent of CPU speed on the user's Mac.
  await field("Цена 1").fill("");
  let release;
  const gate = new Promise(resolve=>{release=resolve;});
  const url = base+endpoint;
  const hold = async route => {
    const response = await route.fetch({maxRedirects:0});
    await gate;
    await route.fulfill({response});
  };
  await page.route(url,hold,{times:1});
  try {
    const waiting = page.waitForResponse(response=>response.url()===url);
    await button("Проверить смету",panel).click();
    await panel.getByText("Проверяю позиции и пересчитываю итог.",{exact:true}).waitFor();
    assert.equal(await button("Проверяю смету…",panel).isEnabled(),false);
    await shot("Смета — видимый пересчёт");
    release();
    assert.ok((await waiting).ok());
  } finally {
    release();
    await page.unroute(url,hold);
  }
  await panel.getByText(/Смета не прошла проверку/).waitFor();
  await panel.getByText("Позиция 1 требует исправления.",{exact:true}).waitFor();
  assert.equal(await field("Цена 1").inputValue(),"");
  assert.equal(await field("Количество 1").inputValue(),"12");
  assert.equal(await pdfButton.count(),0);
  await shot("Смета — ошибка позиции");
  console.log("PASS actual slow response shows progress, bad rate stays blank, invalid draft has no PDF button");

  await field("Цена 1").fill("18");
  const [review] = await call(endpoint,()=>button("Проверить смету",panel).click());
  assert.ok(review.ok());
  const ready=await review.json();
  assert.deepEqual(ready.issues,[]);
  assert.equal(ready.total,"246.00");
  await panel.getByText("Смета проверена. Можно скачать PDF.",{exact:true}).waitFor();
  assert.equal(posted.filter(i=>i.path===pdfPath).length,0);
  await shot("Смета — итог проверен");
  const bytes=await getDownload("Скачать PDF сметы","Смета-246-BYN.pdf");
  assert.ok(bytes.length>1000);
  assert.equal(bytes.subarray(0,5).toString(),"%PDF-");
  const sends=posted.filter(i=>i.path===pdfPath);
  assert.equal(sends.length,1);
  assert.equal(sends[0].body.client,"Север");
  assert.equal(sends[0].body.currency,"BYN");
  assert.equal(sends[0].body.items.length,2);
  assert.ok(!Object.hasOwn(sends[0].body,"text"));
  console.log("PASS corrected quote → 246.00 BYN → one actual local PDF on explicit click");
}

async function runEstimateBoundaries({page,panel,button,shot,call,getDownload,posted,base}) {
  const description = panel.getByLabel("Описание сметы",{exact:true});
  const endpoint = "/api/personal/estimate/draft";
  const pdfPath = "/api/personal/estimate/pdf";
  const pdfButton = button("Скачать PDF сметы",panel);
  const field = name => panel.getByLabel(name,{exact:true});
  const submit = async (label) => {
    const [response] = await call(endpoint,()=>button(label,panel).click());
    assert.ok(response.ok());
    return response.json();
  };

  // Synthetic customer, same boundary/ASR issues as the physical acceptance check.
  const dictated = "клиент ТЕСТ МОТРС мантаж 12 метров по 20 белорусских рубрии выезд 1 от 30 белорусских рубрии.";
  await description.fill(dictated);
  const draft = await submit("Разобрать смету");
  assert.equal(draft.client,"ТЕСТ МОТРС");
  assert.equal(draft.currency,"BYN");
  assert.equal(draft.total,"");
  assert.equal(draft.items.length,2);
  assert.deepEqual(draft.items.map(i=>[i.quantity,i.price,i.total]), [
    ["12","20.00","240.00"],["1","",""],
  ]);
  assert.ok(draft.issues.some(issue=>issue.includes("от 30") && issue.includes("Позиция 2")));
  await panel.getByText(/Позиция 2: продиктована минимальная цена/).waitFor();
  assert.equal(await field("Клиент сметы").inputValue(),"ТЕСТ МОТРС");
  assert.equal(await field("Количество 2").inputValue(),"1");
  assert.equal(await field("Цена 2").inputValue(),"");
  const currency = panel.getByRole("combobox",{name:"Валюта сметы",exact:true});
  assert.equal(await currency.inputValue(),"BYN");
  assert.deepEqual((await currency.getByRole("option").all()).length,6);
  assert.equal(await pdfButton.count(),0);
  assert.equal(posted.filter(i=>i.path===pdfPath).length,0);
  await shot("Смета — нижняя граница цены");
  console.log("PASS no punctuation: customer and both positions extracted; minimum rate left blank, annotated, no PDF");

  await button("Исправить позицию 2",panel).click();
  assert.equal(await field("Цена 2").evaluate(input=>input===document.activeElement),true);
  assert.equal(await field("Цена 2").inputValue(),"");
  await field("Цена 2").fill("30");
  const reviewed = await submit("Проверить смету");
  assert.equal(reviewed.total,"270.00");
  assert.deepEqual(reviewed.issues,[]);
  await panel.getByText("Смета проверена. Можно скачать PDF.",{exact:true}).waitFor();
  assert.equal(posted.filter(i=>i.path===pdfPath).length,0);
  await shot("Смета — подтверждённая ставка");
  const bytes = await getDownload("Скачать PDF сметы","Смета-270-BYN.pdf");
  assert.ok(bytes.length>1000);
  assert.equal(bytes.subarray(0,5).toString(),"%PDF-");
  const sends = posted.filter(i=>i.path===pdfPath);
  assert.equal(sends.length,1);
  assert.equal(sends[0].body.client,"ТЕСТ МОТРС");
  assert.equal(sends[0].body.currency,"BYN");
  assert.equal(sends[0].body.items.length,2);
  assert.deepEqual(sends[0].body.items.map(i=>[Number(i.quantity),Number(i.price)]),[[12,20],[1,30]]);
  assert.ok(!Object.hasOwn(sends[0].body,"text"));
  console.log("PASS only after exact rate entered: 270 BYN and one actual local PDF on explicit click");

  const parse = async text => {
    const response = await page.request.post(base+endpoint,{data:{text}});
    assert.ok(response.ok());
    return response.json();
  };
  const distinct = await parse("Клиент Восток Мастер покраска стен 3 метра по 100 BYN доставка 1 по 20 BYN");
  assert.equal(distinct.client,"Восток Мастер");
  assert.equal(distinct.total,"320.00");
  assert.deepEqual(distinct.items.map(i=>i.total),["300.00","20.00"]);
  assert.deepEqual(distinct.issues,[]);
  const earlier = await parse("Кленд Север, монтаж 12 метров по 18 белорусских рублей, выезд 1 по 30 белорусских рублей.");
  assert.equal(earlier.client,"Север");
  assert.equal(earlier.total,"246.00");
  assert.deepEqual(earlier.issues,[]);
  console.log("PASS unrelated no-punctuation 320 BYN quote and previous 246 BYN fixture");
}

async function runEstimateStale({page,panel,button,shot,call,getDownload,posted}) {
  const endpoint = "/api/personal/estimate/draft";
  const pdfPath = "/api/personal/estimate/pdf";
  const field = name => panel.getByLabel(name,{exact:true});
  const description = field("Описание сметы");
  const pdfButton = button("Скачать PDF сметы",panel);
  const submit = async label => {
    const [response] = await call(endpoint,()=>button(label,panel).click());
    assert.ok(response.ok());
    return JSON.parse(response.request().postData()).text ?? response.request().postDataJSON();
  };

  // A previous, valid quote must not be downloadable after text is changed.
  await description.fill("Клиент Восток Мастер; покраска стен 3 метра по 100 BYN; доставка 1 по 20 BYN");
  await submit("Разобрать смету");
  await panel.getByText(/Итого: 320(?:\.00)? BYN/).waitFor();
  assert.equal(await pdfButton.count(),1);

  // Reproduce a partially recognized old quote, then correct only its source text.
  const old = "Клиент Юг, настил 7 метров по 20 BYN, выезд 1 от 30 BYN.";
  await description.fill(old);
  assert.equal(await pdfButton.count(),0);
  await submit("Разобрать смету");
  await panel.getByText(/Позиция 2: продиктована минимальная цена/).waitFor();
  assert.equal(await field("Цена 2").inputValue(),"");
  const fixed="Клиент Север, монтаж 12 метров по 20 белорусских рублей, выезд 1 по 30 белорусских рублей.";
  await description.fill(fixed);
  await panel.getByText("Описание изменилось. Старые позиции скрыты.",{exact:true}).waitFor();
  assert.equal(await field("Работа 1").count(),0);
  assert.equal(await pdfButton.count(),0);
  assert.equal(posted.filter(i=>i.path===pdfPath).length,0);
  await shot("Смета — описание исправлено");
  assert.equal(await submit("Проверить смету"),fixed);
  await panel.getByText(/Итого: 270(?:\.00)? BYN/).waitFor();
  assert.equal(await field("Клиент сметы").inputValue(),"Север");
  assert.equal(await field("Работа 1").inputValue(),"монтаж (метров)");
  assert.equal(await field("Количество 1").inputValue(),"12");
  assert.equal(await field("Цена 1").inputValue(),"20.00");
  assert.equal(await field("Работа 2").inputValue(),"выезд");
  assert.equal(await field("Количество 2").inputValue(),"1");
  assert.equal(await field("Цена 2").inputValue(),"30.00");
  assert.equal(await field("Работа 3").count(),0);
  console.log("PASS lower Check sends latest description, replaces old fields and gives the correct 270 BYN");

  // An unchanged description must not overwrite intentionally edited table fields.
  await field("Цена 2").fill("31");
  assert.equal(await pdfButton.count(),0);
  const edited = await submit("Проверить смету");
  assert.equal(edited.client,"Север");
  assert.equal(edited.currency,"BYN");
  assert.equal(edited.items[1].price,"31");
  await panel.getByText(/Итого: 271(?:\.00)? BYN/).waitFor();
  assert.equal(await field("Цена 2").inputValue(),"31.00");
  await field("Цена 2").fill("30");
  await submit("Проверить смету");
  await panel.getByText(/Итого: 270(?:\.00)? BYN/).waitFor();
  assert.equal(posted.filter(i=>i.path===pdfPath).length,0);
  await shot("Смета — актуальные позиции");
  const pdf=await getDownload("Скачать PDF сметы","Смета-актуальная-270-BYN.pdf");
  assert.equal(pdf.subarray(0,5).toString(),"%PDF-");
  const sends=posted.filter(i=>i.path===pdfPath);
  assert.equal(sends.length,1);
  assert.equal(sends[0].body.client,"Север");
  assert.ok(!Object.hasOwn(sends[0].body,"text"));
  console.log("PASS normal table editing remains structured, then one actual local PDF on explicit click");
}

async function runFinance({page, panel, mode, button, shot, getDownload, images, posted}) {
  await panel.getByLabel("Описание сметы").fill("Клиент Север; монтаж 12 м по 18 USD; выезд 1 по 30 USD");
  await button("Разобрать смету",panel).click();
  await panel.getByText(/Итого: 246(?:\.00)? USD/).waitFor();
  await panel.getByLabel("Цена 1",{exact:true}).fill("текст");
  await button("Проверить смету",panel).click();
  await panel.getByText(/проверьте количество и цену/i).waitFor();
  assert.equal(await button("Скачать PDF сметы",panel).count(),0);
  await panel.getByLabel("Цена 1",{exact:true}).fill("18");
  await button("Проверить смету",panel).click();
  await panel.getByText(/Итого: 246(?:\.00)? USD/).waitFor();
  await shot("Смета — предпросмотр");
  const pdf = await getDownload("Скачать PDF сметы","Смета.pdf");
  assert.equal(pdf.subarray(0,5).toString(),"%PDF-");
  assert.ok(pdf.length > 1000);
  assert.ok(!posted.find(p => p.path.endsWith("/estimate/pdf")).body.text);
  const round = await page.request.post(new URL("/api/personal/estimate/draft",page.url()).href,{data:{
    text:"Монтаж 1 по 2,675 BYN; Выезд 3 по 0,10 BYN",
  }});
  assert.equal((await round.json()).total,"2.98");
  console.log("PASS estimate validation, ROUND_HALF_UP, actual USD 246 PDF downloaded (no auto send)");

  await runReceipt({page,panel,mode,button,shot,images,posted});
}

async function runReceipt({page,panel,mode,button,shot,images,posted,loseConnection=false}) {
  await mode("Чек");
  await panel.getByText(/фото передаётся на подключённый сервер Jarvis.*без облачного распознавателя/iu).waitFor();
  const input = panel.getByLabel("Фото чека",{exact:true});
  const recognize = button("Распознать чек",panel);
  async function scan(name) {
    if (name) await input.setInputFiles(path.join(images,name));
    const response = page.waitForResponse(r=>r.url().endsWith("/receipt/draft"),{timeout:150000});
    await recognize.click();
    const got = await response;
    assert.equal(got.status(),200,"Local OCR response");
    return got.json();
  }
  const expensePath="/api/personal/receipt/confirm";
  if (loseConnection) {
    await input.setInputFiles(path.join(images,"Чек — Север.png"));
    const preview = panel.getByRole("img",{name:"Выбранный чек"});
    await preview.waitFor();
    const lostRequest = page.waitForEvent("requestfailed",{predicate:r=>r.url().endsWith("/receipt/draft")});
    await page.route("**/api/personal/receipt/draft",r=>r.abort("connectionrefused"),{times:1});
    await recognize.click();
    await lostRequest;
    await panel.getByRole("alert").filter({hasText:/Нет связи с сервером Jarvis/iu}).waitFor();
    assert.equal(await preview.isVisible(),true);
    assert.equal(await recognize.isEnabled(),true);
    assert.equal(posted.filter(v=>v.path===expensePath).length,0);
    await shot("Чек — локальная копия не ответила");
    console.log("PASS lost local connection explains retry; selected PNG retained, no expense posted");
  }
  const first = await scan(loseConnection ? undefined : "Чек — Север.png");
  assert.ok(first.receipt_id);
  assert.equal(first.duplicate,false);
  assert.match(first.merchant,/Север|Ceвep/iu);
  assert.match(first.date,/^(2026-12-15|15\.12\.2026)$/);
  assert.equal(Number(first.amount),246);
  assert.equal(first.currency,"BYN");
  assert.equal(posted.filter(v=>v.path===expensePath).length,0);
  const checks = panel.getByRole("checkbox",{name:/Сверено:/});
  for(let i=0;i<await checks.count();i++) await checks.nth(i).check();
  await shot("Чек — черновик");
  await button("Подтвердить расход",panel).dblclick();
  await panel.getByText("Внесено в локальный журнал расходов.",{exact:true}).waitFor();
  assert.equal(posted.filter(v=>v.path===expensePath).length,1);
  assert.equal(posted.find(v=>v.path===expensePath).body.confirmed,true);
  await mode("Смета");
  await mode("Чек");
  const duplicate = await scan("Чек — Север повтор.png");
  assert.equal(duplicate.duplicate,true);
  await panel.getByText(/Возможный дубликат уже в журнале/).waitFor();
  assert.equal(await button("Подтвердить расход",panel).count(),0);
  await shot("Чек — повтор");
  const journal=await (await page.request.get(new URL("/api/personal/receipt/expenses",page.url()).href)).json();
  assert.equal(journal.items.length,1);
  assert.equal(posted.filter(v=>v.path===expensePath).length,1);
  console.log("PASS actual local OCR; draft before record, double click -> 1 expense, different pixels recognized as duplicate");
}

async function runKnowledge({panel, mode, button, shot, tasks, call}) {
  await mode("Досье и задачи");
  const [response] = await call("/api/personal/knowledge/analyze", () => button("Проанализировать заметку",panel).click());
  assert.ok(response.ok());
  const data=await response.json();
  assert.equal(data.customer,"Север");
  assert.ok(data.conflicts.some(hit => {
    const values = new Set(hit.variants.map(v=>v.date));
    return values.has("2026-12-20") && values.has("2026-12-24") && !values.has("2026-12-31");
  }));
  assert.ok(data.decisions.some(d=>d.reason.includes("Цена ниже") && d.changes.some(c=>c.text.includes("Цена выросла"))));
  assert.ok(data.lessons.some(d=>d.cost.includes("Подъём")));
  assert.ok(!JSON.stringify(data).includes("Строительный кран"));
  await panel.getByRole("heading",{name:"Несовпадающие даты"}).waitFor();
  assert.equal((await tasks()).length,0);
  await button("Выбрать обещание",panel).first().click();
  assert.equal(await panel.getByLabel("Ответственный",{exact:true}).inputValue(),"Анна");
  assert.equal(await panel.getByLabel("Срок задачи",{exact:true}).inputValue(),"2026-12-20");
  await button("Отменить черновик задачи",panel).click();
  assert.equal((await tasks()).length,0);
  await button("Выбрать обещание",panel).first().click();
  const [write] = await call("/api/personal/knowledge/task",()=>button("Подтвердить задачу",panel).dblclick());
  assert.ok(write.ok());
  const all=await tasks();
  assert.equal(all.length,1);
  assert.equal(all[0].title,"Собрать смету");
  assert.equal(all[0].route,"personal-manual");
  await shot("Досье — спорные даты");
  console.log("PASS current and conflicting dates with sources, decision change, relevant missing cost/no false match, cancel/double click -> 1 manual task");
}

async function runMedia({page,panel,mode,button,shot,getDownload,images,posted,call}) {
  await mode("Метка на фото");
  await panel.getByLabel("Фото для отметки").setInputFiles(path.join(images,"Объект — Север.png"));
  await panel.getByRole("img",{name:"Нажми на нужную точку снимка"}).click({position:{x:110,y:147}});
  await panel.getByLabel("Подпись",{exact:true}).fill("Щит на объекте");
  const [mark] = await call("/api/brain/media/markers",()=>button("Сохранить метку",panel).dblclick());
  assert.ok(mark.ok());
  const saved=(await mark.json()).marker;
  assert.equal(saved.source.path,"wiki/notes/Пилот — Север.md");
  assert.ok(saved.x > .10 && saved.x < .25 && saved.y > .24 && saved.y < .54);
  assert.equal(posted.filter(p=>p.path.endsWith("/media/markers")).length,1);
  await button("Диктовать",panel).click();
  await button("Остановить запись",panel).waitFor();
  await page.waitForTimeout(5200);
  const [voice] = await call("/api/voice/stt-base64",()=>button("Остановить запись",panel).click());
  const said=(await voice.json()).text;
  assert.match(said,/щит/iu);
  assert.ok(posted.find(p=>p.path==="/api/voice/stt-base64").body.local_only);
  await panel.getByRole("textbox",{name:"Подпись для поиска"}).waitFor();
  const [photo] = await call("/api/brain/media/photo",()=>button("Найти фото",panel).click());
  assert.ok(photo.ok());
  assert.equal((await photo.json()).marker.id,saved.id);
  await panel.getByRole("img",{name:"Щит на объекте"}).waitFor();
  await shot("Фото — метка из голоса");
  console.log("PASS sanitized photo and coordinate stored with versioned source; real local Whisper voice lookup returns the correct saved marker");

  await mode("Клиентский экспорт");
  await button("Загрузить фрагменты",panel).click();
  const publicText="Монтаж начнётся после замера.";
  const choice=panel.locator("label").filter({hasText:publicText});
  assert.equal(await button("Скачать клиентский текст",panel).count(),0);
  await choice.getByRole("checkbox").check();
  await button("Предпросмотр экспорта",panel).click();
  const preview=panel.getByLabel("Точный текст клиентского файла");
  await preview.waitFor();
  assert.equal((await preview.inputValue()).trim(),publicText);
  assert.ok(!(await panel.innerText()).includes("DO_NOT_EXPORT"));
  assert.ok(!(await panel.innerText()).includes("private.example.invalid"));
  await shot("Экспорт — только выбранное");
  const exact=await preview.inputValue();
  const file=await getDownload("Скачать клиентский текст","client.txt");
  assert.deepEqual(file,Buffer.from(exact,"utf8"));
  assert.ok(!file.toString("utf8").includes("пришлём"));
  console.log("PASS only the selected fragment exported; PDF/exports don't send messages; UTF-8 preview equals downloaded bytes");
}

main().catch(error => { console.error(error); process.exitCode=1; });
