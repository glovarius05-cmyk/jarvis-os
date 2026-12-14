import { ExternalLink, ShieldCheck, Users } from "lucide-react";

// Validate the literal origin before a browser can normalise ports, credentials or paths away.
export function teamWorkspaceOrigin(value: unknown, jarvisHost: string): string | null {
  if (typeof value !== "string") return null;
  const host = /^https:\/\/([a-z0-9.-]{3,253})\/?$/.exec(value)?.[1];
  if (!host || host === jarvisHost.toLowerCase().replace(/\.$/, "")) return null;
  const labels = host.split(".");
  const tld = labels.at(-1)!;
  if (labels.length < 2 || tld === "localhost" || !/^[a-z]{2,63}$/.test(tld)) return null;
  if (labels.some(label => label.startsWith("xn--") || !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) return null;
  return "https://" + host;
}

type Props = {
  origin: string | null;
  t: (key: string) => string;
};

export function TeamView({ origin, t }: Props) {
  return (
    <section aria-labelledby="team-title" className="mx-auto w-full max-w-2xl space-y-5 px-5 py-7 md:p-10">
      <h1 id="team-title" className="flex items-center gap-3 text-2xl font-semibold">
        <Users aria-hidden="true" className="h-6 w-6 text-j-brand" />
        {t("nav.team")}
      </h1>
      {origin ? (
        <>
          <div className="space-y-4 rounded-2xl border border-j-border bg-j-surface p-5 md:p-6">
            <div>
              <h2 className="text-lg font-semibold">{t("team.workspace")}</h2>
              <p className="mt-1 break-all font-mono text-sm text-j-accent" dir="ltr">{origin}</p>
            </div>
            <p className="leading-relaxed">{t("team.description")}</p>
            <p className="text-sm leading-relaxed text-j-secondary">{t("team.invitation")}</p>
            <div className="flex flex-wrap items-center gap-3">
              <a
                href={origin}
                target="_blank"
                rel="noopener noreferrer"
                referrerPolicy="no-referrer"
                aria-describedby="team-new-tab"
                className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-j-brand px-4 py-2 font-semibold text-j-on-brand hover:brightness-110 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-j-focus"
              >
                {t("team.open")}
                <ExternalLink aria-hidden="true" className="h-4 w-4" />
              </a>
              <span id="team-new-tab" className="text-sm text-j-secondary">{t("team.newTab")}</span>
            </div>
          </div>
          <p className="flex gap-2 text-sm leading-relaxed text-j-secondary">
            <ShieldCheck aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-j-success" />
            {t("team.privacy")}
          </p>
        </>
      ) : (
        <p role="status" className="text-j-secondary">{t("team.unavailable")}</p>
      )}
    </section>
  );
}
