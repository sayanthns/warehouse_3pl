/// <reference types="vitest" />
import { readFileSync, renameSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vue from "@vitejs/plugin-vue";
import { defineConfig, type Plugin } from "vite";

const root = path.dirname(fileURLToPath(import.meta.url));
const { version } = JSON.parse(readFileSync(path.join(root, "package.json"), "utf8"));
const isAndroid = process.env.BUILD_TARGET === "android";
const assets = path.join(root, "../warehouse_3pl/public/mobile");

/** Frappe serves the page at /wms, so it can put the CSRF token in it. The rest stays a static asset. */
function moveIndexToFrappePage(): Plugin {
  return {
    name: "move-index-to-frappe-page",
    apply: "build",
    closeBundle: () => renameSync(path.join(assets, "index.html"), path.join(root, "../warehouse_3pl/www/wms.html")),
  };
}

/** The Android app has no page from the server, so there is no token to fill in. */
const removeCsrfScript: Plugin = {
  name: "remove-csrf-script",
  transformIndexHtml: (html) => html.replace(/\s*<script>window\.csrf_token.*<\/script>/, ""),
};

export default defineConfig(({ command }) => ({
  base: command === "serve" || isAndroid ? "./" : "/assets/warehouse_3pl/mobile/",
  plugins: [vue(), isAndroid ? removeCsrfScript : moveIndexToFrappePage()],
  resolve: { alias: { "@": path.join(root, "src") } },
  define: { __APP_VERSION__: JSON.stringify(version) },
  build: { outDir: isAndroid ? path.join(root, "www") : assets, emptyOutDir: true, target: "es2020" },
  test: { environment: "happy-dom" },
}));
