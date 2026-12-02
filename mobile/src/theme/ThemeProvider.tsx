import React, { createContext, useContext, useState } from "react";
import { useColorScheme } from "react-native";
import { GOLD_TOKENS } from "../constants/theme";

export type MobileThemeMode = "dark" | "light" | "system";
export type MobileResolvedTheme = "dark" | "light";

interface MobileThemeContextValue {
  mode: MobileThemeMode;
  resolved: MobileResolvedTheme;
  tokens: (typeof GOLD_TOKENS)["dark"] | (typeof GOLD_TOKENS)["light"];
  setMode: (mode: MobileThemeMode) => void;
}

const MobileThemeContext = createContext<MobileThemeContextValue>({
  mode: "dark",
  resolved: "dark",
  tokens: GOLD_TOKENS.dark,
  setMode: () => {},
});

export function MobileThemeProvider({ children }: { children: React.ReactNode }) {
  const systemScheme = useColorScheme();
  const [mode, setMode] = useState<MobileThemeMode>("dark");
  const resolved: MobileResolvedTheme =
    mode === "system" ? (systemScheme === "light" ? "light" : "dark") : mode;
  const tokens = resolved === "light" ? GOLD_TOKENS.light : GOLD_TOKENS.dark;

  return (
    <MobileThemeContext.Provider value={{ mode, resolved, tokens, setMode }}>
      {children}
    </MobileThemeContext.Provider>
  );
}

export function useMobileTheme(): MobileThemeContextValue {
  return useContext(MobileThemeContext);
}
