const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInNewContext } = require("node:vm");
const ts = require("typescript");

function load(relative, context = {}) {
  const exports = {};
  const source = readFileSync(join(__dirname, "../src", relative), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  }).outputText;
  runInNewContext(compiled, { exports, AbortController, URL, setTimeout, clearTimeout, ...context });
  return exports;
}

test("settings, navigation, controls, and fallback speech select the same language", () => {
  const { translate } = load("utils/uiLanguage.ts");
  const { SPEECH_LOCALES } = load("utils/appLanguage.ts");
  for (const [lang, tab, prompt, locale] of [
    ["ru", "Настройки", "Начать разговор", "ru-RU"],
    ["en", "Settings", "Start conversation", "en-US"],
    ["pl", "Ustawienia", "Rozpocznij rozmowę", "pl-PL"],
  ]) {
    assert.equal(translate(lang, "Настройки"), tab);
    assert.equal(translate(lang, "Начать разговор"), prompt);
    assert.equal(SPEECH_LOCALES[lang], locale);
    assert.equal(translate(lang, "YouTube"), "YouTube");
    assert.equal(translate(lang, "__proto__"), "__proto__");
  }
});

test("voice turn, speech and direct authenticated Live carry the selected language", async () => {
  const requests = [];
  class Socket {
    constructor(url, protocols, options) { Object.assign(this, { url, options }); }
  }
  const { JarvisApiClient } = load("api/client.ts", {
    require: () => ({ Platform: { OS: "android" } }),
    WebSocket: Socket,
    fetch: async (url, init) => {
      requests.push({ url, init });
      return { ok: true, headers: { get: () => "application/json" }, json: async () => ({ reply: "Cześć" }) };
    },
  });
  const client = new JarvisApiClient("https://example.invalid", "fake-key");
  await client.voiceTurn({ transcript: "Cześć", language: "pl" });
  await client.synthesizeTtsBytes("Cześć", "Charon", "pl");
  for (const [request, suffix] of requests.map((request, i) => [request, ["/api/voice/turn", "/api/voice/tts"][i]])) {
    assert.ok(request.url.endsWith(suffix));
    assert.equal(JSON.parse(request.init.body).language, "pl");
  }
  const ws = client.openSocket("/ws/voice/live", { language: "pl", token: "never-send" });
  assert.equal(new URL(ws.url).searchParams.get("language"), "pl");
  assert.equal(new URL(ws.url).searchParams.has("token"), false);
  assert.equal(ws.options.headers.Authorization, "Bearer fake-key");
});
