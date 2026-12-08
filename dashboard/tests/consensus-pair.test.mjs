import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";
const source = fs.readFileSync(new URL("../src/hooks/consensusPair.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 }});
const { consensusTargetKey: key, resolveConsensusPair } = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));

const a = {provider: "gemini-api", model: "gemini-3.5-flash-lite"};
const b = {provider: "openrouter", model: "baidu/ernie-5.5-flash-preview:free"};

test("the order selects which model synthesizes the final answer", () => {
  assert.deepEqual(resolveConsensusPair([a, b], key(a), key(b)), {first: a, second: b});
  assert.deepEqual(resolveConsensusPair([a, b], key(b), key(a)), {first: b, second: a});
});

test("reject duplicate, empty and no longer connected models", () => {
  assert.equal(resolveConsensusPair([a, b], key(a), key(a)), null);
  assert.equal(resolveConsensusPair([a, b], key(a), ""), null);
  assert.equal(resolveConsensusPair([b], key(a), key(b)), null);
});
