import { useUiLabels } from "../i18n/ui";
import { useEffect, useState } from "react";
import { ExternalLink, Search } from "lucide-react";
import { api, type MarketplaceConnection, type MarketplaceCheckStatus } from "../api/client";

const statusLabel: Record<MarketplaceCheckStatus, string> = {
  ok: "Поиск вернул ссылки",
  no_indexed_matches: "Нет совпадений в индексе",
  search_unavailable: "Веб-индекс недоступен",
};

export function MarketplaceConnections() {
  const ui = useUiLabels();
  const [items, setItems] = useState<MarketplaceConnection[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [checks, setChecks] = useState<Record<string, MarketplaceCheckStatus | "checking" | "failed">>({});

  useEffect(() => {
    let mounted = true;
    void api.listMarketplaceConnections()
      .then(({ marketplaces }) => { if (mounted) setItems(marketplaces); })
      .catch(() => { if (mounted) setLoadFailed(true); });
    return () => { mounted = false; };
  }, []);

  async function check(id: string) {
    setChecks((previous) => ({ ...previous, [id]: "checking" }));
    try {
      const { status } = await api.checkMarketplaceConnection(id);
      setChecks((previous) => ({ ...previous, [id]: status }));
    } catch {
      setChecks((previous) => ({ ...previous, [id]: "failed" }));
    }
  }

  return (
    <section aria-labelledby="marketplace-connections" className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
      <h3 id="marketplace-connections" className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
        <Search className="h-4 w-4 text-emerald-400" /> {ui("Маркетплейсы · MCP Hub")}</h3>
      <p className="text-xs text-zinc-400">
        {ui("Встроенный поиск по веб-индексу, только чтение. Аккаунт не нужен. Цены, наличие и уведомления не проверяются.")}</p>
      {loadFailed ? <p role="alert" className="text-xs text-amber-300">{ui("Не удалось загрузить список маркетплейсов.")}</p> :
        items === null ? <p className="text-xs text-zinc-400">{ui("Загрузка…")}</p> :
        items.length === 0 ? <p className="text-xs text-zinc-400">{ui("Встроенных маркетплейсов нет.")}</p> : (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {items.map((item) => {
              const status = checks[item.id];
              const label = status === "checking" ? "Проверяю…" :
                status === "failed" ? "Не удалось проверить" :
                status ? statusLabel[status] : "Поиск ещё не проверен";
              const statusColor = status === "ok" ? "text-emerald-400" :
                status === "search_unavailable" || status === "failed" ? "text-amber-300" : "text-zinc-400";
              return (
                <article key={item.id} className="space-y-2 rounded-lg border border-zinc-800 bg-zinc-950/50 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="text-xs font-semibold text-zinc-100">{item.name}</h4>
                    <a href={item.site_url} target="_blank" rel="noopener noreferrer" aria-label={`${ui("Открыть сайт")} ${item.name}`} className="text-zinc-400 hover:text-white">
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  </div>
                  <code className="block break-all text-[11px] text-zinc-400">{item.tool}</code>
                  <p aria-live="polite" className={`text-[11px] ${statusColor}`}>{ui(label)}</p>
                  <button type="button" disabled={status === "checking"} onClick={() => void check(item.id)}
                    aria-label={`${ui("Проверить поиск")} ${item.name}`}
                    className="rounded border border-zinc-700 px-2 py-1 text-xs text-zinc-200 hover:bg-zinc-800 disabled:opacity-50">
                    {ui("Проверить поиск")}</button>
                </article>
              );
            })}
          </div>
        )}
    </section>
  );
}
