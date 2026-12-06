const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const test = require("node:test");
const ts = require("typescript");
const vm = require("node:vm");
const src = name => readFileSync(new URL("../" + name, "file://" + __filename), "utf8");
test("the settings locale validates and restores exactly three languages, with Russian default", () => {
  const out = { exports: {} };
  vm.runInNewContext(ts.transpile(src("src/utils/appLanguage.ts"), { module: ts.ModuleKind.CommonJS }), out);
  const {normalizeAppLanguage, APP_LANGUAGES} = out.exports;
  assert.deepEqual(Array.from(APP_LANGUAGES), ["ru", "en", "pl"]);
  for (const code of APP_LANGUAGES) assert.equal(normalizeAppLanguage(code), code);
  assert.equal(normalizeAppLanguage(""), "ru");
  assert.equal(normalizeAppLanguage("xx"), "ru");
  assert.match(src("App.tsx"), /loadAppLanguage\(\)/);
  assert.match(src("App.tsx"), /saveAppLanguage\(code\)/);
});
test("both dictation surfaces use the Settings locale and lock it for an in-flight recording", () => {
  assert.equal((src("App.tsx").match(/dictationLanguage=\{lang\}/g)||[]).length, 2);
  for (const screen of ["ChatScreen", "VoiceScreen"]) {
    const code = src("src/screens/" + screen + ".tsx");
    assert.match(code, /recordingLanguage.current = dictationLanguage/);
    if (screen === "VoiceScreen") {
      assert.match(code, /const language = recordingLanguage.current;\s+const transcript = await client.transcribeAudioFile\(uri, "[^"]+", "audio\/mp4", language\)/);
      assert.match(code, /runVoiceTurnText\(cleanTranscript, language\)/);
    } else {
      assert.match(code, /transcribeAudioFile\(uri, "[^"]+", "audio\/mp4", recordingLanguage.current\)/);
    }
    assert.doesNotMatch(code, /DictationLanguageSwitch/);
  }
});
test("JSON STT sends language and the Russian-only fallback does not run for PL or EN", () => {
  const api = src("src/api/client.ts");
  assert.match(api, /JSON\.stringify\(\{ audio_base64: b64, filename, language \}\)/);
  assert.match(api, /if \(language !== "ru"\) \{\s+throw new Error[^\n]*\n    \}\s+const form = new FormData/);
});
