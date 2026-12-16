import type { RowDestination, RowDraft, RowField } from "../api/client";

export const fieldOrder: RowField[] = ["client", "date", "amount", "currency"];
export const labels = { client: "Клиент", date: "Дата", amount: "Сумма", currency: "Валюта" };
const months = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(" ");
export const rowCurrencies = [
  { code: "BYN", label: "Белорусский рубль" },
  { code: "RUB", label: "Российский рубль" },
  { code: "EUR", label: "Евро" },
  { code: "USD", label: "Доллар США" },
  { code: "PLN", label: "Польский злотый" },
] as const;
type CurrencyCode = typeof rowCurrencies[number]["code"];

const currencyNames = new Map<string, CurrencyCode>(rowCurrencies.map(({ code }) => [code.toLowerCase(), code]));
function currencyAliases(code: CurrencyCode, names: string[]) {
  for (const name of names) currencyNames.set(name, code);
}
const rubleForms = "рубль рубля рублю рублем рубле рубли рублей рублям рублями рублях".split(" ");
const adjectiveForms = ["ский", "ского", "скому", "ским", "ском", "ские", "ских", "ским", "скими", "ских"];
for (const [code, roots] of [
  ["BYN", ["белорус", "беларус"]],
  ["RUB", ["россий", "рус"]],
] as const) {
  for (const root of roots) {
    currencyAliases(code, rubleForms.map((form, i) => root + adjectiveForms[i] + " " + form));
    currencyAliases(code, rubleForms.map((form, i) => form + " " + root + adjectiveForms[i]));
  }
}
currencyAliases("BYN", ["белоруски рубли", "беларуски рубли", "белоруски рубль", "белорусские рубри", "беларусские рубри", "бэ игрек эн", "бэ уай эн"]);
currencyAliases("RUB", ["российски рубли", "российские рубри", "эр у бэ", "эр ю би"]);
currencyAliases("EUR", ["евро", "euro", "и ю эр"]);
const dollarForms = "доллар доллара доллару долларом долларе доллары долларов долларам долларами долларах".split(" ");
currencyAliases("USD", [
  ...dollarForms,
  ...dollarForms.map((form, i) => "американ" + adjectiveForms[i] + " " + form),
  ...dollarForms.flatMap((form) => [form + " сша", form + " соединенных штатов"]),
  "ю эс ди",
]);
const zlotyForms = "злотый злотого злотому злотым злотом злотые злотых злотым злотыми злотых".split(" ");
currencyAliases("PLN", [
  ...zlotyForms,
  ...zlotyForms.map((form, i) => "поль" + adjectiveForms[i] + " " + form),
  "złoty", "złote", "złotych", "zloty", "zlote", "zlotych", "polski złoty", "polskie złote", "polskich złotych",
  "пэ эль эн",
]);

function recognizedCurrency(value: string): CurrencyCode | "" {
  const normalized = value.trim().replace(/[.,]$/u, "").trim().toLowerCase().replace(/ё/gu, "е").replace(/\s+/gu, " ");
  return currencyNames.get(normalized) ?? "";
}

function currencyField(text: string): CurrencyCode | "" {
  const [value, ...tail] = afterLabel(text).trim().split(/[\n;!?]/u);
  // Punctuation can delimit a separate note; never use it to pick the first of two currencies.
  if (tail.some((line) => {
    const additional = line.trim();
    const alternative = additional.replace(/^(?:и\s+|валюта?[:., \t]+)\s*/iu, "");
    return /^(?:или|либо)\s+/iu.test(additional) ||
      alternative.split(/\s+(?:и|или|либо)\s+|[/,+]/iu).some((part) => {
        const name = part.trim();
        return recognizedCurrency(name) || /^[a-z]{3}[.,]?$/iu.test(name) || /^руб(?:л(?:ь|я|ей|и)|ри)?[.,]?$/iu.test(name);
      });
  })) return "";
  return recognizedCurrency(value);
}

// Closed vocabulary: digit groups and number words meet only at explicit scale boundaries.
const ones = "ноль один два три четыре пять шесть семь восемь девять".split(" ");
const teens = "десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать".split(" ");
const tens = ["", "", ...("двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split(" "))];
const hundreds = ["", ...("сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split(" "))];
const scales = [
  { value: 1_000_000_000, words: ["миллиард", "миллиарда", "миллиардов"] },
  { value: 1_000_000, words: ["миллион", "миллиона", "миллионов"] },
  { value: 1_000, words: ["тысяча", "тысячи", "тысяч"] },
];

function digit(word: string | undefined): number {
  if (word === "одна" || word === "одно") return 1;
  if (word === "две") return 2;
  return ones.indexOf(word ?? "");
}

function smallNumber(words: string[]): number | null {
  if (!words.length) return null;
  if (words.length === 1 && words[0] === "ноль") return 0;
  let next = 0;
  let result = 0;
  const hundred = hundreds.indexOf(words[next]);
  if (hundred > 0) { result += hundred * 100; next++; }
  const teen = teens.indexOf(words[next]);
  if (teen >= 0) return next === words.length - 1 ? result + 10 + teen : null;
  const ten = tens.indexOf(words[next]);
  if (ten >= 2) { result += ten * 10; next++; }
  const one = digit(words[next]);
  if (one > 0) { result += one; next++; }
  return next === words.length ? result : null;
}

function numberWords(words: string[]): number | null {
  if (!words.length || words.length > 16) return null;
  let last = 0;
  let total = 0;
  let previousScale = Infinity;
  for (const [index, word] of words.entries()) {
    const scale = scales.find((group) => group.words.includes(word));
    if (!scale) continue;
    if (previousScale <= scale.value) return null;
    const part = words.slice(last, index);
    const count = part.length ? smallNumber(part) : word === scale.words[0] ? 1 : null;
    if (!count) return null;
    const lastTwo = count % 100;
    const lastOne = count % 10;
    const form = lastTwo >= 11 && lastTwo <= 14 ? 2 : lastOne === 1 ? 0 : lastOne >= 2 && lastOne <= 4 ? 1 : 2;
    if (scale.words[form] !== word) return null;
    total += count * scale.value;
    previousScale = scale.value;
    last = index + 1;
  }
  if (last === words.length) return total;
  const tail = smallNumber(words.slice(last));
  if (tail === null || (tail === 0 && last > 0)) return null;
  return total + tail;
}

function spokenAmount(value: string): string | null {
  const phrase = value.toLowerCase().trim();
  if (!/^[а-яё]+(?:\s+[а-яё]+)*$/u.test(phrase)) return null;
  const words = phrase.split(/\s+/u);
  const separator = words.findIndex((word) => ["целых", "целая", "запятая"].includes(word));
  if (separator < 0) {
    const integer = numberWords(words);
    return integer !== null && integer > 0 ? String(integer) : null;
  }
  const integer = numberWords(words.slice(0, separator));
  if (integer === null) return null;
  let fraction: string;
  if (words[separator] === "запятая") {
    const decimalWords = words.slice(separator + 1);
    const spokenDigits = decimalWords.map(digit);
    if (spokenDigits.length >= 1 && spokenDigits.length <= 2 && spokenDigits.every((value) => value >= 0)) {
      fraction = spokenDigits.join("");
    } else {
      const hundredths = smallNumber(decimalWords);
      if (hundredths === null || hundredths < 10 || hundredths >= 100) return null;
      fraction = String(hundredths);
    }
  } else {
    const unit = words.at(-1) ?? "";
    const precision = /^десят(?:ая|ых|ые)$/u.test(unit) ? 1 : /^сот(?:ая|ых|ые)$/u.test(unit) ? 2 : 0;
    const numerator = smallNumber(words.slice(separator + 1, -1));
    if (!precision || numerator === null || numerator >= 10 ** precision) return null;
    fraction = String(numerator).padStart(precision, "0");
  }
  return integer > 0 || Number(fraction) > 0 ? integer + "," + fraction : null;
}

type ExactAmount = { minor: bigint; fractionWritten: boolean };

function numericAmount(value: string): ExactAmount | null {
  const match = /^([0-9]{1,12}|[0-9]{1,3}(?: [0-9]{3}){1,3})(?:[.,]([0-9]{1,2}))?$/u.exec(value);
  return match ? { minor: BigInt(match[1].replaceAll(" ", "")) * 100n + BigInt((match[2] ?? "").padEnd(2, "0")),
    fractionWritten: match[2] !== undefined } : null;
}

function amountGroup(words: string[]): ExactAmount | null {
  const value = words.join(" ");
  const spoken = spokenAmount(value);
  return numericAmount(value) ?? (spoken === null ? null : numericAmount(spoken));
}

function scaledAmount(value: string): string | null {
  const words = value.toLowerCase().trim().split(/\s+/gu);
  if (words.length < 2 || words.length > 24) return null;
  const scaleAbbreviations = ["млрд", "млн", "тыс"];
  const maxMinor = 99_999_999_999_999n; // API accepts at most twelve whole digits and two fractional digits.
  const groupLimit = 100_000n; // Internal groups below a higher scale represent less than 1000.
  let start = 0;
  let total = 0n;
  let higher = Infinity;

  for (const [index, word] of words.entries()) {
    const suffix = word.replace(/\.$/u, "");
    const abbreviation = scaleAbbreviations.indexOf(suffix);
    const scale = abbreviation < 0 ? scales.find(({ words }) => words.includes(word)) : scales[abbreviation];
    if (!scale) continue;
    if (scale.value >= higher) return null;
    const coefficient = words.slice(start, index);
    const group = coefficient.length ? amountGroup(coefficient)
      : scale.words[0] === word ? { minor: 100n, fractionWritten: false } : null;
    if (!group || group.minor <= 0n || (higher !== Infinity && group.minor >= groupLimit)) return null;
    // A fractional coefficient already describes the lower part of this scale.
    // For example, don't automatically decide whether "1,5 тысячи 250" is 1500 or 1750.
    if (group.fractionWritten && index !== words.length - 1) return null;
    if (abbreviation < 0) {
      const lastTwo = Number(group.minor / 100n % 100n);
      const lastDigit = lastTwo % 10;
      const form = group.fractionWritten ? 1 : lastTwo >= 11 && lastTwo <= 14 ? 2 : lastDigit === 1 ? 0 : lastDigit >= 2 && lastDigit <= 4 ? 1 : 2;
      if (word !== scale.words[form]) return null;
    }
    total += group.minor * BigInt(scale.value);
    if (total > maxMinor) return null;
    higher = scale.value;
    start = index + 1;
  }

  if (higher === Infinity) return null; // Digits and number words alone are not interchangeable in one group.
  if (start !== words.length) {
    const rest = amountGroup(words.slice(start));
    if (!rest || rest.minor <= 0n || rest.minor >= groupLimit) return null;
    total += rest.minor;
  }
  if (total > maxMinor) return null;
  const fraction = total % 100n;
  return String(total / 100n) + (fraction ? "," + String(fraction).padStart(2, "0") : "");
}

function dictatedAmount(value: string): string | null {
  return spokenAmount(value) ?? scaledAmount(value);
}

// Three-digit comma groups are a suggestion only, including a pause transcribed as a space.
export function commaGroupedAmount(value: string): string | null {
  const raw = value.trim();
  if (!/^[1-9][0-9]{0,2}(?:,[ \t\u00a0\u202f]*[0-9]{3}){1,3}$/u.test(raw)) return null;
  return raw.replace(/[, \t\u00a0\u202f]/gu, "");
}

// A separator between two numbers is not grouping or a decimal separator.
// Preserve it for the owner instead of guessing a total or an endpoint.
export function rangeLikeAmount(value: string): boolean {
  if (/\d\s*[\p{Dash}−]\s*\d/u.test(value) || /^\s*от\s+.+?\s+до\s+\S/iu.test(value)) return true;
  const endpoints = value.trim().split(/\s*[\p{Dash}−]\s*/u);
  return endpoints.length === 2 && endpoints.every((part) =>
    part.length > 0 && part.length <= 240 && (numericAmount(part) !== null || dictatedAmount(part) !== null));
}

const ordinal = new Map<string, string>();
function registerOrdinals(forms: string, base: string[]) {
  forms.split(" ").forEach((variants, index) => {
    for (const form of variants.split("/")) ordinal.set(form, base[index]);
  });
}
registerOrdinals("первое/первого второе/второго третье/третьего четвертое/четвертого пятое/пятого шестое/шестого седьмое/седьмого восьмое/восьмого девятое/девятого", ones.slice(1));
registerOrdinals("десятое/десятого одиннадцатое/одиннадцатого двенадцатое/двенадцатого тринадцатое/тринадцатого четырнадцатое/четырнадцатого пятнадцатое/пятнадцатого шестнадцатое/шестнадцатого семнадцатое/семнадцатого восемнадцатое/восемнадцатого девятнадцатое/девятнадцатого", teens);
registerOrdinals("двадцатое/двадцатого тридцатое/тридцатого сороковое/сорокового пятидесятое/пятидесятого шестидесятое/шестидесятого семидесятое/семидесятого восьмидесятое/восьмидесятого девяностое/девяностого", tens.slice(2));
registerOrdinals("сотое/сотого двухсотое/двухсотого трехсотое/трехсотого четырехсотое/четырехсотого пятисотое/пятисотого шестисотое/шестисотого семисотое/семисотого восьмисотое/восьмисотого девятисотое/девятисотого", hundreds.slice(1));
registerOrdinals("первый второй третий четвертый пятый шестой седьмой восьмой девятый", ones.slice(1));
registerOrdinals("десятый одиннадцатый двенадцатый тринадцатый четырнадцатый пятнадцатый шестнадцатый семнадцатый восемнадцатый девятнадцатый", teens);
registerOrdinals("двадцатый тридцатый сороковой пятидесятый шестидесятый семидесятый восьмидесятый девяностый", tens.slice(2));

function datePart(words: string[], digits: RegExp, fullYear = false): number | null {
  if (!words.length) return null;
  if (words.length === 1 && digits.test(words[0])) return Number(words[0]);
  const last = words.at(-1)!;
  if (fullYear && words.length === 1 && ["тысячного", "двухтысячного", "трехтысячного"].includes(last)) {
    return (["тысячного", "двухтысячного", "трехтысячного"].indexOf(last) + 1) * 1000;
  }
  const number = numberWords([...words.slice(0, -1), ordinal.get(last) ?? last]);
  return number !== null && (!fullYear || number >= 1000 && number <= 9999) ? number : null;
}

export type CalendarDay = { year: number; month: number; day: number };

// Read the microphone device/browser calendar, not the UTC day or the server's timezone.
export function browserCalendarDay(now: Date = new Date()): CalendarDay {
  return { year: now.getFullYear(), month: now.getMonth() + 1, day: now.getDate() };
}

function daysInMonth(month: number, year: number): number {
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  return [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1];
}

function calendarDate(day: number, month: number, year: number): boolean {
  return year > 0 && year <= 9999 && month >= 1 && month <= 12 && day >= 1 && day <= daysInMonth(month, year);
}

function dottedDate({ day, month, year }: CalendarDay): string {
  return [String(day).padStart(2, "0"), String(month).padStart(2, "0"), String(year).padStart(4, "0")].join(".");
}

function previousDay({ day, month, year }: CalendarDay): CalendarDay {
  if (day > 1) return { year, month, day: day - 1 };
  if (month === 1) return { year: year - 1, month: 12, day: 31 };
  return { year, month: month - 1, day: daysInMonth(month - 1, year) };
}

// Numeric dictation is day, month, year. A short year means 20xx, not the current year.
function numericSpokenDate(value: string): string | null {
  const cleaned = value.toLowerCase().replace(/ё/gu, "е").trim()
    .replace(/\s+(?:года|год|г\.?)$/u, "")
    .replace(/(^|[\s,])0,([1-9])(?=$|[\s,])/gu, (_match, boundary: string, digit: string) => boundary + "0" + digit)
    // Speech may emit "29, 0, 2, 24"; only merge a single zero-prefixed month with four exact groups.
    .replace(/^(\d{1,2})\s*,\s*0\s*,\s*([1-9])\s*,\s*(\d{2}|\d{4})$/u, "$1.0$2.$3")
    .replace(/\s+[tт]\s+(?=(?:ноль|нуль)\s|0[1-9]\b)/gu, " ");
  const compact = /^(\d{1,2})[./](\d{1,2})[./](\d{2}|\d{4})$/u.exec(cleaned);
  if (compact) {
    const day = Number(compact[1]), month = Number(compact[2]);
    const year = Number(compact[3]) + (compact[3].length === 2 ? 2000 : 0);
    return calendarDate(day, month, year) ? dottedDate({ day, month, year }) : null;
  }
  const words = cleaned.replace(/,/gu, " | ").split(/\s+/u);
  if (words.length < 3 || words.length > 16) return null;
  function part(tokens: string[], year = false): number | null {
    if (tokens.includes("|")) return null;
    const zero = /^(?:0|ноль|нуль)$/u.test(tokens[0] ?? "");
    if (zero && tokens.length === 2) {
      const digit = datePart(tokens.slice(1), /^\d$/u);
      return digit !== null && digit >= 1 && digit <= 9 ? digit : null;
    }
    if (year && tokens.length === 1 && /^\d{4}$/u.test(tokens[0])) {
      return Number(tokens[0]);
    }
    if (year && tokens.length === 1 && /^\d$/u.test(tokens[0])) return null;
    return datePart(tokens, /^\d{1,2}$/u) ?? (year ? datePart(tokens, /^\d{4}$/u, true) : null);
  }
  const candidates = new Set<string>();
  for (let a = 1; a < words.length - 1; a++) {
    const day = part(words.slice(0, a));
    if (day === null || day < 1 || day > 31) continue;
    const start = a + Number(words[a] === "|");
    for (let b = start + 1; b < words.length; b++) {
      const month = part(words.slice(start, b));
      const yearPart = part(words.slice(b + Number(words[b] === "|")), true);
      if (month === null || yearPart === null || (yearPart >= 100 && yearPart < 1000)) continue;
      const year = yearPart < 100 ? 2000 + yearPart : yearPart;
      if (calendarDate(day, month, year)) candidates.add(dottedDate({ day, month, year }));
    }
  }
  return candidates.size === 1 ? [...candidates][0] : null;
}

function fullDate(value: string, spokenOn?: CalendarDay): string | null {
  const normalized = value.toLowerCase().replace(/ё/gu, "е").replace(/,\s+/gu, " ").replace(/\s+/gu, " ").trim();
  if (spokenOn && (normalized === "сегодня" || normalized === "вчера")) {
    const relative = normalized === "вчера" ? previousDay(spokenOn) : spokenOn;
    return calendarDate(relative.day, relative.month, relative.year) ? dottedDate(relative) : null;
  }
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/u.exec(normalized);
  if (iso) return calendarDate(+iso[3], +iso[2], +iso[1]) ? normalized : null;
  const dotted = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/u.exec(normalized);
  let day: number | null, month: number, year: number | null;
  const thisYear = spokenOn ? /^(.+?) (?:этого года|в этом году|текущего года)$/u.exec(normalized) : null;
  const abbreviated = thisYear ? /^(\d{1,2})\.(\d{1,2})$/u.exec(thisYear[1]) : null;
  if (dotted) { day = +dotted[1]; month = +dotted[2]; year = +dotted[3]; }
  else if (abbreviated && spokenOn) { day = +abbreviated[1]; month = +abbreviated[2]; year = spokenOn.year; }
  else {
    const words = (thisYear ? thisYear[1] : normalized.replace(/ (?:года|год|г\.?)$/u, "")).split(" ");
    const separator = words.findIndex((word) => months.includes(word));
    if (separator <= 0) return thisYear ? null : numericSpokenDate(value);
    if (thisYear && separator !== words.length - 1) return null;
    month = months.indexOf(words[separator]) + 1;
    day = datePart(words.slice(0, separator), /^\d{1,2}$/u);
    year = thisYear && spokenOn ? spokenOn.year : datePart(words.slice(separator + 1), /^\d{4}$/u, true);
  }
  if (day === null || year === null || !calendarDate(day, month, year)) return null;
  return dottedDate({day, month, year});
}

// A clearly distant recognized year merits an extra choice, but is never a validation error.
export function spokenDateReview(date: string, spokenOn: CalendarDay): {
  original: string; thisYear: string | null; requiresChoice: boolean;
} | null {
  const normalized = fullDate(date);
  if (normalized === null) return null;
  const [day, month, year] = normalized.includes("-") ? normalized.split("-").map(Number).reverse() : normalized.split(".").map(Number);
  if (spokenOn.year === year) return null;
  return {
    original: dottedDate({ day, month, year }),
    thisYear: calendarDate(day, month, spokenOn.year) ? dottedDate({ day, month, year: spokenOn.year }) : null,
    requiresChoice: Math.abs(spokenOn.year - year) >= 2,
  };
}

function afterLabel(value: string): string {
  return value.replace(/^[ \t]*(?::[ \t]*|,[ \t]+)?/u, "");
}
const fieldLabels = new Map<string, RowField>(fieldOrder.map((key) => [labels[key].toLowerCase(), key]));

// Extract labelled fields only, in the browser. A missing or repeated label needs human review.
// Known speech forms become reviewable values; missing or ambiguous values are never inferred.
export function inspectRow(source: string, spokenOn?: CalendarDay): {
  fields: RowDraft["fields"]; approximate: RowField[]; relativeDate?: true; currencyPhrase?: string;
} {
  let relativeDate = false;
  let currencyPhrase = "";
  const fields: RowDraft["fields"] = { client: "", date: "", amount: "", currency: "" };
  const approximate = new Set<RowField>();
  const seen = new Set<RowField>();
  const text = source.replace(/\r\n?/g, "\n")
    .replace(/^---\n[\s\S]*?(?:\n---(?:\n|$)|$)/u, "")
    .replace(/<!--[\s\S]*?(?:-->|$)|%%[\s\S]*?(?:%%|$)|\x60{3}[\s\S]*?(?:\x60{3}|$)|~~~[\s\S]*?(?:~~~|$)/gu, "\n")
    .replace(/^\s*[#>].*$/gmu, "").replace(/\*\*/g, "");
  const candidates = [...text.matchAll(/(?:^|[\s,;.!?])(?:колонка[ \t]+)?(клиент|клиенд|крент|дата|да[-\u2011–]да|в[ \t]+сумм[ае]|сумма|валюта|валют)(?=[:\s]|,[ \t])/giu)];
  const rawFor = (matches: RegExpMatchArray[], index: number) => {
    const match = matches[index];
    return text.slice(match.index! + match[0].length, matches[index + 1]?.index);
  };
  const amountLabel = /^(?:сумма|в[ \t]+сумм[ае])$/iu;
  const contextualAmount = /^в[ \t]+сумм[ае]$/iu;
  const structured = candidates.some((match) => amountLabel.test(match[1])) && candidates.some((match) => /^валюта?$/iu.test(match[1]));
  // Include the exact "колонка <field>" prefix in the label's range. A bare
  // "Колонка" remains part of the field value and is never used as a delimiter.
  const labelStart = (match: RegExpMatchArray) => match.index! + (/^[\s,;.!?]/u.test(match[0]) ? 1 : 0);
  const separated = (match: RegExpMatchArray) => {
    let previous = labelStart(match) - 1;
    while (previous >= 0 && (text[previous] === " " || text[previous] === "\t")) previous--;
    return previous < 0 || ",;\n".includes(text[previous]);
  };
  const lexemes = candidates.filter((match, index) => {
    const label = match[1].toLowerCase();
    if (fieldLabels.has(label)) return true;
    if (contextualAmount.test(label)) {
      // Treat this fixed speech variant as a boundary only after an entire labelled
      // date, in a client -> date -> amount -> currency sequence; never in a name.
      const previous = candidates[index - 1]?.[1] ?? "";
      if (!structured || !/^дата$/iu.test(previous) ||
          !/^(?:клиент|клиенд|крент)$/iu.test(candidates[index - 2]?.[1] ?? "") ||
          !/^валюта?$/iu.test(candidates[index + 1]?.[1] ?? "")) return false;
      const date = afterLabel(rawFor(candidates, index - 1)).trim().replace(/[,;.!?]$/u, "").trim();
      return fullDate(date, spokenOn) !== null;
    }
    if (!structured || label !== "валют" && !separated(match)) return false;
    if (label === "крент") {
      // This specific STT label is allowed only at the start of a complete,
      // ordered dictated row. Don't turn a name or a word in a note into a label.
      return text.slice(0, labelStart(match)).trim() === "" && /^дата$/iu.test(candidates[index + 1]?.[1] ?? "") &&
        amountLabel.test(candidates[index + 2]?.[1] ?? "") && /^валюта?$/iu.test(candidates[index + 3]?.[1] ?? "");
    }
    if (label !== "валют") return true;
    // Offline recognition occasionally clips the final "а". Don't parse prose such as
    // "курс валют": require a neighbouring labelled amount, client/date and one currency.
    if (!amountLabel.test(candidates[index - 1]?.[1] ?? "") ||
        !candidates.some((before, position) => position < index - 1 && /^(?:клиен[тд]|крент)$/iu.test(before[1])) ||
        !candidates.some((before, position) => position < index - 1 && /^(?:дата|да[-\u2011–]да)$/iu.test(before[1]))) return false;
    if (!separated(match)) {
      const amount = afterLabel(rawFor(candidates, index - 1)).trim();
      if (!/^[0-9]{1,12}(?:[.,][0-9]{1,2})?$/u.test(amount) && dictatedAmount(amount) === null) return false;
    }
    return Boolean(currencyField(rawFor(candidates, index)));
  });
  const matches = lexemes.filter((match, index) => {
    if (!/^да[-\u2011–]да$/iu.test(match[1])) return true;
    // "Да-да" is normally an agreement. Accept it only between a client field and
    // a monetary field, and only before one exact, real calendar date, including its year.
    if (!/^(?:клиент|клиенд)$/iu.test(lexemes[index - 1]?.[1] ?? "") ||
        !/^(?:сумма|валюта)$/iu.test(lexemes[index + 1]?.[1] ?? "")) return false;
    return fullDate(afterLabel(rawFor(lexemes, index)).trim().replace(/[,;.!?]$/u, "").trim()) !== null;
  });
  for (const [index, match] of matches.entries()) {
    const label = match[1].toLowerCase();
    const key = fieldLabels.get(label) ?? (label === "клиенд" || label === "крент" ? "client"
      : label === "валют" ? "currency" : contextualAmount.test(label) ? "amount" : "date");
    if (seen.has(key)) {
      fields[key] = "";
      if (key === "date") relativeDate = false;
      if (key === "currency") currencyPhrase = "";
      approximate.delete(key);
      continue;
    }
    seen.add(key);
    const raw = rawFor(matches, index);
    if (key === "currency") {
      const code = currencyField(raw);
      fields.currency = code;
      if (code && label !== "валюта") approximate.add(key);
      if (!code) currencyPhrase = afterLabel(raw).trim().split(/[\n;!?]/u)[0].trim().slice(0, 120);
      continue;
    }

    // For money never clip a questionable decimal part (125,,50 must not become 125).
    const [part, ...extras] = afterLabel(raw).split(/[\n;!?]/u).map((value) => value.trim());
    // An additional unlabeled number may be a remainder or a conflicting total.
    // Don't keep the leading amount if punctuation made that boundary ambiguous.
    if (key === "amount" && extras.some((part) =>
      /^(?:[+−–—-]?\d|(?:сумма|в[ \t]+сумм[ае])(?:[: \t]|$))/iu.test(part) || (part.length <= 240 && dictatedAmount(part.replace(/[.,]$/u, "")) !== null))) continue;
    let value = key === "amount" || key === "date" ? part.replace(/[.,]$/u, "").trim()
      : part.split(/(?<!\d)[.,]|[.,](?!\d)/u)[0].trim().replace(/[ \t]+/g, " ");
    if (key === "amount" && /\d(?:[.,]\s+|\s+[.,]\s*)\d/u.test(value) && !commaGroupedAmount(value)) continue;
    // Let the owner see an invalid number/date rather than silently truncating it.
    if (/[<>[\]{}|]/u.test(value) || value.length > 240 || (key === "client" && value.split(" ").length > 5)) continue;
    const normalized = key === "date" ? fullDate(value, spokenOn) : key === "amount" ? dictatedAmount(value) : null;
    if (key === "date" && spokenOn && normalized !== null && fullDate(value) === null) relativeDate = true;
    if (normalized !== null && normalized !== value) {
      value = normalized;
      approximate.add(key);
    }
    fields[key] = value;
    if (value && !fieldLabels.has(label)) approximate.add(key);
  }
  return { fields, approximate: [...approximate], ...(relativeDate && { relativeDate: true as const }),
    ...(currencyPhrase && { currencyPhrase }) };
}

// For a dictated row only: "до" is a deadline, not the date column.
export function spokenDeadlineSuggestion(source: string): { date: string; client: string } | null {
  const match = /^\s*клиент\s*[:,]?\s*([а-яё][а-яё -]*(?:,\s*[а-яё][а-яё -]*)?),\s*(?:дата\s*[:,]?\s*)?до\s+([^,;.!?]+),\s*сумма(?=[:\s,])/iu.exec(
    source.replace(/\s+/gu, " ")
  );
  if (!match) return null;
  const raw = match[2].trim();
  if (!/(?:\d{4}|года|год)$/u.test(raw)) return null;
  const date = fullDate(raw);
  const client = match[1].replace(/,/gu, " ").replace(/\s+/gu, " ").trim();
  return date && client.length <= 100 && client.split(" ").length <= 5 ? { date, client } : null;
}

export function extractRow(source: string): RowDraft["fields"] {
  return inspectRow(source).fields;
}

export function swapColumn(columns: RowField[], index: number, field: RowField): RowField[] {
  const next = [...columns];
  const existing = columns.indexOf(field);
  next[index] = field;
  next[existing] = columns[index];
  return next;
}

// Never forward a pasted URL, sharing query parameters, or anything outside of the row schema.
export function sheetId(input: string): string {
  const value = input.trim();
  if (/^[a-zA-Z0-9_-]+$/.test(value)) return value;
  return /^https:\/\/docs\.google\.com\/spreadsheets\/d\/([a-zA-Z0-9_-]+)(?:[/?#]|$)/i.exec(value)?.[1] ?? "";
}

export function rowPayload(id: string, target: RowDestination, columns: RowField[], fields: RowDraft["fields"]): RowDraft {
  const { client, date, amount, currency } = fields;
  return {
    draft_id: id, columns: [...columns], fields: { client, date, amount, currency },
    target: target.kind === "calc" ? { kind: "calc" } : {
      kind: "sheets", account_id: target.account_id, spreadsheet_id: sheetId(target.spreadsheet_id), sheet: target.sheet.trim(),
    },
  };
}
