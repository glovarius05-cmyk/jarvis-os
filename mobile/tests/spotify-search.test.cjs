const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const exportsObject = {};
const source = fs.readFileSync(path.join(__dirname, "../src/utils/spotifySearch.ts"), "utf8");
vm.runInNewContext(ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText, {exports: exportsObject});
const { parseSpotifyCommand, spotifySearchUrl, spotifyTrackUrl, searchSpotify, decodeSpotifyTracks } = exportsObject;
const trackId = "1234567890abcdefghijAB";

test("recognizes explicit Spotify requests without starting playback", () => {
  assert.equal(parseSpotifyCommand("Включи трек в Spotify Сплин"), "Сплин");
  assert.equal(parseSpotifyCommand("Найди в Spotify:СПЛИН"), "СПЛИН");
  assert.equal(parseSpotifyCommand("Найди на YouTube Сплин"), null);
  assert.equal(parseSpotifyCommand("Не включай музыку в Spotify Сплин"), null);
});

test("links only to official Spotify track and search URLs", () => {
  assert.equal(spotifyTrackUrl(trackId), "https://open.spotify.com/track/" + trackId);
  assert.equal(spotifyTrackUrl("https://elsewhere.invalid"), null);
  assert.equal(spotifySearchUrl("ab/xy?"), "https://open.spotify.com/search/ab%2Fxy%3F");
  assert.equal(spotifySearchUrl("a\nb"), null);
});

test("validates Spotify metadata and limits output to three separate results", () => {
  const out = decodeSpotifyTracks({ tracks: [
    {id: "bad", title:"Fake"},
    {id: trackId, title:"1", artist:"artist", url:"https://elsewhere.invalid"},
    {id: trackId, title:"duplicate"},
    ...[1,2,3].map((i) => ({id: "a".repeat(21)+i, title: String(i+1)})),
  ] });
  assert.equal(out.length, 3);
  assert.equal(out[0].url, undefined);
  assert.throws(() => decodeSpotifyTracks({tracks: null}), /список треков/);
});

test("search uses the transport once, and missing integration offers a link fallback", async () => {
  let calls = 0;
  await assert.rejects(searchSpotify({ requestSpotifySearch: async (q) => {
    calls++;
    assert.equal(q,"Сплин");
    throw {status:503,message:"not_configured"};
  } }, " Сплин "), /открыть поиск в Spotify/);
  assert.equal(calls, 1);
});
