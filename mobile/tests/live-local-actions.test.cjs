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

test("STT and complete Gemini turns accept conversational command wording", () => {
  for (const [pieces, kind, service] of [
    [["Открой, пожалуйста, ", "Ютьюб."], "open", "YouTube"],
    [["Найди, пожалуйста, ", "на Ютьюбе обзор Pixel."], "search", "YouTube"],
    [["Включи Спотифай."], "open", "Spotify"],
    [["Поищи Спотифай ", "Сплин."], "search", "Spotify"],
    [["Позвони, ", "пожалуйста, Александру."], "phone", undefined],
  ]) {
    const phrase = pieces.join("");
    const turn = createLiveUserTurn();
    for (const part of pieces) assert.equal(turn.accept(transcript("user", part)), null);
    const stt = classification(phrase);
    assert.equal(stt.kind, kind);
    assert.equal(stt.service, service);
    assert.deepEqual(classification(turn.accept(completed)), stt);
  }
  assert.equal(classification("Как открыть Ютьюб?"), null);
  assert.equal(classification("Открой, пожалуйста, example.invalid"), null);
  assert.equal(classification("Позвони, пожалуйста, Александру", false), null);
  assert.equal(classification("Подготовь SMS Александру: Позвони, пожалуйста, завтра").command.contact.message,
    "Позвони, пожалуйста, завтра");
});

test("Gemini transcript rows keep syllable boundaries from raw deltas and separate turns", () => {
  const { pushLiveTranscript } = load("liveTranscriptRows");
  let rows = [];
  rows = pushLiveTranscript(rows, 1, "user", "Поз");
  rows = pushLiveTranscript(rows, 1, "assistant", "Да");
  for (const delta of ["вони", " ", "Александ", "ру."]) rows = pushLiveTranscript(rows, 1, "user", delta);
  rows = pushLiveTranscript(rows, 1, "assistant", ", хорошо.");
  rows = pushLiveTranscript(rows, 2, "user", "Новая команда");
  assert.deepEqual(JSON.parse(JSON.stringify(rows.map(row => row.text))), [
    "Позвони Александру.", "Да, хорошо.", "Новая команда",
  ]);
});

test("named dialing and media commands respect the selected language and use the existing allowlist", () => {
  const en = classifyLocalVoiceCommand("Call Alex", true, "en");
  assert.equal(en.kind, "phone");
  assert.deepEqual(JSON.parse(JSON.stringify(en.command.contact)), { kind: "dial", name: "Alex" });
  assert.equal(classifyLocalVoiceCommand("Zadzwoń do Aleksandra.", true, "pl").command.contact.name, "Aleksandra");
  assert.equal(classifyLocalVoiceCommand("Otwórz YouTube.", true, "pl").service, "YouTube");
  assert.equal(classifyLocalVoiceCommand("Find Coldplay on Spotify", true, "en").query, "Coldplay");
  assert.equal(classifyLocalVoiceCommand("Call Alex", false, "en"), null);
  assert.equal(classifyLocalVoiceCommand("Call Alex and then call Sam", true, "en"), null);
  assert.equal(classifyLocalVoiceCommand("Don't call Alex", true, "en"), null);
  assert.equal(classifyLocalVoiceCommand("Otwórz obcą stronę", true, "pl"), null);
});

test("a completed explicit Gemini Live YouTube command opens the same destination as STT", async () => {
  const { openLocalMediaHome } = load("localVoiceCommand");
  for (const [language, parts] of [
    ["ru", ["Открой ", "Ють", "юб."]],
    ["en", ["Open ", "YouTube."]],
    ["pl", ["Otwórz ", "YouTube."]],
  ]) {
    const turn = createLiveUserTurn();
    for (const part of parts) assert.equal(turn.accept(transcript("user", part)), null);
    const command = classifyLocalVoiceCommand(turn.accept(completed), true, language);
    assert.equal(command.kind, "open");
    const calls = [];
    const open = async (url) => { calls.push(url); };
    assert.equal(await openLocalMediaHome(command.service, "live", open), "opened");
    assert.equal(await openLocalMediaHome(command.service, "local", open), "opened");
    assert.deepEqual(calls, ["https://www.youtube.com/", "https://www.youtube.com/"]);
    assert.equal(turn.accept(completed), null);
  }
});

test("Gemini Live offers a button if YouTube cannot launch and does not auto-open other services", async () => {
  const { openLocalMediaHome } = load("localVoiceCommand");
  let launches = 0;
  const blocked = async () => { launches++; throw new Error("Android rejected the link"); };
  assert.equal(await openLocalMediaHome("YouTube", "live", blocked), "show_button");
  assert.equal(await openLocalMediaHome("Spotify", "live", blocked), "show_button");
  assert.equal(launches, 1);
  assert.equal(await openLocalMediaHome("YouTube", "local", blocked), "failed");
});

test("Open player launches only Square on Android in both modes", () => {
  for (const [language, phrase] of [
    ["ru", "Джарвис, открой, пожалуйста, плеер."],
    ["ru", "Открой Square."],
    ["en", "Open the player."],
    ["pl", "Otwórz odtwarzacz."],
  ]) {
    const turn = createLiveUserTurn();
    turn.accept(transcript("user", phrase));
    assert.equal(classifyLocalVoiceCommand(phrase, true, language).kind, "square");
    assert.equal(classifyLocalVoiceCommand(turn.accept(completed), true, language).kind, "square");
    assert.equal(classifyLocalVoiceCommand(phrase, false, language), null);
  }
  for (const phrase of ["Как открыть плеер?", "Не открывай плеер", "Открой плеер на Mac", "Открой плеер и включи радио"]) {
    assert.notEqual(classifyLocalVoiceCommand(phrase, true, "ru")?.kind, "square");
  }
  assert.equal(classifyLocalVoiceCommand("Открой YouTube", true).service, "YouTube");
  assert.equal(classifyLocalVoiceCommand("Открой Spotify", true).service, "Spotify");
});

test("Square uses a fixed launcher package and narrow Android visibility", () => {
  const modulePath = join(__dirname, "../modules/phone-actions/android/src/main");
  const manifest = readFileSync(join(modulePath, "AndroidManifest.xml"), "utf8");
  const kotlin = readFileSync(join(modulePath, "java/com/jarvisos/phoneactions/PhoneActionsModule.kt"), "utf8");
  assert.match(manifest, /<queries>\s*<package android:name="dev\.lelonio\.square"/);
  assert.doesNotMatch(manifest, /QUERY_ALL_PACKAGES/);
  assert.match(kotlin, /const val SQUARE_PACKAGE = "dev\.lelonio\.square"/);
  assert.match(kotlin, /getLaunchIntentForPackage\(SQUARE_PACKAGE\)/);
});
