import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/hooks/openrouterPicker.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } });
const { isOpenRouterPickerModel: allowed, pickerModelLabel: label, OPENROUTER_QWEN_FLASH: qwen } =
  await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));

test("the picker adds Qwen as the sole explicit paid exception", () => {
  assert.equal(allowed(qwen), true);
  assert.equal(allowed("nvidia/nemotron-3.5-lightning:free"), true);
  assert.equal(allowed("qwen/another-paid-model"), false);
  assert.equal(label("openrouter", qwen, "Paid"), "Qwen3.8-Flash · Paid");
  assert.equal(label("dashscope", qwen, "Paid"), qwen);
});
