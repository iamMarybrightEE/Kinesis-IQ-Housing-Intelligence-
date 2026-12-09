import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the dashboard runs on :5173 and forwards /api to the Pod 1 API on :8000.
// In production `npm run build` writes dist/, which the API serves at http://127.0.0.1:8000/.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
