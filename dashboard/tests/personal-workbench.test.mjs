import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

async function source(path) {
  const { outputText } = ts.transpileModule(fs.readFileSync(new URL(path, import.meta.url),"utf8"), {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  });
  return await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));
}

test("client export is compared byte-for-byte, including Unicode, newline, hidden BOM and extra hidden bytes", async () => {
  const { sameUtf8 } = await source("../src/components/personal/mediaHelpers.ts");
  const text = "Клиент получит размеры.\nWykończenie 🪟\n";
  const utf8 = new TextEncoder();
  assert.equal(sameUtf8(text, utf8.encode(text)), true);
  for (const changed of [ "\uFEFF" + text, text + "Внутреннее", text.trimEnd(), text.replaceAll("\n", "\r\n"), text.normalize("NFD") ]) {
    assert.equal(sameUtf8(text, utf8.encode(changed)),false);
  }
});

test("only selected IDs, frozen source revision and confirmed preview digest reach export", async (t) => {
  const { mediaApi } = await source("../src/api/personal.ts");
  const sourceRef = { brain:"Trial", path:"wiki/notes/Synthetic.md", sha256:"a".repeat(64) };
  const requests = [];
  t.mock.method(globalThis,"fetch", async (url, options) => {
    requests.push({ url, ...options, fields: JSON.parse(options.body) });
    return url.endsWith("/preview")
      ? Response.json({ text:"Public line", sha256:"b".repeat(64) })
      : new Response("Public line",{headers:{"Content-Type":"text/plain; charset=utf-8"}});
  });
  const ids = ["fragment-1"];
  const preview = await mediaApi.preview(sourceRef, ids);
  const file = await mediaApi.export(sourceRef, ids, preview.sha256);
  assert.equal(await file.text(),"Public line");
  assert.deepEqual(requests.map(({ url,fields }) => ({ url, fields })),[
    {url:"/api/brain/media/preview", fields:{source:sourceRef,ids}},
    {url:"/api/brain/media/download", fields:{source:sourceRef,ids,sha256:"b".repeat(64),confirmed:true}},
  ]);
  assert.ok(requests.every(({ cache,redirect,credentials })=> cache === "no-store" && redirect === "error" && credentials === "same-origin"));
});

test("expenses and tasks are explicitly confirmed as an owner action with selected fields", async (t) => {
  const { estimateApi, knowledgeApi } = await source("../src/api/personal.ts");
  const receipt = { merchant:"Test", date:"2026-12-15", amount:"123.20", currency:"BYN" };
  const task = { brain:"Trial", path:"wiki/notes/Synthetic.md", sha256:"a".repeat(64), line:3,
    title:"Prepare an estimate",owner:"Akira",due:"2026-12-19" };
  const calls = [];
  t.mock.method(globalThis,"fetch", async (url, options) => {
    calls.push([url,JSON.parse(options.body)]);
    return Response.json({ id:"synthetic",saved:true,duplicate:false });
  });
  await estimateApi.receiptConfirm(receipt,"receipt-id");
  await knowledgeApi.task(task);
  assert.deepEqual(calls,[
    ["/api/personal/receipt/confirm",{...receipt,receipt_id:"receipt-id",confirmed:true}],
    ["/api/personal/knowledge/task",{...task,confirmed:true}],
  ]);
});

test("dictation title stays editable and within the personal filename budget without changing the text", async () => {
  const { draftNoteFromDictation } = await source("../src/components/personalNoteDraft.ts");
  const body = "  Клиент Север, монтаж двенадцать метров.\nСтрока 2 🪟\n";
  assert.deepEqual(draftNoteFromDictation(body), { title:"Клиент Север", body });
  assert.equal(draftNoteFromDictation("CON").title,"Голосовая заметка");
  assert.equal(draftNoteFromDictation(" / \\ <>: | * ").title,"Голосовая заметка");
  const many = "🪟".repeat(200);
  assert.equal(draftNoteFromDictation(many).body,many);
  assert.ok(Buffer.byteLength(draftNoteFromDictation(many).title) <= 200);
});

test("note save errors distinguish a definite title collision from an uncertain result", async () => {
  const { dictationNoteSaveError } = await source("../src/components/personalNoteDraft.ts");
  assert.match(dictationNoteSaveError(new Error('{"detail":"A note with this title already exists."}')), /таким названием уже есть/);
  assert.match(dictationNoteSaveError(new Error('{"detail":"Use a note title, not a folder or file path."}')), /без знаков пути/);
  assert.match(dictationNoteSaveError(new TypeError("network offline secret-detail")), /Перед повтором проверь «Личные заметки»/);
  assert.ok(!dictationNoteSaveError(new TypeError("network offline secret-detail")).includes("secret-detail"));
});
