import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";
const source = fs.readFileSync(new URL("../src/hooks/spotifastSearch.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 }});
const { parseSpotifastSearch } = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));

test("explicit find intents route title and artist to native search", () => {
  for (const text of [
    "Джарвис, найди Get Lucky группы Daft Punk в Спотифасте!",
    "Найди в Spotifast: Get Lucky Daft Punk",
    "Find Get Lucky by Daft Punk in Spotifast",
    "Znajdź Get Lucky Daft Punk w Spotifast",
  ]) assert.deepEqual(parseSpotifastSearch(text), {
    uri: "spotify:search:Get%20Lucky%20Daft%20Punk",
  });
  assert.equal(parseSpotifastSearch("Найди песню Гет Лаки в споти фасте")?.uri, "spotify:search:Get%20Lucky");
  assert.equal(parseSpotifastSearch("Найди A&B в Спотифасте")?.uri, "spotify:search:A%26B");
});

test("does not interpret browser search, playback, or untrusted destinations as a native command", () => {
  for (const text of [
    "Найди песню Get Lucky в Spotify", "Включи Get Lucky в Spotifast",
    "Найди Get Lucky в Spotifast и включи радио", "Найди https://example.com в Spotifast",
    "Найди spotify:track:x в Spotifast", "Найди x;\n в Spotifast", "Что такое Spotifast",
    "Найди в Spotifast",
  ]) assert.equal(parseSpotifastSearch(text), null, text);
});


test("accepts the recorded misrecognition of the app and artist", () => {
  for (const text of [
    "Найди группу Range against the Machine Spotifyfast.",
    "Найди группу Rage Against the Machine в Spotify Fast",
    "Найди группу Rage Against the Machine в Спотифай Фасте",
  ]) assert.equal(parseSpotifastSearch(text)?.uri, "spotify:search:Rage%20Against%20the%20Machine", text);
  assert.equal(parseSpotifastSearch("Найди группу в Spotifyfast"), null);
});

test("opening the Mac player and finding a group uses native search without an app name", () => {
  for (const text of [
    "Джарвис, открой плеер на Mac и найди группу Rage Against the Machine",
    "Открой мне блёр плеер на Маке, и найди мне там группу Range Against the Machine.",
    "Открой музыкальный плеер на макбуке. Найди там группу Rage Against the Machine.",
    "Open the player on my Mac and find the band Rage Against the Machine",
    "Otwórz odtwarzacz na Macu i znajdź tam zespół Rage Against the Machine",
    "Открой плеер на Mac и найди группу Rage Against the Machine в Spotify",
  ]) assert.equal(parseSpotifastSearch(text)?.uri, "spotify:search:Rage%20Against%20the%20Machine", text);
  for (const text of [
    "Открой плеер на Mac и найди группу",
    "Открой плеер на Mac и найди мне там",
    "Открой плеер на Mac и включи радио",
    "Открой плеер на Android и найди группу Rage Against the Machine",
    "Открой плеер на Mac и найди группу Daft Punk в браузере",
    "Открой плеер на Mac и найди https://example.com",
  ]) assert.equal(parseSpotifastSearch(text), null, text);
});

test("Gemini Live final user transcript, not assistant text or fragments, routes to Spotifast", async () => {
  const source = fs.readFileSync(new URL("../src/liveUserTurn.ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 }});
  const { createLiveUserTurn } = await import("data:text/javascript;base64," + Buffer.from(compiled.outputText).toString("base64"));
  const turn = createLiveUserTurn();
  for (const text of ["Открой мне", " плеер на", " Маке и найди мне там", " группу Range against", " the Machine."]) {
    assert.equal(turn.accept({type: "transcript", role: "user", text}), null);
  }
  assert.equal(turn.accept({type: "transcript", role: "assistant", text: "Открываю в Spotify в браузере"}), null);
  assert.equal(parseSpotifastSearch(turn.accept({type: "turn_complete"}))?.uri, "spotify:search:Rage%20Against%20the%20Machine");
  assert.equal(turn.accept({type: "turn_complete"}), null);
});
