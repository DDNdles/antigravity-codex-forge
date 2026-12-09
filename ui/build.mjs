import { build } from "esbuild";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const distDir = resolve(__dirname, "dist");
mkdirSync(distDir, { recursive: true });

// Strip 38 unused zod/v4 locale bundles (~155 KB) while keeping `en` intact
const stripUnusedZodLocales = {
  name: "strip-unused-zod-locales",
  setup(b) {
    b.onLoad({ filter: /[\\/]zod[\\/]v4[\\/]locales[\\/]index\.js$/ }, () => ({
      contents: 'export { default as en } from "./en.js";',
      loader: "js",
    }));
  },
};

const [jsResult, cssResult, inlineJsResult, inlineCssResult] = await Promise.all([
  build({
    entryPoints: [resolve(__dirname, "src/main.ts")],
    bundle: true,
    format: "iife",
    target: ["es2022"],
    minify: true,
    write: false,
    platform: "browser",
    plugins: [stripUnusedZodLocales],
  }),
  build({
    entryPoints: [resolve(__dirname, "src/styles.css")],
    bundle: false,
    minify: true,
    write: false,
  }),
  build({
    entryPoints: [resolve(__dirname, "src/inline_main.ts")],
    bundle: true,
    format: "iife",
    target: ["es2022"],
    minify: true,
    write: false,
    platform: "browser",
  }),
  build({
    entryPoints: [resolve(__dirname, "src/inline_styles.css")],
    bundle: false,
    minify: true,
    write: false,
  }),
]);

const jsCode = jsResult.outputFiles[0].text;
const cssCode = cssResult.outputFiles[0].text;
const inlineJsCode = inlineJsResult.outputFiles[0].text;
const inlineCssCode = inlineCssResult.outputFiles[0].text;
const template = readFileSync(resolve(__dirname, "src/template.html"), "utf8");

// Embed the native variable fonts (Google Sans Flex at wdth 92, opsz 8-40,
// wght 100-1000; Google Sans Code wght 300-800) with font-display:swap so
// first paint is never blocked while decoding inline WOFF2 faces.
const fontPath = resolve(__dirname, "assets/fonts/google-sans-flex.woff2");
const monoLatinPath = resolve(__dirname, "assets/fonts/google-sans-code-latin.woff2");
const monoLatinExtPath = resolve(__dirname, "assets/fonts/google-sans-code-latin-ext.woff2");
const sansFontCss = existsSync(fontPath)
  ? `@font-face{font-family:"Google Sans Flex";font-style:normal;font-weight:100 1000;font-stretch:92%;font-display:swap;src:url(data:font/woff2;base64,${readFileSync(fontPath).toString("base64")}) format("woff2");}`
  : "";
const fontCss =
  sansFontCss +
  (existsSync(monoLatinPath)
    ? `@font-face{font-family:"Google Sans Code";font-style:normal;font-weight:300 800;font-display:swap;unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD;src:url(data:font/woff2;base64,${readFileSync(monoLatinPath).toString("base64")}) format("woff2");}`
    : "") +
  (existsSync(monoLatinExtPath)
    ? `@font-face{font-family:"Google Sans Code";font-style:normal;font-weight:300 800;font-display:swap;unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF;src:url(data:font/woff2;base64,${readFileSync(monoLatinExtPath).toString("base64")}) format("woff2");}`
    : "");

// Safely inline JS/CSS without accidental </script> or </style> termination
const safeCss = (fontCss + cssCode).replace(/<\/style>/gi, "<\\/style>");
const safeJs = jsCode.replace(/<\/script>/gi, "<\\/script>");
const html = template
  .replace("/*__CODEX_FORGE_CSS__*/", () => safeCss)
  .replace("/*__CODEX_FORGE_JS__*/", () => safeJs);

const outFile = resolve(distDir, "app.html");
writeFileSync(outFile, html, "utf8");

// Ultra-light inline card bundle (~20 KB: zero embedded WOFF2 fonts, zero zod/ext-apps)
const safeInlineCss = inlineCssCode.replace(/<\/style>/gi, "<\\/style>");
const safeInlineJs = inlineJsCode.replace(/<\/script>/gi, "<\\/script>");
const inlineHtml = template
  .replace("/*__CODEX_FORGE_CSS__*/", () => safeInlineCss)
  .replace("/*__CODEX_FORGE_JS__*/", () => safeInlineJs);

const inlineOutFile = resolve(distDir, "inline.html");
writeFileSync(inlineOutFile, inlineHtml, "utf8");

const kb = (Buffer.byteLength(html, "utf8") / 1024).toFixed(1);
const inlineKb = (Buffer.byteLength(inlineHtml, "utf8") / 1024).toFixed(1);
console.log(`Built single-file MCP App: ${outFile} (${kb} KB)`);
console.log(`Built ultra-light inline MCP App: ${inlineOutFile} (${inlineKb} KB)`);
