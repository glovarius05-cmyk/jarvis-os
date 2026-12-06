const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const source = readFileSync(join(__dirname, "../src/utils/" + name + ".ts"), "utf8");
  const js = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  vm.runInNewContext(js, { exports, require: spec => load(spec.replace(/^\.\//, "")) });
  cache.set(name, exports);
  return exports;
}
const { createLiveUserTurn } = load("liveUserTurn");
const { classifyLocalVoiceCommand } = load("localVoiceCommand");
const transcript = (role, text) => ({ type: "transcript", role, text });
const completed = { type: "turn_complete" };
function classification(line, isAndroid = true) {
  return JSON.parse(JSON.stringify(classifyLocalVoiceCommand(line, isAndroid)));
}

test("only a completed user turn can supply an Android command, and only once", () => {
  const turn = createLiveUserTurn();
  for (const piece of ["Джарвис, ", "позвони ", "Александру."]) {
    assert.equal(turn.accept(transcript("user", piece)), null);
  }
  assert.equal(turn.accept(transcript("assistant", "Позвони другому контакту.")), null);
  assert.deepEqual(classification(turn.accept(completed)), {
    kind: "phone", command: { contact: { kind: "dial", name: "Александру" }, preview: "Найти контакт: Александру" },
  });
  assert.equal(turn.accept(completed), null);
});

test("assistant transcripts and server tool events alone cannot launch anything", () => {
  const turn = createLiveUserTurn();
  turn.accept(transcript("assistant", "Открой YouTube."));
  turn.accept({ type: "tool", role: "user", text: "Позвони Александру" });
  turn.accept({ type: "transcript", text: "Открой YouTube" });
  assert.equal(turn.accept(completed), null);
});

test("interrupt, disconnect and overlong input never become partial commands", () => {
  const turn = createLiveUserTurn();
  for (const signal of ["interrupted", "end_conversation", "error"]) {
    turn.accept(transcript("user", "Позвони Александру"));
    turn.accept({ type: signal });
    assert.equal(turn.accept(completed), null);
  }
  turn.accept(transcript("user", "Позвони Александру"));
  turn.reset();
  assert.equal(turn.accept(completed), null);
  turn.accept(transcript("user", "Открой YouTube" + " ".repeat(800)));
  turn.accept(transcript("user", "Открой YouTube"));
  assert.equal(turn.accept(completed), null);
  turn.accept(transcript("user", "Открой YouTube"));
  assert.equal(turn.accept(completed), "Открой YouTube");
});

test("completed command destinations are fixed and phone actions remain Android-only", () => {
  assert.equal(classification("Позвони Александру", false), null);
  assert.equal(classification("Подготовь SMS Александру: Буду в семь").command.contact.kind, "sms");
  assert.equal(classification("Открой камеру").command.action.kind, "camera");
  assert.equal(classification("Открой Wi-Fi").command.action.kind, "wifi");
  assert.equal(classification("Поставь будильник на 7:30").command.action.kind, "alarm");
  assert.deepEqual(classification("Открой приложение Ютуб"), { kind: "open", service: "YouTube" });
  assert.deepEqual(classification("Найди на Ютубе обзор Pixel"), { kind: "search", service: "YouTube", query: "обзор Pixel" });
  assert.deepEqual(classification("Открой Spotify"), { kind: "open", service: "Spotify" });
  assert.deepEqual(classification("Найди в Спотифай Сплин"), { kind: "search", service: "Spotify", query: "Сплин" });
  assert.equal(classification("Открой example.invalid"), null);
  assert.equal(classification("как открыть YouTube?"), null);
});
