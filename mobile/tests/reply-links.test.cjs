const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

function load(file, requireStub) {
  const exports = {};
  const source = fs.readFileSync(path.join(__dirname, "../src", file), "utf8");
  vm.runInNewContext(ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, { exports, require: requireStub, URL });
  return exports;
}

const { splitReplyLinks } = load("utils/replyLinks.ts");
const base = "https://jarvis.example";
const tokens = (message, server = base) => JSON.parse(JSON.stringify(splitReplyLinks(message, server)));
const links = (message, server) => tokens(message, server).filter(segment => segment.url);

test("keeps labelled links, bare URLs and angle autolinks tappable without trailing punctuation", () => {
  assert.deepEqual(links("Открой [Сайт](https://example.org/a_(b)) или (https://example.com/путь?q=1), затем <https://example.net>."),
    [
      { text: "Сайт", url: "https://example.org/a_(b)" },
      { text: "https://example.com/путь?q=1", url: "https://example.com/путь?q=1" },
      { text: "https://example.net", url: "https://example.net" },
    ]);
});

test("resolves Jarvis PDF links against the configured server but does not attach credentials", () => {
  const pdf = "/api/brain/raw?path=attachments%2Foffice-exports%2Freport.pdf&brain=Brain+Default&download=true";
  assert.deepEqual(links(`[Скачать PDF](${pdf})`, "https://jarvis.example:8443/"), [
    { text: "Скачать PDF", url: "https://jarvis.example:8443" + pdf },
  ]);
  assert.deepEqual(links(pdf), [{ text: pdf, url: base + pdf }]);
  assert.deepEqual(links(pdf, "https://user:pw@jarvis.example"), []);
});

test("leaves unsupported schemes, off-site relative URLs, Markdown images, and URLs in code inert", () => {
  for (const message of [
    "[x](javascript:alert(1))", "[x](file:///etc/hosts)", "[x](content://provider/file)",
    "[x](intent://app)", "[x](data:text/html,a)", "[x](//site.example)",
    "[x](/api/brain/delete?path=report.pdf)", "[x](https://user@site.example)",
    "[x](https://u:p@site.example)", "[x](https://site.example\\@elsewhere.example)",
    "https://%65xample.com/", "[x](https://example.com/\u202eabc)", "https:///example.com",
    "![image](https://example.com/image.jpg)", "`https://example.com`", "```\nhttps://example.com",
    "~~~\nhttps://example.com\n~~~", "\\[escaped](https://example.com)", "file://https://example.com",
  ]) assert.deepEqual(links(message), [], message);
  assert.deepEqual(links("```js\nhttps://bad.example\n```\nhttps://good.example"),
    [{ text: "https://good.example", url: "https://good.example" }]);
});

test("native reply renders independent links that open only on a tap, not during streaming", async () => {
  const opened = [];
  const errors = [];
  const jsx = (type, props) => ({ type, props });
  const { ReplyText } = load("components/ReplyText.tsx", name => ({
    "react/jsx-runtime": { jsx, jsxs: jsx },
    "react": { memo: fn => fn, useMemo: fn => fn() },
    "react-native": {
      Text: "Text", StyleSheet: { create: value => value },
      Alert: { alert: msg => errors.push(msg) },
      Linking: { openURL: async url => {
        opened.push(url);
        if (url.endsWith("unavailable")) throw Error("no handler");
      } },
    },
    "../constants/theme": { COLORS: { sky: "#38bdf8" } },
    "../utils/replyLinks": { splitReplyLinks },
    "../utils/uiLanguage": { translate: (_, msg) => msg },
  })[name]);
  const props = { content: "[One](https://first.example) [Two](https://second.example/unavailable)", baseUrl: base, language: "ru", style: {} };
  assert.equal(ReplyText({ ...props, complete: false }).props.children, props.content);
  assert.deepEqual(opened, []);
  const nodes = ReplyText(props).props.children.filter(node => node?.props?.onPress);
  assert.equal(nodes.length, 2);
  assert.equal(nodes[0].props.accessibilityRole, "link");
  nodes[1].props.onPress();
  await Promise.resolve();
  assert.deepEqual(opened, ["https://second.example/unavailable"]);
  assert.deepEqual(errors, ["Не удалось открыть ссылку"]);
});
