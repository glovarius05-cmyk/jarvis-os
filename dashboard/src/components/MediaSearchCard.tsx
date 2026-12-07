import { ExternalLink, Music, X } from "lucide-react";
import { MEDIA_PROVIDER_NAMES, mediaSearchDestination, type MediaSearch } from "../mediaSearch";

export function MediaSearchCard({ media, t, onClose }: {
  media: MediaSearch;
  t: (key: string) => string;
  onClose: () => void;
}) {
  const { href, kind } = mediaSearchDestination(media);
  const name = MEDIA_PROVIDER_NAMES[media.provider];
  const action = t(kind === "search" ? "media.search" : "media.open").replace("{service}", name);
  return (
    <div className="border-t border-j-border bg-j-surface px-4 py-3" aria-live="polite">
      <div className="mx-auto flex max-w-3xl items-start gap-3 rounded-xl border border-j-border bg-j-background p-3">
        <Music className="mt-1 h-4 w-4 shrink-0 text-j-secondary" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          {media.query && <div className="break-words text-sm font-semibold text-j-text">{media.query}</div>}
          <p className="text-xs text-j-secondary">
            {t(kind === "search" ? "media.searchHint" : media.query ? "media.manualSearchHint" : "media.homeHint")}
          </p>
          <a href={href} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex items-center gap-1 text-sm font-semibold text-amber-400 hover:underline">
            {action}<ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        </div>
        <button type="button" onClick={onClose} aria-label={t("media.close")} className="rounded p-1 text-j-secondary hover:text-j-text">
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
