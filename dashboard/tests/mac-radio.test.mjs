import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/hooks/macRadio.ts", import.meta.url), "utf8");
const {outputText} = ts.transpileModule(source, {compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022}});
const { MAC_RADIO_URL, parseMacRadio, openMacRadio, isMacRadioClient, playMacRadio } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);
const signal = () => new AbortController().signal;
const pause = async () => {};

test("final Mac requests are distinct from catalog and arbitrary compound commands", () => {
  assert.equal(parseMacRadio("Джарвис, открой плеер Music Assistant и включи радио."), "play");
  assert.equal(parseMacRadio("Открой плеер Мьюзик Ассистент, и включи радио!"), "play");
  assert.equal(parseMacRadio("Open Music Assistant and play radio"), "play");
  assert.equal(parseMacRadio("Otwórz odtwarzacz Music Assistant i włącz radio"), "play");
  assert.equal(parseMacRadio("Открой радио"), "open");
  for (const phrase of ["Включи радио", "Открой плеер", "Открой радио и позвони", "Открой радио; новая команда", "«Открой радио» — что это?"]) {
    assert.equal(parseMacRadio(phrase), null);
  }
  assert.equal(isMacRadioClient("MacIntel", 0), true);
  assert.equal(isMacRadioClient("MacIntel", 5), false);
  assert.equal(isMacRadioClient("Linux armv8l", 5), false);
});

test("opens only the local player, severs opener, reuses a tracked tab, handles popup blocking", () => {
  let opened = 0, focused = 0, navigated = "";
  const tab = { closed: false, opener: {}, focus() { focused++; }, location: { replace(url) { navigated = url; } } };
  const browser = { open(url, target) { assert.equal(url, "about:blank"); assert.equal(target, "_blank"); opened++; return tab; } };
  assert.equal(openMacRadio(browser, null), tab);
  assert.equal(tab.opener, null);
  assert.equal(navigated, MAC_RADIO_URL);
  assert.equal(openMacRadio(browser, tab), tab);
  assert.equal(opened, 1);
  assert.equal(focused, 1);
  assert.equal(openMacRadio({ open: () => null }, null), null);
});

test("waits for one Mac and writes only once; Android is never selected", async () => {
  let polls = 0, plays = 0;
  const status = await playMacRadio(async () => {
    polls++;
    return [{id: "android", platform: "android"}, ...(polls < 3 ? [] : [{id: "mac", platform: "mac"}])];
  }, async (id) => { plays++; assert.equal(id, "mac"); return true; }, signal(), pause);
  assert.equal(status, "accepted");
  assert.equal(polls, 3);
  assert.equal(plays, 1);
});

test("offline, ambiguous and rejected starts do not repeat a play command", async () => {
  const noPlay = async () => assert.fail("unexpected playback write");
  assert.equal(await playMacRadio(async () => [], noPlay, signal(), pause), "offline");
  assert.equal(await playMacRadio(async () => [{id: "one", platform: "mac"}, {id: "two", platform: "mac"}], noPlay, signal(), pause), "ambiguous");
  let plays = 0;
  assert.equal(await playMacRadio(async () => [{id: "one", platform: "mac"}], async () => { plays++; return false; }, signal(), pause), "unconfirmed");
  assert.equal(plays, 1);
});
