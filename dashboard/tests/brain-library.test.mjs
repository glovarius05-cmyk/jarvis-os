import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/components/brainLibrary.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { fileKind, librarySection, splitLibrary } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);

test("Markdown notes, hidden configuration, and generated attachments stay separate", () => {
  assert.equal(librarySection("wiki/Notes.MD"), "notes");
  assert.equal(librarySection(".obsidian/app.json"), "system");
  assert.equal(librarySection("nested/.config/Notes.md"), "system");
  assert.equal(librarySection("uploads/upload.md"), "attachments");
  assert.equal(librarySection("attachments/office-exports/result.pdf"), "attachments");
  assert.equal(librarySection("Draft.docx"), "attachments");
});

test("binary and active formats never go through the text editor", () => {
  assert.equal(fileKind("note.md"), "text");
  assert.equal(fileKind("diagram.png"), "image");
  assert.equal(fileKind("artifact.PDF"), "pdf");
  assert.equal(fileKind("diagram.svg"), "download");
  assert.equal(fileKind("result.odt"), "download");
});

test("sidebar counts files by section and sorts natural names without altering paths", () => {
  const file = (name, folder = "") => ({name, folder, path: folder ? `${folder}/${name}` : name, size: 20});
  const files = [file("Note 10.md", "wiki"), file("Note 2.md", "wiki"), file("config.json", ".obsidian"), file("doc.pdf")];
  const result = splitLibrary(files, "en");
  assert.deepEqual(result.counts, {notes: 2, attachments: 1, system: 1});
  assert.deepEqual(result.groups.notes[0][1].map((entry) => entry.path), ["wiki/Note 2.md", "wiki/Note 10.md"]);
  assert.equal(files[0].name, "Note 10.md");
});

test("personal notes appear first and newest creation date beats filename order", () => {
  const file = (name, folder, created_at) => ({name, folder, path: folder + "/" + name, size: 20, created_at});
  const result = splitLibrary([
    file("A-old.md", "wiki/notes", 10), file("Z-new.md", "wiki/notes", 20),
    file("No date.md", "wiki/notes", null), file("Other.md", "archive", 30),
  ], "en");
  assert.equal(result.groups.notes[0][0], "wiki/notes");
  assert.deepEqual(result.groups.notes[0][1].map(f => f.name), ["Z-new.md", "A-old.md", "No date.md"]);
});
