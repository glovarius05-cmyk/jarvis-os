export const PERSONAL_NOTES_FOLDER = "wiki/notes";

export type LibrarySection = "notes" | "attachments" | "system";

export interface LibraryFile {
  name: string;
  path: string;
  size: number;
  folder: string;
  created_at?: number | null;
}

const editableExtensions = new Set(["md", "markdown", "txt", "json", "yaml", "yml", "csv", "tsv", "ini", "toml", "css", "js", "ts", "py", "sh", "xml", "html", "rtf", "canvas", "base", "log"]);
const rasterExtensions = new Set(["png", "jpg", "jpeg", "gif", "webp", "avif"]);

export function fileExtension(path: string) {
  const name = path.split("/").pop() || "";
  const index = name.lastIndexOf(".");
  return index > 0 ? name.slice(index + 1).toLowerCase() : "";
}

export function librarySection(path: string): LibrarySection {
  const parts = path.split("/");
  if (parts.some((part) => part.startsWith("."))) return "system";
  if (["attachments", "uploads"].includes(parts[0].toLowerCase())) return "attachments";
  return ["md", "markdown"].includes(fileExtension(path)) ? "notes" : "attachments";
}

export function fileKind(path: string): "text" | "image" | "pdf" | "download" {
  const ext = fileExtension(path);
  if (editableExtensions.has(ext)) return "text";
  if (rasterExtensions.has(ext)) return "image";
  return ext === "pdf" ? "pdf" : "download";
}

export function splitLibrary(files: LibraryFile[], language: string) {
  const filesBySection: Record<LibrarySection, LibraryFile[]> = {notes: [], attachments: [], system: []};
  for (const file of files) filesBySection[librarySection(file.path)].push(file);

  const sorter = new Intl.Collator(language, {numeric: true, sensitivity: "base"});
  const groups = (key: LibrarySection) => {
    const result = new Map<string, LibraryFile[]>();
    for (const file of filesBySection[key]) {
      const folder = file.folder || file.path.split("/").slice(0, -1).join("/");
      const group = result.get(folder);
      if (group) group.push(file);
      else result.set(folder, [file]);
    }
    return Array.from(result, ([folder, children]) => [
      folder,
      children.sort((a, b) => (
        folder === PERSONAL_NOTES_FOLDER ? (b.created_at ?? 0) - (a.created_at ?? 0) : 0
      ) || sorter.compare(a.name, b.name)),
    ] as const).sort(([a], [b]) =>
      Number(b === PERSONAL_NOTES_FOLDER) - Number(a === PERSONAL_NOTES_FOLDER) || sorter.compare(a, b)
    );
  };

  return {
    counts: {notes: filesBySection.notes.length, attachments: filesBySection.attachments.length, system: filesBySection.system.length},
    groups: {notes: groups("notes"), attachments: groups("attachments"), system: groups("system")},
  };
}

export function formatFileSize(bytes: number, language: string) {
  const format = (n: number) => new Intl.NumberFormat(language, {maximumFractionDigits: 1}).format(n);
  if (bytes < 1024) return `${format(bytes)} B`;
  if (bytes < 1024 ** 2) return `${format(bytes / 1024)} KB`;
  return `${format(bytes / 1024 ** 2)} MB`;
}
