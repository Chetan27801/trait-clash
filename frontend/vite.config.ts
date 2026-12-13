import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In dev, the browser talks to Vite (port 5173) and Vite forwards /ws to FastAPI.
// Same origin for the browser, so no CORS setup and no hard-coded backend URL.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/ws": { target: "ws://localhost:8000", ws: true },
      "/api": "http://localhost:8000",
    },
  },
});
