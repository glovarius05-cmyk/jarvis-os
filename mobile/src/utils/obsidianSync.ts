import { Directory, File } from "expo-file-system";
import type { JarvisApiClient } from "../api/client";
import type { BrainManifestItem, ObsidianSyncConfig, ObsidianSyncResult } from "../types/api";

const SKIP_NAMES = new Set([".obsidian", ".git", ".trash", ".DS_Store", "node_modules", "__pycache__"]);
const NOTE_EXTS = [".md", ".txt"];

const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

export function sha256Utf8(text: string): string {
  const bytes = new TextEncoder().encode(text);
  const bitLen = bytes.length * 8;
  const paddedLen = Math.ceil((bytes.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLen);
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const dv = new DataView(padded.buffer);
  dv.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
  dv.setUint32(paddedLen - 4, bitLen >>> 0, false);

  let h0 = 0x6a09e667;
  let h1 = 0xbb67ae85;
  let h2 = 0x3c6ef372;
  let h3 = 0xa54ff53a;
  let h4 = 0x510e527f;
  let h5 = 0x9b05688c;
  let h6 = 0x1f83d9ab;
  let h7 = 0x5be0cd19;

  const w = new Uint32Array(64);
  const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));

  for (let i = 0; i < paddedLen; i += 64) {
    for (let t = 0; t < 16; t++) {
      w[t] = dv.getUint32(i + t * 4, false);
    }
    for (let t = 16; t < 64; t++) {
      const s0 = rotr(w[t - 15], 7) ^ rotr(w[t - 15], 18) ^ (w[t - 15] >>> 3);
      const s1 = rotr(w[t - 2], 17) ^ rotr(w[t - 2], 19) ^ (w[t - 2] >>> 10);
      w[t] = (w[t - 16] + s0 + w[t - 7] + s1) >>> 0;
    }

    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;

    for (let t = 0; t < 64; t++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + K[t] + w[t]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;

      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }

    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }

  return [h0, h1, h2, h3, h4, h5, h6, h7].map((v) => v.toString(16).padStart(8, "0")).join("");
}

function isNoteFile(name: string): boolean {
  const low = name.toLowerCase();
  return NOTE_EXTS.some((ext) => low.endsWith(ext));
}

interface LocalEntry {
  relPath: string;
  file: File;
  content: string;
  sha256: string;
  mtimeMs: number;
}

async function scanLocalVault(dir: Directory, prefix = "", out: Map<string, LocalEntry> = new Map()): Promise<Map<string, LocalEntry>> {
  const children = dir.list();
  for (const child of children) {
    const name = child.name;
    if (!name || name.startsWith(".") || SKIP_NAMES.has(name)) continue;
    const rel = prefix ? `${prefix}/${name}` : name;
    if (child instanceof Directory) {
      await scanLocalVault(child, rel, out);
    } else if (child instanceof File && isNoteFile(name)) {
      try {
        const content = await child.text();
        const sha256 = sha256Utf8(content);
        const mtimeMs = child.modificationTime || 0;
        out.set(rel, { relPath: rel, file: child, content, sha256, mtimeMs });
      } catch {}
    }
  }
  return out;
}

function findOrCreateSubdir(parent: Directory, name: string): Directory {
  const existing = parent.list().find((item): item is Directory => item instanceof Directory && item.name === name);
  if (existing) return existing;
  return parent.createDirectory(name);
}

function writeLocalNote(rootDir: Directory, relPath: string, content: string): void {
  const parts = relPath.split("/").filter(Boolean);
  if (parts.length === 0) return;
  const filename = parts[parts.length - 1];
  let cur = rootDir;
  for (let i = 0; i < parts.length - 1; i++) {
    cur = findOrCreateSubdir(cur, parts[i]);
  }
  const existingFile = cur.list().find((item): item is File => item instanceof File && item.name === filename);
  const target = existingFile || cur.createFile("text/markdown", filename);
  target.write(content);
}

export async function pickObsidianVaultFolder(): Promise<{ uri: string; name: string } | null> {
  const picked = await Directory.pickDirectoryAsync();
  if (!picked?.uri) return null;
  const cleanName = picked.name || decodeURIComponent(picked.uri.split("%3A").pop() || "Obsidian");
  return { uri: picked.uri, name: cleanName };
}

export async function syncObsidianVault(
  client: JarvisApiClient,
  config: ObsidianSyncConfig
): Promise<ObsidianSyncResult> {
  const rootDir = new Directory(config.folderUri);
  const localMap = await scanLocalVault(rootDir);
  const remoteResp = await client.getBrainManifest(config.brain);
  const remoteMap = new Map<string, BrainManifestItem>();
  for (const item of remoteResp.files || []) {
    remoteMap.set(item.path, item);
  }

  const known = config.knownHashes || {};
  const nextHashes: Record<string, string> = {};
  const allPaths = new Set<string>([...localMap.keys(), ...remoteMap.keys()]);

  let uploaded = 0;
  let downloaded = 0;
  let unchanged = 0;
  const errors: string[] = [];

  for (const relPath of allPaths) {
    const loc = localMap.get(relPath);
    const rem = remoteMap.get(relPath);
    const prevHash = known[relPath];

    try {
      if (loc && !rem) {
        const res = await client.writeBrainFile(relPath, loc.content, config.brain);
        nextHashes[relPath] = res.sha256 || loc.sha256;
        uploaded += 1;
      } else if (!loc && rem) {
        const remoteFile = await client.readBrainFile(relPath, config.brain);
        writeLocalNote(rootDir, relPath, remoteFile.content);
        nextHashes[relPath] = rem.sha256;
        downloaded += 1;
      } else if (loc && rem) {
        if (loc.sha256 === rem.sha256) {
          nextHashes[relPath] = rem.sha256;
          unchanged += 1;
          continue;
        }
        const localChanged = prevHash ? loc.sha256 !== prevHash : true;
        const remoteChanged = prevHash ? rem.sha256 !== prevHash : true;
        let pushLocal = false;

        if (localChanged && !remoteChanged) {
          pushLocal = true;
        } else if (!localChanged && remoteChanged) {
          pushLocal = false;
        } else {
          pushLocal = loc.mtimeMs > rem.mtime * 1000;
        }

        if (pushLocal) {
          const res = await client.writeBrainFile(relPath, loc.content, config.brain);
          nextHashes[relPath] = res.sha256 || loc.sha256;
          uploaded += 1;
        } else {
          const remoteFile = await client.readBrainFile(relPath, config.brain);
          writeLocalNote(rootDir, relPath, remoteFile.content);
          nextHashes[relPath] = rem.sha256;
          downloaded += 1;
        }
      }
    } catch (e) {
      errors.push(`${relPath}: ${e instanceof Error ? e.message : String(e)}`);
      if (loc) nextHashes[relPath] = loc.sha256;
      else if (rem) nextHashes[relPath] = rem.sha256;
    }
  }

  const summary = `↑${uploaded} ↓${downloaded}${errors.length ? ` (ошибок: ${errors.length})` : ""}`;
  return {
    uploaded,
    downloaded,
    unchanged,
    errors,
    nextConfig: {
      ...config,
      lastSyncAt: Date.now(),
      lastSummary: summary,
      knownHashes: nextHashes,
    },
  };
}
