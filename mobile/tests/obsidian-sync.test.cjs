
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");
const {createHash} = require("node:crypto");
const sha = (text) => createHash("sha256").update(text).digest("hex");
const code = ts.transpileModule(fs.readFileSync(path.join(__dirname,"../src/utils/obsidianSync.ts"),"utf8"),
  {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText;
function fixture() {
  const root = [];
  class File {
    constructor(name, body) { this.name=name; this.body=body; this.modificationTime=1000; }
    get size() { return Buffer.byteLength(this.body); }
    async text() { if (this.bad) throw Error("permission"); return this.body; }
    write(body) { this.body=body; }
  }
  class Directory {
    constructor() { this.items=root; this.exists=true; }
    list() { return this.items; }
    createDirectory(name) { const d=new Directory(); d.name=name; d.items=[]; this.items.push(d); return d; }
    createFile(name, mime) {
      assert.equal(mime,"application/octet-stream");
      assert.match(name,/\.(md|markdown|txt)$/);
      const f=new File(name,""); this.items.push(f); return f;
    }
  }
  const exports = {};
  vm.runInNewContext(code,{exports,TextEncoder,setTimeout,clearTimeout,require(n){assert.equal(n,"expo-file-system");return {Directory,File};}});
  const config={folderUri:"content://test",folderName:"Vault",brain:"Test",autoSync:true,intervalSec:60,lastSyncAt:111,knownHashes:{}};
  const remote=new Map();
  const client={
    getBrainManifest:async()=>({files:[...remote].map(([path,v])=>({path,mtime:3,sha256:sha(v)}))}),
    readBrainFile:async(path)=>({content:remote.get(path)}),
    writeBrainFile:async(path,content,brain,expected)=>{
      assert.equal(brain,"Test");
      if (expected) assert.equal(expected,sha(remote.get(path)));
      remote.set(path,content); return {sha256:sha(content)};
    },
  };
  return {sync:exports.syncObsidianVault, root, File, config, remote, client};
}
test("Obsidian: Unicode note travels both ways; second sync reports no changes", async ()=>{
  const f=fixture();
  f.root.push(new f.File("Локально.md","Текст\r\n😀"));
  f.remote.set("notes/Сервер.markdown","серверная");
  const first=await f.sync(f.client,f.config);
  assert.equal(first.uploaded,1); assert.equal(first.downloaded,1); assert.equal(first.errors.length,0);
  assert.equal(f.remote.get("Локально.md"),"Текст\r\n😀");
  assert.equal(f.root.find((x)=>x.name==="notes").items[0].name,"Сервер.markdown");
  const again=await f.sync(f.client,first.nextConfig);
  assert.equal(again.uploaded,0); assert.equal(again.downloaded,0); assert.equal(again.unchanged,2);
  assert.equal(again.nextConfig.lastSyncErrors,0);
});
test("Obsidian: failed or deleted note is not guessed in sync history", async ()=>{
  const f=fixture(); const old=sha("original");
  f.config.knownHashes={"both.md":old,"trashed.md":old};
  f.root.push(new f.File("both.md","local edit"),new f.File("trashed.md","original"));
  f.remote.set("both.md","original");
  f.client.writeBrainFile=async()=>{throw Error("unavailable or moved to trash");};
  const res=await f.sync(f.client,f.config);
  assert.equal(res.errors.length,2); assert.equal(res.nextConfig.lastSyncAt,111);
  assert.equal(res.nextConfig.knownHashes["both.md"],old); assert.equal(f.remote.has("trashed.md"),false);
});
test("Obsidian: unreadable local note isn't overwritten and partial manifest is rejected",async()=>{
  const f=fixture();
  const a=new f.File("protected.md","local"); a.bad=true; f.root.push(a);
  f.remote.set("protected.md","remote");
  const res=await f.sync(f.client,f.config);
  assert.equal(res.errors.length,1); assert.equal(res.downloaded,0); assert.equal(a.body,"local");
  f.client.getBrainManifest=async()=>({files:[],truncated:true});
  await assert.rejects(f.sync(f.client,f.config),/maximum 2000/);
});
test("Obsidian: changed remote version isn't copied over the local note", async ()=>{
  const f=fixture();
  const a=new f.File("concurrent.md","local"); f.root.push(a);
  f.remote.set("concurrent.md","visible in manifest");
  f.client.readBrainFile=async()=>({content:"newer remote edit"});
  const res=await f.sync(f.client,f.config);
  assert.equal(res.errors.length,1); assert.equal(res.downloaded,0); assert.equal(a.body,"local");
});

