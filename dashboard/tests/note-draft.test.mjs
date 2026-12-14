import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/components/noteDraft.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { noteReviewRows, assembleNoteDraft, MAX_REVIEW_ROW_LENGTH, NOTE_REVIEW_PAGE_SIZE } =
  await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));

test("empty, heading-only and commented notes do not create a draft", () => {
  for (const note of ["", "# Проект\n\n## Итоги\n", "<!-- Anna\nOleg -->\n> Подсказка\n---"]) {
    assert.deepEqual(noteReviewRows(note), []);
    assert.equal(assembleNoteDraft("Проект.md", noteReviewRows(note)), "");
  }
});
test("only confirmed verbatim or edited rows are included; no date is inferred", () => {
  const rows = noteReviewRows("Анна пришлёт смету в среду. Олег проверит смету.\nПятница предложена, но не согласована.");
  assert.equal(rows.length, 3);
  assert.equal(assembleNoteDraft("Маяк.md", rows), "");
  rows[0].approved = true;
  rows[1] = { ...rows[1], text: "Олег проверит смету. Срок не согласован.", approved: true };
  const draft = assembleNoteDraft("Маяк.md", rows);
  assert.match(draft, /Тема: Итоги встречи: Маяк/);
  assert.match(draft, /Анна пришлёт смету в среду\./);
  assert.match(draft, /Олег проверит смету\. Срок не согласован\./);
  assert.doesNotMatch(draft, /пятниц|четверг/i);
});
test("long notes preserve rows beyond the first page", () => {
  const count = NOTE_REVIEW_PAGE_SIZE + 3;
  const rows = noteReviewRows(Array.from({ length: count }, (_, n) => `- Решение ${n + 1}`).join("\n"));
  assert.equal(rows.length, count);
  rows.at(-1).approved = true;
  const draft = assembleNoteDraft("Длинная.md", rows);
  assert.match(draft, new RegExp(`- Решение ${count}\\n$`));
  assert.doesNotMatch(draft, /Решение 1\b/);
});
test("blank and overlong approved rows cannot silently enter the draft", () => {
  const row = (text) => ({ source: text, text, approved: true });
  assert.equal(assembleNoteDraft("Маяк.md", [row(" "), row("a".repeat(MAX_REVIEW_ROW_LENGTH + 1))]), "");
});

test("Obsidian properties stay out of the draft while inline tags are kept", () => {
  assert.deepEqual(noteReviewRows("---\njarvis_note_status: archived\ntags: [маяк]\n---\n# Заголовок\n#маяк Анна пришлёт смету.").map(r => r.text), ["#маяк Анна пришлёт смету."]);
});
