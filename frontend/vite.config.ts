import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    // Without this each icon is its own request, and browsers open only six at a time.
    rollupOptions: { output: { manualChunks: (id) => (id.includes("/lucide-react/") ? "icons" : undefined) } },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8742",
        changeOrigin: true,
      },
      "/mcp": {
        target: "http://127.0.0.1:8742",
        changeOrigin: true,
      },
    },
  },
});
