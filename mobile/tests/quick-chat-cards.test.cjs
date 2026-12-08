const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");
const source = (path) => readFileSync(join(__dirname, "..", "src", path), "utf8");
const ctx = {exports: {}};
vm.runInNewContext(ts.transpileModule(source("utils/quickChatCards.ts"), {
  compilerOptions: {module: ts.ModuleKind.CommonJS}
}).outputText, ctx);

test("only read-only mail and calendar shortcuts are offered with localized titles and prompts", () => {
  const cards = ctx.exports.QUICK_CHAT_CARDS;
  assert.equal(cards.map(c => c.id).join(","), "gmail,calendar");
  const strings = source("utils/uiLanguage.ts");
  for (const card of cards) {
    for (const key of [card.title, card.description, card.prompt]) {
      assert.ok(strings.includes(JSON.stringify(key)), key);
    }
  }
  assert.match(cards[0].prompt, /за сегодня.*ничего не отправляй/);
  assert.match(cards[1].prompt, /на этой неделе.*не создавай и не меняй/);
});

test("empty chat cards use the real sender read-only, excluding composer attachments and duplicate taps", () => {
  const chat = source("screens/ChatScreen.tsx");
  assert.match(chat, /ListEmptyComponent=\{[\s\S]*QUICK_CHAT_CARDS\.map/);
  assert.match(chat, /handleQuickCard\(t\(card\.prompt\)\)/);
  assert.match(chat, /await handleSend\(prompt\)/);
  assert.match(chat, /outgoingAttachments = quickPrompt \? \[\] : attachments/);
  assert.match(chat, /mode: quickPrompt \? "suggest" : runMode/);
  assert.match(chat, /if \(quickSendingRef\.current \|\| isStreaming\) return/);
});
