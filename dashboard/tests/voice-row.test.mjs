import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/components/voiceRow.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const moduleUrl = "data:text/javascript;base64," + Buffer.from(outputText).toString("base64");
const { browserCalendarDay, extractRow, inspectRow, spokenDateReview, spokenDeadlineSuggestion, fieldOrder, rangeLikeAmount, rowCurrencies, swapColumn, rowPayload, sheetId } = await import(moduleUrl);

test("labelled dictation: Russian date and currency, decimal comma, no model", () => {
  assert.deepEqual(extractRow("Клиент Север, дата 5 декабря 2026 года, сумма 1 125,50, валюта евро."), {
    client: "Север", date: "05.12.2026", amount: "1 125,50", currency: "EUR",
  });
  assert.deepEqual(extractRow("Дата: 15.12.2026 Сумма: 12.34 Валюта: usd Клиент: Тест №1"), {
    client: "Тест №1", date: "15.12.2026", amount: "12.34", currency: "USD",
  });
});

test("speech punctuation after labels is not part of the date or decimal amount", () => {
  assert.deepEqual(extractRow("Клиент, Север, дата, 15 декабря 2022 года, сумма, 125,50, валюта, евро."), {
    client: "Север", date: "15.12.2022", amount: "125,50", currency: "EUR",
  });
  assert.equal(extractRow("Сумма,50").amount, "");
  assert.equal(extractRow("Сумма, 125, 50").amount, "");
});

test("known STT labels need structured context: exact screenshot, no inferred name/year", () => {
  const spoken = "Клиенд и юг, да-да, 14 декабря 2006 года сумма 122 валюта российский рубль.";
  assert.deepEqual(inspectRow(spoken), {
    fields: { client: "и юг", date: "14.12.2006", amount: "122", currency: "RUB" },
    approximate: ["client", "date"],
  });
  assert.equal(extractRow("Клиент Клиенд и Юг; Дата: 15.12.2026; Сумма: 122; Валюта: российского рубля").client, "Клиенд и Юг");
  assert.equal(extractRow("Клиент Клиенд и Юг; Дата: 15.12.2026; Сумма: 122; Валюта: российского рубля").currency, "RUB");
  assert.deepEqual(extractRow("Клиент Клиенд и Юг; да-да: 15.12.2026; сумма 122; валюта Российский рубль"), {
    client: "Клиенд и Юг", date: "15.12.2026", amount: "122", currency: "RUB",
  });
});

test("yes-yes is not a date for conversational, incomplete, impossible, or unstructured text", () => {
  for (const fragment of ["завтра", "14 декабря", "31 февраля 2006 года", "29 февраля 1900 года", "14 декабря 0000 года", "14 декабря 2006 года может быть"]) {
    const draft = inspectRow("Клиент Север; да-да, " + fragment + " сумма 122 валюта RUB");
    assert.equal(draft.fields.date, "");
    assert.ok(!draft.approximate.includes("date"));
  }
  for (const note of [
    "Да-да, 14 декабря 2006 года; сумма 122; валюта RUB",
    "Клиент Север, и я сказал да-да, 14 декабря 2006 года; сумма 122; валюта RUB",
    "Клиент Север, да-да, 14.12.2006",
    "Мы видели, как клиенд Север говорил об этом",
  ]) assert.equal(extractRow(note).date, "");
  assert.equal(extractRow("Клиент Север; да‑да: 29 февраля 2000 года; сумма 12; валюта RUB").date, "29.02.2000");
  assert.equal(extractRow("Валюта рубль").currency, "");
  assert.equal(extractRow("Валюта российский рубль или евро").currency, "");
});

test("second manual QA transcript: сто → 100, preserving the actual ASR year", () => {
  const spoken = "Клиент, юг, дата, 15 декабря 2006 года, сумма, сто, валюта, российский рубль.";
  assert.deepEqual(inspectRow(spoken), {
    fields: { client: "юг", date: "15.12.2006", amount: "100", currency: "RUB" },
    approximate: ["date", "amount"],
  });
});

test("Russian cardinal amounts and explicit fractional forms normalize with no rounding", () => {
  for (const [spoken, expected] of [
    ["пять", "5"], ["сто", "100"], ["сто двадцать пять", "125"], ["семьсот одиннадцать", "711"],
    ["тысяча", "1000"], ["две тысячи триста сорок один", "2341"],
    ["один миллиард два миллиона три тысячи четыре", "1002003004"],
    ["сто целых пять сотых", "100,05"], ["двенадцать целых пятьдесят шесть сотых", "12,56"],
    ["ноль целых пять десятых", "0,5"], ["сто запятая ноль пять", "100,05"], ["сто запятая пять", "100,5"],
    ["двадцать одна целая одна десятая", "21,1"],
    ["сто запятая пятьдесят", "100,50"], ["сто запятая пятьдесят один", "100,51"],
  ]) {
    assert.equal(extractRow("Сумма: " + spoken + "; Валюта: рубль российский").amount, expected, spoken);
  }
});

test("unrecognized, mixed, signed, zero and excess-precision amounts remain invalid for owner review", () => {
  for (const spoken of [
    "минус сто", "плюс сто", "сто 25", "100 пятьдесят", "сто и пять", "сто либо двести",
    "двадцать сто", "сто двадцать пять шесть", "пять миллион", "тысячи", "ноль тысяч",
    "тысяча тысяча", "две тысячи один миллион", "сто целых пять", "сто целых двадцать десятых",
    "сто целых пять тысячных", "сто запятая один два три", "сто запятая двести", "ноль запятая ноль ноль",
    "сто рублей пятьдесят копеек", "сто запитая пять", "полторы тысячи",
  ]) {
    const result = inspectRow("Сумма: " + spoken + "; Валюта: RUB");
    assert.equal(result.fields.amount, spoken);
    assert.deepEqual(result.approximate, []);
  }
});

test("complete spoken dates keep their explicit years; missing or impossible dates are not invented", () => {
  for (const [spoken, expected] of [
    ["пятнадцатое декабря две тысячи шестого года", "15.12.2006"],
    ["пятнадцатое декабря, две тысячи шестой год", "15.12.2006"],
    ["тридцать первое декабря две тысячи двадцать шестого года", "31.12.2026"],
    ["двадцать четвёртого марта 2024 года", "24.03.2024"],
    ["двадцать девятое февраля две тысячи двадцать четвёртого года", "29.02.2024"],
    ["первое января двухтысячного года", "01.01.2000"],
    ["пятнадцать декабря одна тысяча девятьсот девяносто девятого", "15.12.1999"],
    ["1.1.2026", "01.01.2026"],
    ["15 декабря 2006 г.", "15.12.2006"],
  ]) assert.equal(extractRow("Дата: " + spoken + "; Сумма: сто").date, expected, spoken);
  for (const spoken of [
    "пятнадцатого декабря", "15 декабря 26 года", "15 декабря двадцать шестого года",
    "двадцать девятое февраля две тысячи двадцать пятого года", "тридцать первое ноября 2026",
    "пятнадцатого декабря две тысячи тридцать четыре пять",
  ]) {
    const result = inspectRow("Дата: " + spoken + "; Сумма: 100; Валюта: RUB");
    assert.equal(result.fields.date, spoken);
    assert.deepEqual(result.approximate, []);
  }
  assert.equal(extractRow("Клиент Юг; да-да, пятнадцатого декабря две тысячи шестого года; сумма сто; валюта RUB").date, "15.12.2006");
});

test("no inferred dates, no silent sign changes, rounding or ambiguous currency mapping", () => {
  assert.equal(extractRow("До 10 декабря, сумма 0, валюта евро").date, "");
  assert.equal(extractRow("Клиент Север, дата 29.02.2025, сумма -125, валюта рубли").amount, "-125");
  assert.equal(extractRow("Валюта рубли").currency, "");
  for (const value of ["1,234", "1.2.3", "125,,50", "125.,50", "125,-50", "–125", "NaN", "3e2", "0", "+12"]) {
    assert.equal(extractRow("Сумма " + value).amount, value);
  }
  assert.equal(extractRow("Сумма 12, 34").amount, "");
  assert.equal(extractRow("Сумма 12. 34").amount, "");
  assert.equal(extractRow("Сумма 12 ,34").amount, "");
});

test("conflicting values are blank; comments, quoted text, fenced code and metadata are not fields", () => {
  const note = ["---", "клиент: Скрытый", "---", "# Валюта USD", "> Дата: вчера", "%% сумма 90 %%", "<!-- сумма 12 -->",
    "~~~", "Клиент: чужой", "~~~", "**Клиент:** Озеро", "- Дата: 2026-12-15", "Сумма: 100; сумма: 120; сумма: 130", "Валюта: BYN"].join("\n");
  assert.deepEqual(extractRow(note), { client: "Озеро", date: "2026-12-15", amount: "", currency: "BYN" });
});

test("exact 2016 screenshot preserves the year; current-year alternative is an explicit choice", () => {
  const captured = { year: 2026, month: 12, day: 15 };
  const text = "Клиент, юг, дата, 14 декабря 2016 года, сумма, сто, валюта, российский рубль.";
  const draft = inspectRow(text, captured);
  assert.deepEqual(draft.fields, { client: "юг", date: "14.12.2016", amount: "100", currency: "RUB" });
  assert.deepEqual(spokenDateReview(draft.fields.date, captured), {
    original: "14.12.2016", thisYear: "14.12.2026", requiresChoice: true,
  });
  assert.equal(spokenDateReview("14.12.2026", captured), null);
  assert.deepEqual(spokenDateReview("2025-12-14", captured), {
    original: "14.12.2025", thisYear: "14.12.2026", requiresChoice: false,
  });
  assert.equal(spokenDateReview("29.02.2025", captured), null);
  assert.deepEqual(spokenDateReview("29.02.2024", captured), {
    original: "29.02.2024", thisYear: null, requiresChoice: true,
  });
});

test("explicit relative dates cross year and leap-day boundaries without guessing unspoken years", () => {
  const newYear = browserCalendarDay(new Date(2027, 0, 1, 0, 15));
  assert.deepEqual(newYear, { year: 2027, month: 1, day: 1 });
  assert.equal(inspectRow("Дата: сегодня", newYear).fields.date, "01.01.2027");
  const yesterday = inspectRow("Дата: вчера", newYear);
  assert.equal(yesterday.fields.date, "31.12.2026");
  assert.equal(yesterday.relativeDate, true);
  assert.equal(inspectRow("Дата: 14 декабря этого года", newYear).fields.date, "14.12.2027");
  assert.equal(inspectRow("Дата: 14.12 в этом году", newYear).fields.date, "14.12.2027");
  assert.equal(inspectRow("Дата: двадцать пятое января текущего года", newYear).fields.date, "25.01.2027");
  assert.equal(inspectRow("Дата: 14 декабря", newYear).fields.date, "14 декабря");
  assert.equal(inspectRow("Дата: 14 декабря 2016 этого года", newYear).fields.date, "14 декабря 2016 этого года");
  assert.equal(inspectRow("Дата: 29 февраля этого года", newYear).fields.date, "29 февраля этого года");
  assert.equal(inspectRow("Дата: вчера или сегодня", newYear).fields.date, "вчера или сегодня");
  assert.equal(inspectRow("Клиент Юг, да-да, вчера, сумма сто, валюта RUB", newYear).fields.date, "");
  assert.equal(inspectRow("Дата: вчера; Дата: сегодня", newYear).relativeDate, undefined);
  assert.equal(inspectRow("Дата: вчера", { year: 2024, month: 3, day: 1 }).fields.date, "29.02.2024");
  assert.equal(inspectRow("Дата: вчера", { year: 2100, month: 3, day: 1 }).fields.date, "28.02.2100");
  assert.equal(inspectRow("Дата: 29 февраля этого года", { year: 2024, month: 3, day: 1 }).fields.date, "29.02.2024");
});

test("clipped currency label works only for one recognized currency in a structured dictation", () => {
  const spoken = "клиент юк, дата 14 декабря 2026 года, сумма сто, валют российский рубль";
  assert.deepEqual(extractRow(spoken), { client: "юк", date: "14.12.2026", amount: "100", currency: "RUB" });
  assert.deepEqual(extractRow("клиент юк, дата 14 декабря 2026 года, сумма сто, валют EUR"), {
    client: "юк", date: "14.12.2026", amount: "100", currency: "EUR",
  });
  for (const text of [
    "курс валют российский рубль", "Сумма сто, валют российский рубль", "Клиент юк; дата 14.12.2026; сумма сто, курс валют российский рубль",
    "Клиент юк; дата 14.12.2026; сумма сто, валют рубль", "Клиент юк; дата 14.12.2026; сумма сто, валют российский рубль или евро",
  ]) assert.equal(extractRow(text).currency, "");
});

test("latest physical transcript recognizes Крент only in a full row and retains the actual client", () => {
  const transcript = "Крент Юг, дата 14 декабря 2026 года, сумма 100 валюта белоруски рубли.";
  assert.deepEqual(inspectRow(transcript), {
    fields: { client: "Юг", date: "14.12.2026", amount: "100", currency: "BYN" },
    approximate: ["client", "date"],
  });
  assert.equal(extractRow("Крент Юг, дата 14 декабря 2026 года, сумма 100 валют белоруски рубли.").currency, "BYN");
  assert.equal(extractRow("Клиент Крент Юг, дата 14 декабря 2026 года, сумма 100 валюта BYN.").client, "Крент Юг");
  for (const text of [
    "Крент Юг",
    "Крент Юг, дата 14.12.2026, сумма 100",
    "В этом заказе Крент Юг, дата 14.12.2026, сумма 100, валюта BYN",
    "Крент Юг, сумма 100, дата 14.12.2026, валюта BYN",
    "Хлиент Юг, дата 14.12.2026, сумма 100, валюта BYN",
  ]) assert.equal(extractRow(text).client, "");
});

test("only the five selectable codes are returned and inflected currencies are recognized", () => {
  assert.deepEqual(rowCurrencies.map(({ code }) => code), ["BYN", "RUB", "EUR", "USD", "PLN"]);
  for (const [expected, examples] of [
    ["BYN", ["byn", "белорусский рубль", "белорусского рубля", "белорусским рублём", "беларусского рубля", "белорусские рубли", "белоруски рубли"]],
    ["RUB", ["Rub", "российский рубль", "российских рублей", "российскими рублями", "рубль российский"]],
    ["EUR", ["euR", "евро", "euro"]],
    ["USD", ["USD", "доллар США", "долларов США", "доллары", "американским долларом", "американских долларов"]],
    ["PLN", ["pln", "польский злотый", "польских злотых", "польскими злотыми", "złote", "polskich złotych"]],
  ]) for (const phrase of examples) assert.equal(extractRow("Валюта: " + phrase + ".").currency, expected, phrase);
});

test("ambiguous and unsupported currency stays empty and can be selected by the owner", () => {
  for (const phrase of [
    "рубль", "руб", "рубли", "рупия", "тенге", "CAD", "доллар Канады", "белоруский", "B Y N", "$",
    "RUB, BYN", "EUR. USD", "RUB/BYN", "EUR или USD", "RUB; BYN", "RUB; или CAD", "RUB; или юани",
    "злотые или евро", "российский рубль плюс евро", "белорусский рубль, евро",
    "RUB; валют EUR", "EUR; рубли", "BYN; EUR и USD",
  ]) assert.equal(extractRow("Валюта: " + phrase).currency, "", phrase);
  assert.equal(inspectRow("Валюта рубли").currencyPhrase, "рубли");
  assert.equal(extractRow("Валюта RUB; Валюта BYN").currency, "");
  assert.equal(extractRow("Валюта EUR; личное примечание").currency, "EUR");
});

test("physical transcript uses 158000 and keeps 12 October 2027, the name and BYN", () => {
  const text = "Крент Север, дата 12 октября 2027 года, сумма 158 тысяч, колонка валюта белорусские рубли.";
  assert.deepEqual(inspectRow(text), {
    fields: { client: "Север", date: "12.10.2027", amount: "158000", currency: "BYN" },
    approximate: ["client", "date", "amount"],
  });
  assert.equal(extractRow("Крент Север, дата 12 октября 2027 года, сумма 158 тысяч колонка валют белорусские рубли.").currency, "BYN");
});

test("digit scales, word groups and subordinate amounts use exact totals without rounding", () => {
  for (const [spoken, expected] of [
    ["158 тысяч", "158000"], ["158 тысяч 250", "158250"], ["158 тысяч двести пятьдесят", "158250"],
    ["1,5 тысячи", "1500"], ["1.25 тыс.", "1250"], ["0,01 тысячИ", "10"],
    ["2 млн 158 тысяч", "2158000"], ["2 млн. 158 тыс. 250,51", "2158250,51"],
    ["два миллиона 158 тысяч 250", "2158250"], ["1580 тысяч", "1580000"],
    ["2 млн 1,5 тысячи", "2001500"], ["2 тыс 50,05", "2050,05"],
    ["999 млрд 999 млн 999 тыс 999,99", "999999999999,99"],
  ]) assert.equal(extractRow("Сумма: " + spoken + "; колонка Валюта: BYN").amount, expected, spoken);
});

test("ambiguous or out-of-range scaled amounts stay invalid rather than being truncated", () => {
  for (const spoken of [
    "-158 тысяч", "минус 158 тысяч", "+1 млн", "158 тысяча", "два млн 158 тысяча",
    "158 тысяч 2500", "158 тысяч 1000", "158 тысяч 1 млн", "158 тыс 1 тыс",
    "158 тысяч тысяч", "1000 млрд", "1000,12 млрд", "1,234 тысячи", "0,001 млн",
    "1,5 тысячи 250", "1,5 млн 100 тысяч", "2 тыс 20,005", "1,5 миллионов", "1,5 тыс 0",
    "сто 25 тысяч", "2, 5 млн", "2 млн, 158 тысяч", "2 тыс 250 колонка", "к концу 158 тысяч",
    "158 тысяч; 250", "158 тысяч\n250", "158 тысяч! двести пятьдесят",
  ]) {
    const result = inspectRow("Сумма: " + spoken + "; Валюта: BYN");
    assert.ok(!result.approximate.includes("amount"), spoken);
    assert.ok(result.fields.amount === spoken || result.fields.amount === "", spoken);
  }
});

test("column phrase is only an immediate label prefix; names and amounts aren't scrubbed", () => {
  assert.deepEqual(extractRow("Колонка клиент ООО Колонка Север; колонка дата 12.10.2027; колонка сумма 158 тысяч; колонка валюта белорусские рубли"),
    { client: "ООО Колонка Север", date: "12.10.2027", amount: "158000", currency: "BYN" });
  assert.equal(extractRow("Клиент ПП Колонка; Сумма 158 тысяч").client, "ПП Колонка");
  assert.equal(extractRow("Сумма 158 тысяч, колонка другая валюта BYN").amount, "158 тысяч, колонка другая");
  assert.equal(extractRow("Сумма 158 тысяч колонка").amount, "158 тысяч колонка");
});

test("contextual amount label recovers the confirmed-date and qualified-currency fields, not the range", () => {
  const transcript = "Клиент Тест Моторс, дата 14 декабря 2027 года, в сумма 150-285, валюта белорусские рубри.";
  const draft = inspectRow(transcript);
  assert.deepEqual(draft.fields, { client: "Тест Моторс", date: "14.12.2027", amount: "150-285", currency: "BYN" });
  assert.equal(rangeLikeAmount(draft.fields.amount), true);
  const clarified = transcript.replace("150-285", "сто пятьдесят тысяч двести восемьдесят пять");
  assert.deepEqual(extractRow(clarified), { client: "Тест Моторс", date: "14.12.2027", amount: "150285", currency: "BYN" });
  assert.deepEqual(extractRow("Клиент Тест Моторс, дата 14 декабря 2027 года в сумме 150000, валюта белорусские рубри."),
    { client: "Тест Моторс", date: "14.12.2027", amount: "150000", currency: "BYN" });
  assert.equal(extractRow("Клиент Тест Моторс; дата сегодня; в сумме сто; валюта BYN").amount, "");
  assert.equal(inspectRow("Клиент Тест Моторс; дата сегодня; в сумме сто; валюта BYN",
    {year: 2026, month: 12, day: 15}).fields.amount, "100");
});

test("ordinary or ambiguous filler speech is not treated as a label", () => {
  assert.equal(extractRow("Клиент ООО В Сумме; дата 14.12.2027; сумма 150; валюта BYN").client, "ООО В Сумме");
  assert.equal(extractRow("Клиент Тест, дата 14 декабря, в сумме 150, валюта BYN").amount, "");
  assert.equal(extractRow("Клиент Тест, обещания в сумме 150, валюта BYN").amount, "");
  assert.equal(extractRow("Дата 14 декабря 2027, в сумма 150, валюта BYN").amount, "");
  assert.equal(extractRow("Клиент Тест, дата 14 декабря 2027, в сумма 150").amount, "");
  assert.equal(extractRow("Клиент Тест, дата 14 декабря 2027, сумма 100; в сумме 200; валюта BYN").amount, "");
  for (const label of ["рубри", "белорусские рубри или евро", "белорусские рубри; российские рубри", "BYN; рубри"]) {
    assert.equal(extractRow("Валюта " + label).currency, "");
  }
});

test("ranges retain both endpoints; one positive numeric edit is not marked as a range", () => {
  for (const input of ["150-285", "150–285", "150 ‑ 285", "150 − 285", "от 150 до 285", "от ста до двухсот", "сто — двести", "сто — 285"]) {
    assert.equal(rangeLikeAmount(input), true, input);
    assert.equal(extractRow("Сумма " + input).amount, input);
  }
  for (const input of ["150 285", "150285", "250,75", "150.28", "−150", "-150", "", "рубли"]) {
    assert.equal(rangeLikeAmount(input), false, input);
  }
});

test("saved notes never reinterpret old relative language against the current device", () => {
  assert.equal(extractRow("Дата вчера").date, "вчера");
  assert.equal(extractRow("Дата 14 декабря этого года").date, "14 декабря этого года");
  assert.equal(extractRow("Дата 14 декабря 2016").date, "14.12.2016");
});

test("same instant in two timezones follows the browser calendar, not UTC", () => {
  const script = "const { browserCalendarDay, inspectRow } = await import(" + JSON.stringify(moduleUrl) + ");"
    + "const day = browserCalendarDay(new Date('2027-01-01T00:30:00Z'));"
    + "console.log(JSON.stringify([inspectRow('Дата сегодня',day).fields.date, inspectRow('Дата вчера',day).fields.date, inspectRow('Дата 14 декабря этого года',day).fields.date]));";
  const run = (TZ) => JSON.parse(execFileSync(process.execPath, ["--input-type=module", "-e", script], {
    env: { ...process.env, TZ }, encoding: "utf8",
  }));
  assert.deepEqual(run("Europe/Minsk"), ["01.01.2027", "31.12.2026", "14.12.2027"]);
  assert.deepEqual(run("America/Los_Angeles"), ["31.12.2026", "30.12.2026", "14.12.2026"]);
});

test("mapping swaps two columns without a duplicate, preserving original order", () => {
  assert.deepEqual(swapColumn(fieldOrder, 0, "amount"), ["amount", "date", "client", "currency"]);
  assert.deepEqual(fieldOrder, ["client", "date", "amount", "currency"]);
});

test("payload strips source, unexpected keys, non-Google hosts and sharing parameters", () => {
  const fields = { ...extractRow("Клиент Лес; Дата 15.12.2026; Сумма 125; Валюта EUR; Секрет"), note: "Секрет" };
  const sheets = { kind: "sheets", spreadsheet_id: "https://docs.google.com/spreadsheets/d/abc-123_xyz/edit?usp=Секрет#gid=1",
    account_id: "qa", sheet: " Лист1 ", source: "Секрет" };
  const payload = rowPayload("id", sheets, fieldOrder, fields);
  assert.deepEqual(payload, { draft_id: "id", columns: fieldOrder,
    target: { kind: "sheets", account_id: "qa", spreadsheet_id: "abc-123_xyz", sheet: "Лист1" },
    fields: { client: "Лес", date: "15.12.2026", amount: "125", currency: "EUR" } });
  assert.deepEqual(rowPayload("id", { ...sheets, kind: "calc" }, fieldOrder, fields).target, { kind: "calc" });
  for (const value of ["https://docs.google.com.invalid/spreadsheets/d/abc", "not a link", "https://example.org/"]) {
    assert.equal(sheetId(value), "");
  }
});

test("numeric spoken dates support zero-prefixed month and short year without guessing lost words", () => {
  const captured = {year: 2026, month: 12, day: 16};
  for (const [raw, expected] of [
    ["15 ноль первое 28", "15.01.2028"],
    ["15 T ноль первое 28", "15.01.2028"],
    ["пятнадцать, ноль первое, двадцать восемь", "15.01.2028"],
    ["15.01.28", "15.01.2028"],
    ["15, 01, 28", "15.01.2028"],
    ["28, 0,1, 2020", "28.01.2020"],
    ["29 02 24", "29.02.2024"],
    ["29, 0, 2, 24", "29.02.2024"],
    ["15 1 две тысячи двадцать восьмого", "15.01.2028"],
  ]) {
    const row = inspectRow("Клиент Север, дата "+raw+", сумма 156,585, валюта BYN", captured);
    assert.equal(row.fields.date, expected, raw);
    assert.equal(row.fields.amount, "156,585", raw);
    assert.equal(row.relativeDate, undefined, raw);
    assert.equal(spokenDateReview(row.fields.date, captured)?.requiresChoice, true, raw);
  }
  for (const raw of ["15, 0, 28", "15, 0, 4, 20, 9", "31, 04, 28", "29.02.25", "15 ноль первое", "15, 13, 28", "15 или 16 01 28", "15, 01, 2"]) {
    assert.equal(inspectRow("Дата: "+raw, captured).fields.date, raw, raw);
  }
});

test("live feedback: masculine ordinal date and paused thousands are reviewable, not guessed", () => {
  const day = {year:2026, month:12, day:16};
  for (const phrase of ["пятнадцатый ноль восьмое двадцать восьмое", "пятнадцатого, ноль восьмого, двадцать восьмого"]) {
    assert.equal(inspectRow("Дата, "+phrase+", сумма, пятнадцать тысяч, валюта USD",day).fields.date,"15.08.2028");
  }
  const fields = inspectRow("Клиент Тест, дата, 15, 0, 4, 20, 8, сумма, 15, 685, валюта, доллара США.",day).fields;
  assert.equal(fields.date, "15, 0, 4, 20, 8");
  assert.equal(fields.amount, "15, 685");
  assert.equal(extractRow("Сумма: пятнадцать тысяч").amount,"15000");
  assert.equal(extractRow("Сумма: пятнадцать тысяч шестьсот восемьдесят пять").amount,"15685");
  assert.equal(extractRow("Сумма: 15,68").amount,"15,68");
});

test("a deadline in a clearly dictated row is a suggestion, never a filled date", () => {
  const phrase = "Клиент Север, Иван Иванович, до 15 января 2028 года, сумма 4200 валюта российские рубли.";
  assert.deepEqual(spokenDeadlineSuggestion(phrase),{date:"15.01.2028",client:"Север Иван Иванович"});
  assert.equal(inspectRow(phrase).fields.date,"");
  assert.equal(inspectRow(phrase).fields.amount,"4200");
  for (const raw of [
    "До 15 января 2028 года, сумма 4200",
    "Клиент Север, до 15 января, сумма 4200",
    "Клиент Север, до 15 января 2028 или 16 января 2028, сумма 4200",
    "Клиент Север, до 31 февраля 2028 года, сумма 4200",
  ]) assert.equal(spokenDeadlineSuggestion(raw),null,raw);
});
