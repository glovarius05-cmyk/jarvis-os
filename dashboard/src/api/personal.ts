export type EstimateLine = { name: string; quantity: string; price: string };
export type EstimateInput = { client: string; currency: string; items: EstimateLine[] };
export type EstimatePreview = Omit<EstimateInput, "items"> & {
  items: (EstimateLine & { total: string })[]; total: string; issues: string[];
  price_conflicts?: number[][]; // zero-based groups in the editable line order
};
export type ReceiptFields = { merchant: string; date: string; amount: string; currency: string };
export type ReceiptPreview = ReceiptFields & {
  receipt_id: string; uncertain: string[]; duplicate: boolean; issues: string[];
};

export class PersonalRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function request(path: string, options: RequestInit, timeout: number): Promise<Response> {
  const response = await fetch(path.startsWith("/api/brain/media/") ? path : "/api/personal/" + path, {
    cache: "no-store", redirect: "error", credentials: "same-origin", signal: AbortSignal.timeout(timeout),
    ...options,
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({})) as { detail?: unknown };
    throw new PersonalRequestError(typeof result.detail === "string" && result.detail.length <= 400 ? result.detail : "", response.status);
  }
  return response;
}

async function post<R>(path: string, body: unknown, timeout = 15000): Promise<R> {
  const result = await request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, timeout);
  return await result.json() as R;
}

export const estimateApi = {
  preview: (input: { text: string } | EstimateInput) => post<EstimatePreview>("estimate/draft", input),
  pdf: async (input: EstimateInput) => {
    const result = await request("estimate/pdf", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
    }, 150000);
    if (!result.headers.get("Content-Type")?.startsWith("application/pdf")) throw new Error("Not a PDF");
    return await result.blob();
  },
  receiptDraft: (image_base64: string) => post<ReceiptPreview>("receipt/draft", { image_base64 }, 150000),
  expenses: async () => {
    const response = await request("receipt/expenses", {}, 15000);
    return await response.json() as { items: (ReceiptFields & { expense_id: string })[] };
  },
  receiptConfirm: (input: ReceiptFields, receipt_id: string) =>
    post<{ saved: true; duplicate: boolean; expense_id: string }>("receipt/confirm", { ...input, receipt_id, confirmed: true }),
};

export type NoteRef = { brain: string; path: string; sha256: string };
export type Citation = Omit<NoteRef, "brain"> & { line: number; quote: string };
export type Proposal = { title: string; owner: string; due: string; source: Citation; owner_source?: Citation; due_source?: Citation };
export type Knowledge = {
  customer: string; work: string; costs: string[]; proposals: Proposal[];
  events: { text: string; date: string; source: Citation; date_source?: Citation }[];
  conflicts: { topic: string; variants: { date: string; source: Citation }[] }[];
  decisions: { decision: string; reason: string; source: Citation; reason_source?: Citation; changes: { text: string; date?: string; source: Citation }[] }[];
  related_notes: Citation[];
  related_tasks: { id: string; title: string; status: string }[];
  lessons: { cost: string; work: string; source: Citation }[];
  warnings: string[];
};

export const knowledgeApi = {
  analyze: (input: NoteRef & { customer?: string; work?: string; costs?: string[] }) => post<Knowledge>("knowledge/analyze", input, 25000),
  task: (input: NoteRef & Pick<Proposal, "title" | "owner" | "due"> & { line: number }) =>
    post<{ id: string; duplicate: boolean }>("knowledge/task", { ...input, confirmed: true }),
};

export type PhotoMarker = { id: string; label: string; x: number; y: number; source: NoteRef };
export type ExportFragment = { id: string; text: string };
export type ExportPreview = { text: string; sha256: string };
const media = "/api/brain/media/";
export const mediaApi = {
  addMarker: (input: { source: NoteRef; image: string; label: string; x: number; y: number }) =>
    post<{ marker: PhotoMarker }>(media + "markers", input, 25000),
  search: (brain: string, query: string) => post<{ matches: PhotoMarker[] }>(media + "search", { brain, query }),
  photo: (brain: string, id: string) => post<{ marker: PhotoMarker; image: string; source_status: "current" | "changed" | "missing" }>(media + "photo", { brain, id }),
  fragments: (source: NoteRef) => post<{ fragments: ExportFragment[] }>(media + "fragments", { source }),
  preview: (source: NoteRef, ids: string[]) => post<ExportPreview>(media + "preview", { source, ids }),
  export: async (source: NoteRef, ids: string[], sha256: string) => {
    const result = await request(media + "download", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source, ids, sha256, confirmed: true }) }, 15000);
    if (!result.headers.get("Content-Type")?.startsWith("text/plain")) throw new Error("Not a text export");
    return await result.blob();
  },
};
