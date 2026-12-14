const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");
const fixture = {};
vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(__dirname,"../src/utils/noteFeedFilters.ts"),"utf8"),
  {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText,
  { exports:fixture, URLSearchParams });
test("mobile feed serializes the same workspace, tag, date, status and task filters",()=>{
  const data = new URLSearchParams(fixture.noteFeedQuery("Brain QA",{
    q:" смета ",tag:"#работа/маяк",day:"2026-12-14",view:"pinned",open_tasks:true,
  },20));
  assert.equal(data.get("brain"),"Brain QA");
  assert.equal(data.get("q"),"смета");
  assert.equal(data.get("tag"),"#работа/маяк");
  assert.equal(data.get("view"),"pinned");
  assert.equal(data.get("open_tasks"),"true");
  assert.equal(data.get("offset"),"20");
  assert.equal(+data.get("created_before")-+data.get("created_from"),86400);
  assert.equal(fixture.noteDayRange("2026-02-30"),null);
  assert.equal(fixture.noteDayRange(""),null);
});
test("mobile date filter follows local midnight across DST",()=>{
  const before=process.env.TZ;
  process.env.TZ="Europe/Warsaw";
  try {
    const r=fixture.noteDayRange("2026-03-29");
    assert.equal(r.before-r.from,23*3600);
  } finally { if(before!==undefined) process.env.TZ=before; else delete process.env.TZ; }
});
test("the Android client fetches the feed with its own session and never falls through to hybrid search",async()=>{
  const calls=[];
  const exports={};
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(__dirname,"../src/api/client.ts"),"utf8"),
    {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText,{
      exports, URL, URLSearchParams, AbortController, setTimeout, clearTimeout,
      require(name){
        if(name==="../utils/noteFeedFilters")return fixture;
        if(name==="react-native")return {Platform:{OS:"android"}};
        throw Error(name);
      },
      fetch:async(url,opts)=>{calls.push({url,opts});return {ok:true,json:async()=>({notes:[],brain:"QA"})};},
    });
  const client=new exports.JarvisApiClient("https://jarvis.example","test-token");
  await client.listPersonalNotes("QA",{q:"note",tag:"#work",day:null,view:"archived",open_tasks:true});
  assert.equal(calls.length,1);
  const actual=new URL(calls[0].url);
  assert.equal(actual.pathname,"/api/brain/notes");
  assert.equal(actual.searchParams.get("view"),"archived");
  assert.equal(calls[0].opts.headers.Authorization,"Bearer test-token");
  assert.equal(actual.href.includes("test-token"),false);
});
