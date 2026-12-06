const { test } = require("node:test");
const assert = require("node:assert/strict");
const ts = require("typescript");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function load(filename, dependencies = {}) {
  const exports = {};
  const source = fs.readFileSync(path.join(__dirname, "../src", filename), "utf8");
  vm.runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, { exports, require: (key) => { assert.ok(dependencies[key], key); return dependencies[key]; } });
  return exports;
}
const matches = load("utils/androidContactMatches.ts");
const { parsePhoneCommand: parse } = load("utils/androidPhoneCommand.ts");
const plain = (value) => JSON.parse(JSON.stringify(value));
const contacts = [
  { contactId: "1", name: "Анна Петрова", phone: "+375290000001", label: "Мобильный" },
  { contactId: "1", name: "Анна Петрова", phone: "+375290000002", label: "Рабочий" },
  { contactId: "2", name: "Анна Иванова", phone: "+375290000003", label: "Мобильный" },
  { contactId: "3", name: "Антон", phone: "+375290000004", label: "" },
];

test("Russian dative names produce local contact queries, not phone actions", () => {
  assert.deepEqual(plain(parse("Позвони Анне").contact), { kind: "dial", name: "Анне" });
  assert.deepEqual(plain(parse("Подготовь SMS Анне, текст: буду позже").contact),
    { kind: "sms", name: "Анне", message: "буду позже" });
  assert.deepEqual(plain(matches.contactLookupFilters("Анне")), ["анне", "анн"]);
  assert.equal(parse("Позвони Анне").action, undefined);
});

test("preserves same-name contacts and multiple numbers without selecting one", () => {
  const entries = matches.rankContactNumbers("Анне", [...contacts, {...contacts[0]}]);
  assert.equal(entries.length, 3);
  assert.equal(entries.filter(x => x.contactId === "1").length, 2);
  assert.equal(entries.some(x => x.contactId === "2"), true);
  assert.equal(entries.some(x => x.contactId === "3"), false);
  assert.equal(matches.rankContactNumbers("Анна Петрова", contacts).length, 2);
});

test("fallback matching handles familiar inflections and does not return unrelated entries", () => {
  const others = [{ contactId: "8", name: "Андрей", phone: "80290000008", label: "" }];
  assert.equal(matches.rankContactNumbers("Андрею", others).length, 1);
  assert.equal(matches.rankContactNumbers("Сергею", others).length, 0);
  assert.equal(matches.rankContactNumbers("Анне", [ { ...contacts[0], phone: "*100#" } ]).length, 0);
});

test("constructs an SMS draft only after a caller supplies an explicit recipient", () => {
  const intent = parse("Подготовь SMS Анне: буду позже").contact;
  assert.equal(intent.kind, "sms");
  assert.deepEqual(plain(matches.actionForContact(intent, contacts[2])),
    {kind:"sms",phone:"+375290000003",message:"буду позже"});
  assert.equal(matches.actionForContact(intent, {...contacts[2], phone: "*100#" }), null);
});

function withPermission(result, initial = false, os = "android", bridge = true) {
  const calls = [];
  const launcher = load("utils/androidPhoneLauncher.ts", {
    "./androidContactMatches": matches,
    "expo": { requireOptionalNativeModule: () => bridge ? {
      lookupContactNumbers: async (...args) => { calls.push(["lookup",...args]); return contacts; },
      openDialer: async () => { calls.push(["dial"]); return true; },
      openSmsDraft: async () => { calls.push(["send"]); return true; },
    } : null },
    "react-native": { Platform: { OS: os }, PermissionsAndroid: {
      PERMISSIONS: { READ_CONTACTS: "android.permission.READ_CONTACTS" },
      RESULTS: { GRANTED:"granted", DENIED:"denied", NEVER_ASK_AGAIN:"never_ask_again" },
      check: async () => { calls.push(["check"]); return initial; },
      request: async () => { calls.push(["request"]); return result; },
    } },
  });
  return { launcher, calls };
}

test("permission denial and permanent denial never read contacts", async () => {
  for (const [permission, status] of [["denied","denied"], ["never_ask_again","blocked"]]) {
    const { launcher, calls } = withPermission(permission);
    assert.equal((await launcher.findAndroidContactNumbers("Анне")).status, status);
    assert.deepEqual(calls.map(x=>x[0]), ["check","request"]);
  }
});

test("only a granted Android lookup reads the local bridge and never opens dialer or SMS", async () => {
  const { launcher, calls } = withPermission("granted");
  const search = await launcher.findAndroidContactNumbers("Анне");
  assert.equal(search.status, "ok");
  assert.equal(search.entries.length, 3);
  assert.deepEqual(calls.map(x=>x[0]), ["check","request","lookup"]);
  for (const [os, supported] of [["ios",true], ["android",false]]) {
    const other = withPermission("granted", false, os, supported);
    assert.equal((await other.launcher.findAndroidContactNumbers("Анне")).status, "unsupported");
    assert.equal(other.calls.length, 0);
  }
});

test("contact lookup handles Cyrillic case, nicknames and surname inflections without choosing a recipient", () => {
  const alex = {contactId:"20",name:"Александр Петров",phone:"+375290000020",label:""};
  const local = [
    alex,
    { ...alex, contactId:"21", name:"Саша Петрова", phone:"+375290000021" },
    { ...alex, contactId:"22", name:"Алёна", phone:"+375290000022" },
    { ...alex, contactId:"23", name:"Лев", phone:"+375290000023" },
    { ...alex, contactId:"24", name:"Алексей Петров", phone:"+375290000024" },
  ];
  assert.equal(matches.rankContactNumbers("Александру Петрову", local)[0].contactId, "20");
  assert.ok(matches.rankContactNumbers("Саше", local).some(entry => entry.contactId === "20"));
  assert.equal(matches.rankContactNumbers("Алене", local)[0].contactId, "22");
  assert.equal(matches.rankContactNumbers("Льву", local)[0].contactId, "23");
  assert.equal(matches.rankContactNumbers("Александру", local).some(entry => entry.contactId === "24"), false);
});
