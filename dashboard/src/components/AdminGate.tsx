import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

type AuthStatus = {
  login_required: boolean;
  has_admin: boolean;
  authenticated: boolean;
  totp_enabled: boolean;
};

async function readStatus(): Promise<AuthStatus> {
  const reply = await fetch("/api/auth/status", { credentials: "same-origin", cache: "no-store" });
  if (!reply.ok) throw new Error("status");
  const data: Partial<AuthStatus> = await reply.json();
  if (typeof data.login_required !== "boolean" || typeof data.authenticated !== "boolean" ||
      typeof data.has_admin !== "boolean" || typeof data.totp_enabled !== "boolean") throw new Error("status");
  return data as AuthStatus;
}

export function AdminGate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setStatus(await readStatus());
      setUnreachable(false);
    } catch {
      setUnreachable(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 60_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    const form = event.currentTarget;
    try {
      const values = new FormData(form);
      const reply = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: String(values.get("username") ?? "").trim(),
          password: String(values.get("password") ?? ""),
          totp_code: String(values.get("totp_code") ?? "").trim(),
        }),
      });
      if (!reply.ok) {
        setError(reply.status === 400 || reply.status === 401
          ? "Проверь логин, пароль и код, если включена 2FA."
          : "Вход не удался. Попробуй чуть позже.");
        return;
      }
      // Use only the HttpOnly same-origin cookie; don't store the returned token.
      const next = await readStatus();
      if (!next.authenticated) {
        setError("Не удалось сохранить сессию. Открой Jarvis по HTTPS и проверь настройки cookies.");
        return;
      }
      form.reset();
      setStatus(next);
    } catch {
      setError("Не удалось связаться с сервером.");
    } finally {
      setBusy(false);
    }
  }

  if (status?.authenticated || status?.login_required === false) return <>{children}</>;

  const field = "w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-zinc-100";
  return (
    <main className="grid min-h-screen place-items-center bg-zinc-950 p-4 text-zinc-100">
      <section className="w-full max-w-sm space-y-4 rounded-2xl border border-zinc-800 bg-zinc-900 p-6">
        <h1 className="text-xl font-semibold">Вход в Jarvis OS</h1>
        {!status ? (
          unreachable ? (
            <div role="status" className="space-y-2">
              <p>Не удалось проверить доступ к серверу.</p>
              <button type="button" onClick={() => void refresh()} className="rounded border px-3 py-1">Повторить</button>
            </div>
          ) : <p role="status">Проверяю сеанс…</p>
        ) : !status.has_admin ? (
          <p>Первый аккаунт администратора нужно настроить на сервере.</p>
        ) : (
          <form onSubmit={(event) => void login(event)} className="space-y-3">
            <label className="block space-y-1"><span>Логин</span>
              <input name="username" autoComplete="username" required maxLength={64} className={field} />
            </label>
            <label className="block space-y-1"><span>Пароль</span>
              <input name="password" type="password" autoComplete="current-password" required className={field} />
            </label>
            {status.totp_enabled && <label className="block space-y-1"><span>Одноразовый код</span>
              <input name="totp_code" autoComplete="one-time-code" inputMode="numeric" required className={field} />
            </label>}
            {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
            <button disabled={busy} type="submit" className="w-full rounded-lg bg-amber-400 px-3 py-2 font-semibold text-zinc-950 disabled:opacity-50">
              {busy ? "Проверяю…" : "Войти"}
            </button>
          </form>
        )}
      </section>
    </main>
  );
}
