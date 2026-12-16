import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/components/googleConsent.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { googleChoices, needsGoogleConsent, connectionAccess } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);
const read = ["read", "email"];
const gmail = { id: "gmail", oauth_scope_presets: {
  read, send: [...read, "send"], compose: [...read, "compose"], modify: [...read, "modify"],
}};
const calendar = { id: "google_calendar", oauth_scope_presets: {
  read, events: [...read, "events"], send: [...read, "send"],
}};

test("only explicit Google task scopes are offered, read first", () => {
  assert.deepEqual(googleChoices(gmail).map(item => item.key), ["read", "send", "compose"]);
  assert.deepEqual(googleChoices(calendar).map(item => item.key), ["read", "events"]);
  assert.deepEqual(googleChoices(gmail)[0].scopes, read);
  assert.deepEqual(googleChoices(calendar)[1].scopes, [...read, "events"]);
  assert.deepEqual(googleChoices({ id: "gmail" }), []);
  assert.equal(needsGoogleConsent("gmail"), true);
  assert.equal(needsGoogleConsent("google_sheets"), false);
  assert.deepEqual(googleChoices({ ...gmail, id: "google_drive" }), []);
});

test("existing and legacy account permissions are shown honestly", () => {
  assert.equal(connectionAccess(gmail, read), "Только чтение");
  assert.equal(connectionAccess(gmail, [...read, "send"]), "Чтение и отправка");
  assert.equal(connectionAccess(gmail, [...read, "send", "compose"]), "Чтение, черновики и отправка");
  assert.equal(connectionAccess(calendar, [...read, "events"]), "Чтение и изменение событий");
  assert.match(connectionAccess(gmail, [...read, "modify"]), /проверьте доступ/);
  assert.match(connectionAccess(calendar, []), /проверьте доступ/);
});
