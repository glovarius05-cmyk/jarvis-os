import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const file = new URL("../src/components/PublicWebQuote.tsx", import.meta.url);
const { outputText } = ts.transpileModule(fs.readFileSync(file, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
});
const output = { exports: {} };
new Function("module", "exports", "require", outputText)(output, output.exports, createRequire(file));
const { PublicWebQuote, readPublicWebQuote } = output.exports;

test("quote renders literally; only the server-selected source becomes a link", () => {
  const text = 'Use add_note(note). <img src=x onerror=alert(1)> **bold** https://untrusted.example/';
  const source = "https://docs.python.org/3.13/tutorial/errors.html";
  const quote = readPublicWebQuote({ text, source });
  assert.deepEqual(quote, { text, source });
  const html = renderToStaticMarkup(createElement(PublicWebQuote, { quote }));
  assert.match(html, /<blockquote[^>]*>Use add_note\(note\)\./);
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt; \*\*bold\*\* https:\/\/untrusted\.example\//);
  assert.doesNotMatch(html, /<img\b|<strong>|href="https:\/\/untrusted/);
  assert.equal((html.match(/<a /g) || []).length, 1);
  assert.ok(html.includes('href="' + source + '"') && html.includes('rel="noopener noreferrer"'));
});

test("invalid quote metadata cannot make a link", () => {
  for (const source of [
    "javascript:alert(1)", "/api/brain/raw?path=secret", "https://user:pass@example.test/",
    "https://example.test/?token=hidden", "https://example.test/#fragment",
    "https://example.test/\\evil", "https://example.test/\n",
  ]) assert.equal(readPublicWebQuote({ text: "excerpt", source }), null);
  assert.equal(readPublicWebQuote({ text: "", source: "https://example.test/" }), null);
  assert.equal(readPublicWebQuote({ text: "x".repeat(641), source: "https://example.test/" }), null);
});
