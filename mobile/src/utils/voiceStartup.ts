type ForegroundSource = {
  currentState?: string | null;
  addEventListener(type: "change", listener: (state: string) => void): { remove(): void };
};

/** A granted Android permission can resolve just before its Activity returns focus. */
export async function waitForVoiceForeground(source: ForegroundSource, timeoutMs: number): Promise<boolean> {
  if (source.currentState === "active" || source.currentState == null) return true;
  return new Promise((resolve) => {
    let finished = false;
    let subscription: { remove(): void } | undefined;
    const finish = (ok: boolean) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      subscription?.remove();
      resolve(ok);
    };
    const timer = setTimeout(() => finish(source.currentState === "active"), timeoutMs);
    subscription = source.addEventListener("change", (state) => { if (state === "active") finish(true); });
    if (finished) subscription.remove();
    if (source.currentState === "active") finish(true);
  });
}
