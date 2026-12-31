import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the page runs on :5173 and API calls go to Scout on :8000.
// The built app (npm run build) is served by Scout itself.
const API = ["/auth", "/profiles", "/jobs", "/outreach", "/tailored-cvs", "/cover-letters", "/company-lists",
  "/do-not-contact", "/settings", "/status", "/usage", "/gmail"];

export default defineConfig({
  plugins: [react()],
  server: { proxy: Object.fromEntries(API.map((path) => [path, "http://127.0.0.1:8000"])) },
});
