const { test } = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../src/utils/androidPhoneCommand.ts"), "utf8");
const exportsObject = {};
vm.runInNewContext(ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { exports: exportsObject });
const { parsePhoneCommand: parse } = exportsObject;
const action = (text) => JSON.parse(JSON.stringify(parse(text)?.action ?? null));

test("camera and wifi are restricted to explicit commands", () => {
  assert.deepEqual(action("открой камеру"), { kind: "camera" });
  assert.deepEqual(action("Открой настройки Wi-Fi."), { kind: "wifi" });
  assert.equal(parse("не открывай камеру"), null);
  assert.equal(parse("как мне открыть камеру?"), null);
});

test("alarm validates the 24-hour clock", () => {
  assert.deepEqual(action("Поставь будильник на 7:30"), { kind: "alarm", hours: 7, minutes: 30 });
  assert.match(parse("Поставь будильник на 25:00").clarification, /07:30/);
  assert.match(parse("Установи будильник на 07:60").clarification, /07:30/);
});

test("dial validates and normalizes literal phone numbers", () => {
  assert.deepEqual(action("Позвони по номеру +375 (29) 000-00-00"),
    { kind: "dial", phone: "+375290000000" });
  assert.equal(action("Позвони 123*4567890"), null);
  assert.equal(action("Позвони +375290000000, потом открой камеру"), null);
  assert.deepEqual(JSON.parse(JSON.stringify(parse("Позвони Анне").contact)), { kind: "dial", name: "Анне" });
  assert.equal(action("Позвони Анне"), null);
});

test("SMS is a draft; recipient and message are kept separate", () => {
  assert.deepEqual(action("Подготовь SMS +375290000000: Буду в 07:30."),
    { kind: "sms", phone: "+375290000000", message: "Буду в 07:30." });
  assert.equal(action("Подготовь SMS +375290000000: "), null);
  assert.equal(action("Подготовь SMS +375290000000: " + "а".repeat(501)), null);
});

test("arbitrary application, URI, and multitask commands are not supported", () => {
  assert.equal(parse("Открой https://example.invalid"), null);
  assert.equal(parse("Открой камеру и настройки Wi-Fi"), null);
  assert.equal(parse("Открой камеру\nи отправь SMS"), null);
});
