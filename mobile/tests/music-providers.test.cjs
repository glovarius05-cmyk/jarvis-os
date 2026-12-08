const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");
const cache = new Map();
function load(name) {
  if (cache.has(name)) return cache.get(name);
  const path = join(__dirname, "../src/utils", name + ".ts");
  const code = ts.transpileModule(readFileSync(path, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  vm.runInNewContext(code, { exports, require: dep => load(dep.replace(/^\.\//, "")) });
  cache.set(name, exports);
  return exports;
}
const { classifyLocalVoiceCommand } = load("localVoiceCommand");
const providers = load("musicProviders");
const json = value => JSON.parse(JSON.stringify(value));

test("default is Spotify with five bounded choices", () => {
  assert.deepEqual(Array.from(providers.MUSIC_PROVIDERS), ["spotify", "youtube_music", "yandex_music", "apple_music", "deezer"]);
  assert.equal(providers.normalizeMusicProvider("https://evil.test/"), "spotify");
  assert.equal(providers.normalizeMusicProvider("apple_music"), "apple_music");
  assert.equal(providers.normalizeMusicProvider("__proto__"), "spotify");
});

test("RU, EN, PL generic music commands use the selected provider", () => {
  for (const [language, phrase] of [
    ["ru", "Найди музыку Daft Punk"],
    ["en", "Find music Daft Punk"],
    ["pl", "Znajdź muzykę Daft Punk"],
  ]) {
    assert.deepEqual(json(classifyLocalVoiceCommand(phrase, true, language, "deezer")),
      { kind: "search", service: "Deezer", query: "Daft Punk" });
  }
  assert.deepEqual(json(classifyLocalVoiceCommand("Включи музыку", true, "ru", "apple_music")),
    { kind: "open", service: "Apple Music" });
  assert.deepEqual(json(classifyLocalVoiceCommand("Otwórz YouTube Music", true, "pl", "spotify")),
    { kind: "open", service: "YouTube Music" });
});

test("the explicitly named music provider overrides the setting and normal YouTube remains video", () => {
  assert.deepEqual(json(classifyLocalVoiceCommand("Найди трек на Яндекс Музыке Queen", true, "ru", "deezer")),
    { kind: "search", service: "Yandex Music", query: "Queen" });
  assert.deepEqual(json(classifyLocalVoiceCommand("Find Coldplay on Apple Music", true, "en", "spotify")),
    { kind: "search", service: "Apple Music", query: "Coldplay" });
  assert.deepEqual(json(classifyLocalVoiceCommand("Wyszukaj Coldplay w Deezer", true, "pl", "spotify")),
    { kind: "search", service: "Deezer", query: "Coldplay" });
  assert.deepEqual(json(classifyLocalVoiceCommand("Найди музыку на YouTube Queen", true, "ru", "deezer")),
    { kind: "search", service: "YouTube", query: "Queen" });
  assert.deepEqual(json(classifyLocalVoiceCommand("Открой YouTube", true, "ru", "deezer")),
    { kind: "open", service: "YouTube" });
  assert.equal(classifyLocalVoiceCommand("найди Daft Punk", true, "ru", "spotify"), null);
  assert.equal(classifyLocalVoiceCommand("Расскажи про Deezer", true, "ru", "deezer"), null);
  assert.equal(classifyLocalVoiceCommand("Не открывай Apple Music", true, "ru", "deezer"), null);
  assert.equal(classifyLocalVoiceCommand("Find weather tomorrow", true, "en", "spotify"), null);
});

test("search links use fixed HTTPS targets and preserve special characters only inside the query", () => {
  const input = "A&B / Łódź #1";
  const expected = {
    Spotify: ["open.spotify.com", null],
    "YouTube Music": ["music.youtube.com", "q"],
    "Yandex Music": ["music.yandex.ru", "text"],
    "Apple Music": ["music.apple.com", "term"],
    Deezer: ["www.deezer.com", null],
  };
  for (const [service, [host, parameter]] of Object.entries(expected)) {
    const url = new URL(providers.musicProviderSearchUrl(service, input));
    assert.equal(url.protocol, "https:");
    assert.equal(url.hostname, host);
    assert.equal(url.hash, "");
    assert.equal(parameter ? url.searchParams.get(parameter) : decodeURIComponent(url.pathname.split("/").pop()), input);
    assert.equal(providers.musicProviderSearchUrl(service, "a\nb"), null);
    assert.equal(providers.musicProviderSearchUrl(service, "a".repeat(121)), null);
  }
  assert.equal(providers.musicProviderSearchUrl("YouTube", input), null);
});

test("only a completed Gemini user turn can show a music action, and both Android voice entries use preference", () => {
  const { createLiveUserTurn } = load("liveUserTurn");
  const turn = createLiveUserTurn();
  turn.accept({ type: "transcript", role: "assistant", text: "Найди музыку Coldplay" });
  assert.equal(turn.accept({ type: "turn_complete" }), null);
  turn.accept({ type: "transcript", role: "user", text: "Найди музы" });
  turn.accept({ type: "transcript", role: "user", text: "ку Coldplay" });
  const complete = turn.accept({ type: "turn_complete" });
  assert.equal(classifyLocalVoiceCommand(complete, true, "ru", "youtube_music").service, "YouTube Music");
  const screen = readFileSync(join(__dirname, "../src/screens/VoiceScreen.tsx"), "utf8");
  assert.match(screen, /classifyLocalVoiceCommand\(finalUserInput, true, dictationLanguage, musicProviderRef\.current\)/);
  assert.match(screen, /classifyLocalVoiceCommand\(text, Platform\.OS === "android", language, musicProviderRef\.current\)/);
  assert.match(screen, /state: "external", service, query/);
  assert.doesNotMatch(screen, /await searchSpotify\(client, query\)/);
  const app = readFileSync(join(__dirname, "../App.tsx"), "utf8");
  assert.match(app, /loadMusicProvider\(\)/);
  assert.match(app, /saveMusicProvider\(provider\)/);
});
