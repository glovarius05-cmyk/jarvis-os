export type PersonalNoteDraft = { title: string; body: string };

export function draftNoteFromDictation(body: string): PersonalNoteDraft {
  const opening = body.trim().split(/[\r\n,;.!?]/u, 1)[0] ?? "";
  const fragment = opening.replace(/[\p{C}<>:"/\\|*]+/gu, " ").replace(/\s+/gu, " ").trim();
  // The server checks 200 UTF-8 bytes, not JS code units. Even 48 four-byte
  // characters fit, and this is only a suggestion, not an automatic rename.
  const candidate = Array.from(fragment).slice(0, 48).join("").trim();
  const reserved = /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/iu.test(candidate);
  return { title: candidate && !reserved ? candidate : "Голосовая заметка", body };
}

export function dictationNoteSaveError(error: unknown): string {
  if (error instanceof Error) {
    // The existing create-note endpoint's known, definite rejections.
    try {
      const detail = JSON.parse(error.message).detail;
      if (detail === "A note with this title already exists.") {
        return "Заметка с таким названием уже есть. Проверь её или укажи другое название.";
      }
      if (detail === "Use a note title, not a folder or file path.") {
        return "Укажи название заметки без знаков пути, не имя папки или файла.";
      }
    } catch { /* Network, timeout or an unexpected response may be after the write. */ }
  }
  return "Не удалось подтвердить сохранение. Черновик остался в форме. Перед повтором проверь «Личные заметки».";
}
