import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/components/TeamView.tsx", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
    jsx: ts.JsxEmit.ReactJSX,
  },
});
const view = {};
runInNewContext(outputText, { exports: view, require: createRequire(import.meta.url) });
const { teamWorkspaceOrigin, TeamView } = view;
const host = "alice.jarvis.example";
const workspace = "https://chat-a.team.example";
const display = (origin, t = key => key) => renderToStaticMarkup(createElement(TeamView, { origin, t }));

test("only a bare HTTPS DNS origin on a different host is allowed", () => {
  for (const url of [workspace, workspace + "/"]) assert.equal(teamWorkspaceOrigin(url, host), workspace);
  assert.equal(teamWorkspaceOrigin("https://a.co", host), "https://a.co");
  assert.equal(teamWorkspaceOrigin(workspace, "CHAT-A.TEAM.EXAMPLE."), null);
  const maxName = ["a".repeat(63), "b".repeat(63), "c".repeat(63), "d".repeat(61)].join(".");
  assert.equal(teamWorkspaceOrigin("https://" + maxName, host), "https://" + maxName);
  assert.equal(teamWorkspaceOrigin("https://" + maxName + "d", host), null);
});

test("missing or malformed config fails closed, including browser-normalised inputs", () => {
  for (const value of [
    undefined, null, false, {}, [], "", "http://team.example", "//team.example", "javascript:alert(1)",
    "https://" + host, "https://localhost", "https://a.localhost", "https://host", "https://127.0.0.1",
    "https://[::1]", "https://127.1", "https://team.1", "https://example.x", "https://xn--a.example",
    "https://команда.рф", "https://te_am.example", "https://team..example", "https://-a.example",
    "https://a-.example", "https://host.example.", "https://" + "a".repeat(64) + ".example",
    "https://alice:secret@team.example", "https://@team.example", "https://team%2eexample",
    " " + workspace, workspace + "\n", workspace + ":443", workspace + ":1234", workspace + "//",
    workspace + "/../", workspace + "/join", workspace + "?token=secret", workspace + "?",
    workspace + "#", workspace + "/#private", workspace + "\\@elsewhere.example",
  ]) assert.equal(teamWorkspaceOrigin(value, host), null, String(value));
});

test("removing a workspace while open leaves no link to the previous team", () => {
  const html = display(null);
  assert.match(html, /role="status"/);
  assert.match(html, /team\.unavailable/);
  assert.doesNotMatch(html, /href=|<iframe|<form|<script|<img|<link/);
});

test("RU, EN and PL show only the approved destination in a separate tab, without a referrer", () => {
  for (const locale of ["ru", "en", "pl"]) {
    const dict = JSON.parse(fs.readFileSync(new URL("../src/i18n/" + locale + ".json", import.meta.url), "utf8"));
    const t = key => {
      assert.ok(dict[key]?.trim(), locale + " missing " + key);
      return dict[key];
    };
    const html = display(workspace, t);
    display(null, t);
    assert.ok(html.includes(t("nav.team")) && html.includes(t("team.open")));
    assert.equal((html.match(/href=/g) || []).length, 1);
    assert.ok(html.includes('href="' + workspace + '"'));
    assert.match(html, /target="_blank"/);
    assert.match(html, /rel="noopener noreferrer"/);
    assert.match(html, /referrerPolicy="no-referrer"/i);
    assert.doesNotMatch(html, /<iframe|<form|<script|<img|<link/);
  }
});
