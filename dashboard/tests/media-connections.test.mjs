import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/components/mediaConnectionModel.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { connectionBadge, musicAssistantUrl, playbackTrack } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);

test("media never paints a missing or merely configured connection green", () => {
  assert.equal(connectionBadge(undefined, true), "loading");
  assert.equal(connectionBadge(undefined, false), "unknown");
  assert.equal(connectionBadge({ connected: false, configured: false }, false), "needsSetup");
  assert.equal(connectionBadge({ connected: false, configured: true }, false), "notConnected");
  assert.equal(connectionBadge({ connected: true, configured: true }, false), "connected");
});

test("only the known Mac tunnel or an exact same-origin dashboard can be linked", () => {
  const origin = "https://jarvis.example";
  assert.equal(musicAssistantUrl("http://127.0.0.1:8095/", origin), "http://127.0.0.1:8095/");
  assert.equal(musicAssistantUrl("https://jarvis.example/music/", origin), origin + "/music/");
  for (const url of ["https://jarvis.example.evil.invalid/", "javascript:alert(1)", "http://127.0.0.1:8080/", "http://user:secret@127.0.0.1:8095/"]) {
    assert.equal(musicAssistantUrl(url, origin), null);
  }
});

test("Spotify catalog IDs map to Spotify URIs; Music Assistant IDs stay opaque", () => {
  const id = "a".repeat(22);
  assert.equal(playbackTrack("spotify", id), "spotify:track:" + id);
  assert.equal(playbackTrack("music_assistant", id), id);
  assert.equal(playbackTrack("youtube_music", "ytmusic://track/id"), "ytmusic://track/id");
});
