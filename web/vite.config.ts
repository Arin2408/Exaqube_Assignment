import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, proxy the API and the live socket to the allocator on :8000.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/state": "http://localhost:8000",
      "/kpis": "http://localhost:8000",
      "/decisions": "http://localhost:8000",
      "/overrides": "http://localhost:8000",
      "/live": { target: "ws://localhost:8000", ws: true },
    },
  },
});
