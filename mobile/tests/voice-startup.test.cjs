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

const { startVoiceRecorder, createVoicePressGate } = context.exports;
function fixture(options = {}) {
  const calls = [];
  const inputs = {
    async requestPermission() { calls.push("permission"); return {granted: options.granted ?? true}; },
    async waitForForeground() { calls.push("foreground"); return options.foreground ?? true; },
    async setRecordingMode(enabled) { calls.push(enabled ? "enable" : "disable"); },
    recorder: {
      async prepareToRecordAsync() { calls.push("prepare"); if (options.prepareFails) throw new Error("prepare failed"); },
      record() { calls.push("record"); if (options.startFails) throw new Error("start failed"); },
      async stop() { calls.push("stop"); },
    },
  };
  return { inputs, calls };
}

test("do not configure Android recording before permission and Activity foreground", async () => {
  const denied = fixture({granted: false});
  assert.equal(await startVoiceRecorder(denied.inputs), "permission_denied");
  assert.deepEqual(denied.calls, ["permission"]);
  const backgrounded = fixture({foreground: false});
  assert.equal(await startVoiceRecorder(backgrounded.inputs), "not_foreground");
  assert.deepEqual(backgrounded.calls, ["permission", "foreground"]);
  const ready = fixture();
  assert.equal(await startVoiceRecorder(ready.inputs), "started");
  assert.deepEqual(ready.calls, ["permission", "foreground", "enable", "prepare", "record"]);
});

test("failed MediaRecorder.start releases the prepared recorder and allows retry", async () => {
  const options = {startFails: true};
  const state = fixture(options);
  await assert.rejects(startVoiceRecorder(state.inputs), /start failed/);
  assert.deepEqual(state.calls.slice(-3), ["record", "stop", "disable"]);
  options.startFails = false;
  assert.equal(await startVoiceRecorder(state.inputs), "started");
});

test("preparation failure resets audio mode without stopping unprepared recorder", async () => {
  const state = fixture({prepareFails: true});
  await assert.rejects(startVoiceRecorder(state.inputs), /prepare failed/);
  assert.deepEqual(state.calls.slice(-2), ["prepare", "disable"]);
});

test("press gate ignores duplicate presses while permission is pending and unlocks after failure", async () => {
  const run = createVoicePressGate();
  let reject;
  const started = run(() => new Promise((_, fail) => { reject = fail; }));
  let calls = 0;
  await run(async () => { calls++; });
  assert.equal(calls, 0);
  reject(new Error("permission request failed"));
  await assert.rejects(started, /permission request failed/);
  await run(async () => { calls++; });
  assert.equal(calls, 1);
});
