const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

function loadTs(filename, globals = {}) {
  const exports = {};
  const code = ts.transpileModule(
    fs.readFileSync(path.join(__dirname, "../src", filename), "utf8"),
    { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } },
  ).outputText;
  vm.runInNewContext(code, { exports, ...globals });
  return exports;
}

const yt = loadTs("utils/youtubeSearch.ts");
const plain = (object) => JSON.parse(JSON.stringify(object));
const success = (videos) => ({ ok: true, status: "success", result: { videos } });

test("accepts explicit voice and typed commands, not incidental YouTube mentions", () => {
  assert.equal(yt.parseYoutubeCommand("Найди на YouTube: обзор Pixel"), "обзор Pixel");
  assert.equal(yt.parseYoutubeCommand("Поищи видео на ютубе обзор Pixel"), "обзор Pixel");
  assert.equal(yt.parseYoutubeCommand("Найди ролик на YouTube:кот"), "кот");
  assert.equal(yt.parseYoutubeCommand("Как искать на YouTube ролики?"), null);
  assert.equal(yt.parseYoutubeCommand("Не ищи на YouTube обзор"), null);
  assert.equal(yt.parseYoutubeCommand("Найди на YouTubeMusic что-то"), null);
});

test("uses only the existing read tool, fixed limit and bounded query", () => {
  assert.deepEqual(plain(yt.buildYoutubeSearchPayload(" тест ", "Work", "session")), {
    action_id: "youtube_search_videos", arguments: { query: "тест", max_results: 3 },
    brain: "Work", session_id: "session",
  });
  for (const invalid of ["", "x".repeat(121), "строка\nстрока"]) {
    assert.throws(() => yt.buildYoutubeSearchPayload(invalid, "", ""), /120/);
  }
});

test("validates, de-duplicates, caps at three, and strips untrusted URL and control fields", () => {
  const decoded = plain(yt.decodeYoutubeResults(success([
    null, {video_id: "not-valid?"},
    {video_id: "1234567890A", title: " Один\u202e ", channel_title: "Канал", url: "https://example.invalid/"},
    {video_id: "1234567890A", title: "дубль"},
    {video_id: "1234567890B"}, {video_id: "1234567890C"}, {video_id: "1234567890D"},
  ])));
  assert.deepEqual(decoded.map((x) => x.id), ["1234567890A", "1234567890B", "1234567890C"]);
  assert.deepEqual(decoded[0], {id: "1234567890A", title: "Один", channel: "Канал"});
  assert.equal(yt.youtubeWatchUrl("1234567890A"), "https://www.youtube.com/watch?v=1234567890A");
  assert.equal(yt.youtubeWatchUrl("https://example.invalid"), null);
});

test("distinguishes empty results, invalid replies and missing connection", () => {
  assert.equal(yt.decodeYoutubeResults(success([])).length, 0);
  assert.throws(() => yt.decodeYoutubeResults(success(null)), /прочитать/);
  assert.throws(() => yt.decodeYoutubeResults({ ok: false, error: "private-detail" }), /не вернул/);
  assert.match(yt.youtubeSearchError(400, "Сервис 'YouTube' не подключен."), /Подключи/);
});

function makeClient(fetch) {
  return loadTs("api/client.ts", {
    URL, AbortController, setTimeout, clearTimeout, fetch,
    require(name) {
      if (name === "../utils/noteFeedFilters") return {};
      if (name === "../utils/youtubeSearch") return yt;
      if (name === "react-native") return { Platform: { OS: "android" } };
      throw new Error(name);
    },
  }).JarvisApiClient;
}

test("client sends an authenticated request to Jarvis, not to YouTube directly", async () => {
  const calls = [];
  const Client = makeClient(async (url, init) => {
    calls.push({ url, init });
    return { ok: true, json: async () => success([{video_id: "1234567890A", title: "Обзор"}]) };
  });
  const result = await yt.searchYoutube(new Client("https://jarvis.example", "test-token"), "обзор", "Brain", "s");
  assert.equal(result[0].title, "Обзор");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://jarvis.example/api/integrations/tools/execute");
  assert.equal(calls[0].init.headers.Authorization, "Bearer test-token");
  assert.equal(calls[0].init.method, "POST");
  assert.equal(JSON.parse(calls[0].init.body).arguments.max_results, 3);
});

test("client does not display upstream error contents or retry a read automatically", async () => {
  let calls = 0;
  const Client = makeClient(async () => {
    calls++;
    return {ok: false, status: 500, text: async () => '{"detail":"private-detail"}'};
  });
  await assert.rejects(yt.searchYoutube(new Client("https://jarvis.example", "test-token"), "обзор", "", ""),
    (e) => /попробуй/.test(e.message) && !e.message.includes("private-detail"));
  assert.equal(calls, 1);
});
