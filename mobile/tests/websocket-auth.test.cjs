const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { runInNewContext } = require("node:vm");
const ts = require("typescript");

const source = readFileSync(path.join(__dirname, "../src/api/client.ts"), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText;

function loadClient(platform) {
  const exports = {};
  class Socket {
    constructor(url, protocols, options) {
      Object.assign(this, { url, protocols, options });
    }
  }
  runInNewContext(compiled, {
    exports, URL, WebSocket: Socket,
    require(dependency) {
      if (dependency === "../utils/noteFeedFilters") return {};
      assert.equal(dependency, "react-native");
      return { Platform: { OS: platform } };
    },
  });
  return exports;
}

for (const platform of ["android", "ios"]) {
  test(platform + " authenticates chat and voice WebSockets via headers only", () => {
    const { JarvisApiClient } = loadClient(platform);
    const client = new JarvisApiClient("https://example.invalid", "test-session");
    for (const pathname of ["/ws/chat", "/ws/voice/live"]) {
      const ws = client.openSocket(pathname, { session_id: "a+b", token: "never-in-url" });
      const url = new URL(ws.url);
      assert.equal(url.protocol, "wss:");
      assert.equal(url.pathname, pathname);
      assert.equal(url.searchParams.get("session_id"), "a+b");
      assert.equal(url.searchParams.has("token"), false);
      assert.equal(ws.url.includes("test-session"), false);
      assert.equal(ws.options.headers.Authorization, "Bearer test-session");
    }
  });
}

test("browser uses cookies without placing the token in the URL", () => {
  const { JarvisApiClient } = loadClient("web");
  const ws = new JarvisApiClient("https://example.invalid", "test-session").openSocket("/ws/voice/live");
  assert.equal(ws.url, "wss://example.invalid/ws/voice/live");
  assert.equal(ws.options, undefined);
});

test("loopback exceptions require exact hostnames", () => {
  const { isLocalHostUrl, isCleartextRemoteUrl } = loadClient("android");
  assert.equal(isLocalHostUrl("http://localhost:7777"), true);
  assert.equal(isLocalHostUrl("http://10.0.2.2:7777"), true);
  assert.equal(isCleartextRemoteUrl("http://example.invalid"), true);
  assert.equal(isLocalHostUrl("http://localhost.example.invalid"), false);
  assert.equal(isLocalHostUrl("http://127.0.0.1.example.invalid"), false);
});
