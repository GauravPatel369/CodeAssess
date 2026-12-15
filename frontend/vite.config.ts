import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Proxy everything to the API gateway, so the browser sees one origin.
    // That keeps CORS out of the dev loop, and means the WebSocket URL the API
    // returns ("/ws/rooms/...") works as a relative path. The gateway routes
    // each path to the service that owns it; the frontend neither knows nor
    // cares that there are eight services behind it.
    proxy: {
      "/api": { target: "http://localhost:8080", changeOrigin: true },
      "/ws": { target: "ws://localhost:8080", ws: true },
      "/health": { target: "http://localhost:8080", changeOrigin: true },
    },
  },
  build: { outDir: "dist", sourcemap: true },
});
