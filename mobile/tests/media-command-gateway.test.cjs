const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

function load(path) {
  const code = ts.transpileModule(readFileSync(join(__dirname, path), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  vm.runInNewContext(code, { exports, URL });
  return exports;
}

const native = load("../src/utils/mediaCommands.ts");
const web = load("../../dashboard/src/hooks/mediaCommands.ts");

for (const [channel, api] of [["Android", native], ["browser", web]]) {
  test(`${channel}: RU EN PL explicit media commands route; ordinary and compound prompts are excluded`, () => {
    for (const text of [
      "Джарвис, включи Get Lucky через Spotify на Mac",
      "Play Get Lucky on Spotify on Android",
      "Jarvis, włącz Get Lucky w Spotify na Macu",
      "Громкость 20% на Mac", "find a track in Apple Music", "następny utwór",
    ]) assert.ok(api.isLikelyMediaCommand(text), text);
    for (const text of [
      "Что такое Spotify", "Play Spotify and then send my message",
      "Не включай Get Lucky через Spotify", "Find weather on Mac",
      "Open https://example.org", "Pause?",
    ]) assert.ok(!api.isLikelyMediaCommand(text), text);
  });

  test(`${channel}: only unapplied/unsupported commands can fall back; uncertain requests never retry`, async () => {
    let calls = 0;
    const input = "Play Get Lucky on Apple Music";
    assert.equal(await api.dispatchMediaCommand({ runMediaCommand: async () => ({ handled: false }) }, input, "en"), null);
    assert.equal(await api.dispatchMediaCommand({ runMediaCommand: async () => { throw { status: 404 }; } }, input, "en"), null);
    const result = await api.dispatchMediaCommand({ runMediaCommand: async () => { calls++; throw { status: 504 }; } }, input, "en");
    assert.equal(calls, 1);
    assert.equal(result.handled, true);
    assert.equal(result.accepted, false);
    assert.match(result.message, /could not confirm/);
  });

  test(`${channel}: explicit Spotify never falls through to a model when an old backend lacks the route`, async () => {
    const client = { runMediaCommand: async () => { throw { status: 404 }; } };
    const result = await api.dispatchMediaCommand(client, "Джарвис, включи Get Lucky через Spotify на Mac", "ru");
    assert.equal(result?.handled, true);
    assert.equal(result?.accepted, false);
    assert.equal(result?.open_url, "https://open.spotify.com/search/Get%20Lucky");
  });

  test(`${channel}: Spotify fallback links use only the official HTTPS search page`, () => {
    const safe = "https://open.spotify.com/search/Get%20Lucky";
    assert.equal(api.safeSpotifySearchLink(safe), safe);
    for (const url of [
      "http://open.spotify.com/search/a", "https://open.spotify.com@other.org/search/a",
      "https://open.spotify.com/search/../account", "https://other.org/search/x",
      "https://open.spotify.com/track/abc", "https://open.spotify.com/search/a?link=abc",
    ]) assert.equal(api.safeSpotifySearchLink(url), null, url);
  });
}
