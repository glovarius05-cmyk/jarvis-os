// Expo / React Native flat ESLint configuration (requires `npx expo install --dev eslint eslint-config-expo`).
const { defineConfig } = require("eslint/config");
const expoConfig = require("eslint-config-expo/flat");

module.exports = defineConfig([
  expoConfig,
  {
    ignores: ["dist/*", ".expo/*", "android/*", "ios/*"],
  },
]);
