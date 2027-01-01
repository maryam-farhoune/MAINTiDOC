import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En développement, /api/* est relayé vers FastAPI (uvicorn sur le port 8000) sans le préfixe.
// En production, l'API sert l'interface construite sur /app.
export default defineConfig({
  base: process.env.NODE_ENV === "production" ? "/app/" : "/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.API_URL ?? "http://localhost:8000",
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
});
