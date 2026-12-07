import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { App } from "./App";
import { AdminGate } from "./components/AdminGate";
import { ThemeProvider } from "./theme/ThemeProvider";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <AdminGate>
        <App />
      </AdminGate>
    </ThemeProvider>
  </StrictMode>
);
