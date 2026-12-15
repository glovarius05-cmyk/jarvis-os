import { useState } from "react";
import { FileText, LockKeyhole, Table2 } from "lucide-react";
import { VoiceRowReview } from "./VoiceRowReview";
import { PersonalWorkbench } from "./personal/PersonalWorkbench";

const actions = [
  { id: "note", Icon: FileText },
  { id: "table", Icon: Table2 },
] as const;

export function LocalDictationView({ activeBrain, t }: { activeBrain: string; t: (key: string) => string }) {
  const [selection, setSelection] = useState<{ action: (typeof actions)[number]["id"]; brain: string } | null>(null);
  const close = () => setSelection(null);
  return (
    <section className="mx-auto w-full max-w-5xl px-4 py-6 sm:px-8 sm:py-9">
      <h1 className="text-2xl font-semibold tracking-tight text-j-text sm:text-3xl">{t("nav.dictation")}</h1>
      <p className="mt-2 flex items-start gap-2 text-sm text-j-secondary">
        <LockKeyhole aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
        {t("dictation.privacy")}
      </p>
      <div className="mt-6 grid gap-3 sm:grid-cols-2">
        {actions.map(({ id, Icon }) => (
          <button key={id} type="button" aria-labelledby={`dictation-${id}-title`} aria-describedby={`dictation-${id}-help`} onClick={() => setSelection({ action: id, brain: activeBrain })}
            className="flex min-w-0 flex-col items-start gap-2 rounded-xl border border-j-border bg-j-card p-4 text-left transition hover:border-j-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-j-accent">
            <span id={`dictation-${id}-title`} className="flex items-center gap-2 font-semibold text-j-text">
              <Icon size={18} className="text-j-accent" aria-hidden="true" />{t(`dictation.${id}.label`)}
            </span>
            <span id={`dictation-${id}-help`} className="text-sm text-j-secondary">{t(`dictation.${id}.description`)}</span>
          </button>
        ))}
      </div>
      {selection?.action === "note" && <PersonalWorkbench source={{ text: "", brain: selection.brain }} onClose={close} />}
      {selection?.action === "table" && <VoiceRowReview source="" onClose={close} />}
    </section>
  );
}
