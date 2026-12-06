import { build } from "esbuild";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const distDir = resolve(__dirname, "dist");
mkdirSync(distDir, { recursive: true });

const jsResult = await build({
  entryPoints: [resolve(__dirname, "src/main.ts")],
  bundle: true,
  format: "iife",
  target: ["es2022"],
  minify: true,
  write: false,
  platform: "browser",
});

const jsCode = jsResult.outputFiles[0].text;
const cssCode = readFileSync(resolve(__dirname, "src/styles.css"), "utf8");
const template = readFileSync(resolve(__dirname, "src/template.html"), "utf8");

// Embed the native variable font (Google Sans Flex at wdth 92, opsz 8-40,
// wght 100-1000) so text metrics match Antigravity's own webfont exactly.
const fontPath = resolve(__dirname, "assets/fonts/google-sans-flex.woff2");
const fontCss = existsSync(fontPath)
  ? `@font-face{font-family:"Google Sans Flex";font-style:normal;font-weight:100 1000;font-stretch:92%;font-display:block;src:url(data:font/woff2;base64,${readFileSync(fontPath).toString("base64")}) format("woff2");}`
  : "";

// Safely inline JS/CSS without accidental </script> or </style> termination
const safeCss = (fontCss + cssCode).replace(/<\/style>/gi, "<\\/style>");
const safeJs = jsCode.replace(/<\/script>/gi, "<\\/script>");

const html = template
  .replace("/*__CODEX_FORGE_CSS__*/", () => safeCss)
  .replace("/*__CODEX_FORGE_JS__*/", () => safeJs);

const outFile = resolve(distDir, "app.html");
writeFileSync(outFile, html, "utf8");

const kb = (Buffer.byteLength(html, "utf8") / 1024).toFixed(1);
console.log(`Built single-file MCP App: ${outFile} (${kb} KB)`);
