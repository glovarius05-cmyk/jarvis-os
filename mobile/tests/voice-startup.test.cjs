const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");
const context = { exports: {}, setTimeout, clearTimeout };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(__dirname, "../src/utils/voiceStartup.ts"), "utf8"), {
  compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS},
}).outputText, context);
const { waitForVoiceForeground } = context.exports;

test("a foreground voice press does not wait or register an observer", async () => {
  const state = { currentState: "active", addEventListener() { throw new Error("unexpected listener"); } };
  assert.equal(await waitForVoiceForeground(state, 10), true);
});
test("permission Activity may report background before the foreground resumes", async () => {
  let listener;
  let removed = 0;
  const state = { currentState: "background", addEventListener(_type, cb) { listener = cb; return { remove(){ removed++; } }; } };
  const result = waitForVoiceForeground(state, 1000);
  state.currentState = "active";
  listener("active");
  assert.equal(await result, true);
  assert.equal(removed, 1);
});
test("never start streaming when the permission Activity does not return to the app", async () => {
  let removed = 0;
  const state = {currentState: "background", addEventListener(){ return {remove(){removed++;}}; }};
  assert.equal(await waitForVoiceForeground(state, 10), false);
  assert.equal(removed, 1);
});
