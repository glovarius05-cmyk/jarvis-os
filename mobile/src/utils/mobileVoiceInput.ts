// Normalize STT punctuation without widening the action/recipient allowlist.
export function mobileVoiceInput(input: string): string {
  if (/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(input)) return input;
  return input.normalize("NFKC").replace(/[^\S\r\n]+/gu, " ").trim()
    .replace(/^(?:[«„“"]\s*)?(?:эй\s*,?\s*)?(?:jarvis(?:\s*os)?|джарвис|жарвис)\s*[,!:—-]?\s+/iu, "")
    .replace(/^пожалуйста(?:\s*,\s*|\s+)/iu, "")
    .replace(/^(открой|запусти|включи|покажи|найди|поищи|позвони|набери)(?:\s*,\s*|\s+)пожалуйста(?:\s*,\s*|\s+)/iu, "$1 ")
    .replace(/(?:\s*,\s*пожалуйста)?[.!?…»“”"]+$/iu, "")
    .replace(/\s*,\s*пожалуйста$/iu, "")
    .replace(/^[«„“"]\s*/u, "").trim();
}
