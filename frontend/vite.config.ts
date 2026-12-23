import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const proxy = {
  "/api": {
    target: process.env.API_URL ?? "http://localhost:8000",
    rewrite: (p: string) => p.replace(/^\/api/, ""),
  },
};
export default defineConfig({ plugins: [react()], server: { proxy }, preview: { proxy } });
