import { useContext, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { UiLocale, useUiLabels } from "../i18n/ui";

const sameDay = (a: Date, b: Date) => a.getFullYear() === b.getFullYear()
  && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

// Use calendar-midnight boundaries rather than adding 24 hours across DST.
export function localDayRange(day: Date) {
  const [y, m, d] = [day.getFullYear(), day.getMonth(), day.getDate()];
  return { from: new Date(y, m, d).getTime() / 1000, before: new Date(y, m, d + 1).getTime() / 1000 };
}

export function NoteCalendar({ selected, onSelect }: {
  selected: Date | null;
  onSelect: (day: Date | null) => void;
}) {
  const ui = useUiLabels();
  const locale = useContext(UiLocale);
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState(() => new Date());
  const [year, monthIndex] = [month.getFullYear(), month.getMonth()];
  const lead = (new Date(year, monthIndex, 1).getDay() + 6) % 7;
  const days = new Date(year, monthIndex + 1, 0).getDate();
  const monthText = new Intl.DateTimeFormat(locale, { month: "long", year: "numeric" }).format(month);
  const formatDay = new Intl.DateTimeFormat(locale, { dateStyle: "full" });
  const formatShortDay = new Intl.DateTimeFormat(locale, { weekday: "short" });
  const button = "rounded-md border border-j-border px-2 py-1 text-xs text-j-text hover:border-j-accent focus-visible:outline-j-focus";

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <button type="button" className={`${button} flex items-center gap-1.5`}
          aria-label={ui("Filter by creation date")} aria-expanded={open} aria-controls="notes-calendar"
          onClick={() => {
            if (!open) setMonth(selected ?? new Date());
            setOpen(!open);
          }}>
          <CalendarDays size={14} aria-hidden="true" />
          {selected ? selected.toLocaleDateString(locale) : ui("Filter by creation date")}
        </button>
        {selected && <button type="button" className={button} onClick={() => onSelect(null)}>{ui("Clear creation date")}</button>}
      </div>
      {open && (
        <div id="notes-calendar" role="group" aria-label={ui("Notes calendar")}
          className="rounded-lg border border-j-border/60 bg-j-background p-2">
          <div className="flex items-center justify-between gap-1">
            <button type="button" className={button} aria-label={ui("Previous month")}
              onClick={() => setMonth(new Date(year, monthIndex - 1, 1))}><ChevronLeft size={14} aria-hidden="true" /></button>
            <span className="text-xs font-medium capitalize text-j-text" aria-live="polite">{monthText}</span>
            <button type="button" className={button} aria-label={ui("Next month")}
              onClick={() => setMonth(new Date(year, monthIndex + 1, 1))}><ChevronRight size={14} aria-hidden="true" /></button>
          </div>
          <div className="mt-2 grid grid-cols-7 gap-0.5 text-center">
            {Array.from({ length: 7 }, (_, i) => <span key={`day-${i}`} className="text-[10px] text-j-muted">
              {formatShortDay.format(new Date(2024, 0, 1 + i))}
            </span>)}
            {Array.from({ length: lead }, (_, i) => <span key={`blank-${i}`} aria-hidden="true" />)}
            {Array.from({ length: days }, (_, i) => {
              const day = new Date(year, monthIndex, i + 1);
              const active = selected !== null && sameDay(selected, day);
              return <button key={i} type="button" aria-label={formatDay.format(day)} aria-pressed={active}
                className={`min-h-8 rounded-md text-xs hover:bg-j-card focus-visible:outline-j-focus ${active ? "bg-j-brand/15 font-semibold text-j-accent" : "text-j-text"}`}
                onClick={() => { onSelect(day); setOpen(false); }}>{i + 1}</button>;
            })}
          </div>
        </div>
      )}
    </div>
  );
}
