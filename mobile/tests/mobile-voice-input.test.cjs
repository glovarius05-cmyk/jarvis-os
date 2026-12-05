const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

function load(name) {
  const file = join(__dirname, "../src/utils/" + name + ".ts");
  const compiled = ts.transpileModule(readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  vm.runInNewContext(compiled, { exports });
  return exports;
}
const { mobileVoiceInput: clean } = load("mobileVoiceInput");
const { parsePhoneCommand } = load("androidPhoneCommand");
const { parseYoutubeCommand, isOpenYoutubeCommand, youtubeSearchUrl } = load("youtubeSearch");
const { parseSpotifyCommand } = load("spotifySearch");

test("spoken DJarvis, polite particles and Unicode spacing still find the named contact", () => {
  for (const spoken of ["Джарвис, позвони Александру.", "Пожалуйста, набери Александра…",
    "Позвони Александру, пожалуйста.", "Можешь позвонить Александру?"]) {
    const parsed = parsePhoneCommand(clean(spoken));
    assert.match(parsed.contact.name, /^Александр/);
    assert.equal(parsed.contact.kind, "dial");
    assert.equal(parsed.action, undefined);
  }
});

test("explicit spoken open command opens YouTube only, not arbitrary URLs or a mention", () => {
  assert.equal(isOpenYoutubeCommand(clean("Открой YouTube.")), true);
  assert.equal(isOpenYoutubeCommand(clean("Джарвис, открой Ю туб!")), true);
  assert.equal(isOpenYoutubeCommand(clean("Открой https://youtube.com.evil.invalid")), false);
  assert.equal(isOpenYoutubeCommand(clean("не открывай YouTube")), false);
  assert.equal(isOpenYoutubeCommand(clean("Как открыть Ютуб?")), false);
});

test("recognizes spoken YouTube query order and Cyrillic Spotify", () => {
  assert.equal(parseYoutubeCommand(clean("Покажи обзор Pixel на Ютубе.")), "обзор Pixel");
  assert.equal(parseYoutubeCommand(clean("Джарвис, найди на You Tube обзор Pixel!")), "обзор Pixel");
  assert.equal(parseSpotifyCommand(clean("Покажи в Спотифай Сплин.")), "Сплин");
  const url = new URL(youtubeSearchUrl("Pixel & звук"));
  assert.equal(url.origin, "https://www.youtube.com");
  assert.equal(url.searchParams.get("search_query"), "Pixel & звук");
});

test("keeps multi-line or negated calls from becoming an action", () => {
  assert.equal(parsePhoneCommand(clean("Джарвис, не звони Александру")), null);
  assert.equal(parsePhoneCommand(clean("Джарвис,\nПозвони Александру")), null);
});
