const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

test("Android sends one authenticated DELETE for the exact displayed note version", async () => {
  const exports = {};
  const code = ts.transpileModule(fs.readFileSync(path.join(__dirname,"../src/api/client.ts"),"utf8"),
    { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;
  const calls = [];
  vm.runInNewContext(code, {
    exports, URL, URLSearchParams, AbortController, setTimeout, clearTimeout,
    require(name) {
      if (name === "../utils/noteFeedFilters") return {};
      if (name === "react-native") return {Platform:{OS:"android"}};
      if (name === "../utils/youtubeSearch") return {};
      throw Error(name);
    },
    fetch: async(url,init) => {
      calls.push({url,init});
      return {ok:true,json:async()=>({ok:true})};
    },
  });
  const client = new exports.JarvisApiClient("https://jarvis.example", "synthetic-token");
  await client.deleteBrainNote("Обсидиан/план + этап #1.md","Мой мозг","a".repeat(64));
  assert.equal(calls.length,1);
  const {url,init}=calls[0];
  assert.equal(init.method,"DELETE");
  const u=new URL(url);
  assert.equal(u.origin,"https://jarvis.example");
  assert.equal(u.pathname,"/api/brain/file");
  assert.equal(u.searchParams.get("path"),"Обсидиан/план + этап #1.md");
  assert.equal(u.searchParams.get("brain"),"Мой мозг");
  assert.equal(u.searchParams.get("expected_sha256"),"a".repeat(64));
  assert.equal(u.href.includes("synthetic-token"),false);
  assert.equal(init.headers.Authorization,"Bearer synthetic-token");
});
