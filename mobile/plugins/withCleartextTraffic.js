const { AndroidConfig, withAndroidManifest } = require("expo/config-plugins");

/**
 * Enforce HTTPS by default in production Android builds (`usesCleartextTraffic="false"`).
 * Local HTTP cleartext traffic is only enabled when explicitly opted in via `JARVIS_ALLOW_CLEARTEXT=1`.
 */
module.exports = function withCleartextTraffic(config) {
  return withAndroidManifest(config, (cfg) => {
    const mainApp = AndroidConfig.Manifest.getMainApplicationOrThrow(cfg.modResults);
    const allowCleartext = process.env.JARVIS_ALLOW_CLEARTEXT === "1";
    mainApp.$["android:usesCleartextTraffic"] = allowCleartext ? "true" : "false";
    return cfg;
  });
};
