export const OPENROUTER_QWEN_FLASH = "qwen/qwen3.8-flash";

export function isOpenRouterPickerModel(model: string): boolean {
  return model.endsWith(":free") || model === OPENROUTER_QWEN_FLASH;
}

export function pickerModelLabel(provider: string, model: string, paid: string): string {
  return provider === "openrouter" && model === OPENROUTER_QWEN_FLASH
    ? `Qwen3.8-Flash · ${paid}`
    : model;
}

export function isPublicTextProvider(provider: string): boolean {
  return provider === "openrouter" || provider === "dashscope";
}

export function isNvidiaConsensusTarget(provider: string, model: string): boolean {
  return provider === "openrouter" && (
    model === "nvidia/nemotron-3-ultra-550b-a55b:free" ||
    model === "nvidia/nemotron-3.5-lightning:free"
  );
}
