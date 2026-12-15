import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development (`npm run dev`, then http://127.0.0.1:5173/vm/) API calls are proxied to the backend on :8000.
// For normal use, `npm run build` and the backend serves frontend/dist itself, at /vm/ (the Home page is at /).
export default defineConfig({
  base: "/vm/",
  plugins: [react()],
  // fs.allow: main.tsx imports the shared UltraCU tokens from ../../ui
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" }, fs: { allow: ["..", "../../ui"] } },
  build: { outDir: "dist", emptyOutDir: true },
});
