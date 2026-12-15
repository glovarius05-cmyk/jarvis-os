export function sameUtf8(preview: string, bytes: Uint8Array): boolean {
  const expected = new TextEncoder().encode(preview);
  return bytes.length === expected.length && bytes.every((value, index) => value === expected[index]);
}

export async function pngPhoto(file: File): Promise<string> {
  if (!file.size || file.size > 8 * 1024 * 1024 || !["image/png", "image/jpeg"].includes(file.type)) {
    throw new Error("Invalid input photo");
  }
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  try {
    if (bitmap.width * bitmap.height > 24_000_000) throw new Error("Input photo too large");
    const ratio = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * ratio));
    canvas.height = Math.max(1, Math.round(bitmap.height * ratio));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("No 2D canvas");
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const output = canvas.toDataURL("image/png");
    const header = "data:image/png;base64,";
    if (!output.startsWith(header) || output.length > header.length + Math.ceil(4 * 1024 * 1024 / 3) * 4) {
      throw new Error("Normalized photo too large");
    }
    return output;
  } finally { bitmap.close(); }
}
