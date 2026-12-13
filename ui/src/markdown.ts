import { icons } from "./icons";

export function escapeHtml(input: string): string {
  return (input || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// ---------------------------------------------------------------------------
// Zero-Dependency Calibrated Syntax Highlighter (Antigravity Light & Dark)
// ---------------------------------------------------------------------------

const LANG_KEYWORDS: Record<string, Set<string>> = {
  js: new Set([
    "async", "await", "break", "case", "catch", "class", "const", "continue", "default",
    "delete", "do", "else", "enum", "export", "extends", "false", "finally", "for",
    "from", "function", "if", "implements", "import", "in", "instanceof", "interface",
    "let", "new", "null", "of", "private", "protected", "public", "readonly", "return",
    "static", "super", "switch", "this", "throw", "true", "try", "type", "typeof",
    "undefined", "var", "void", "while", "yield", "as", "satisfies",
  ]),
  py: new Set([
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
    "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
    "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
    "return", "try", "while", "with", "yield", "match", "case", "self", "cls",
  ]),
  sh: new Set([
    "if", "then", "else", "elif", "fi", "for", "in", "do", "done", "while", "case", "esac",
    "function", "export", "local", "return", "exit", "echo", "cd", "pwd", "ls", "grep",
    "sed", "awk", "curl", "git", "npm", "npx", "node", "python", "python3", "pip", "pytest",
    "Set-Location", "Get-ChildItem", "Select-String", "param", "foreach",
  ]),
  go: new Set([
    "break", "case", "chan", "const", "continue", "default", "defer", "else", "fallthrough",
    "for", "func", "go", "goto", "if", "import", "interface", "map", "package", "range",
    "return", "select", "struct", "switch", "type", "var", "true", "false", "nil",
  ]),
  rust: new Set([
    "as", "async", "await", "break", "const", "continue", "crate", "else", "enum", "extern",
    "false", "fn", "for", "if", "impl", "in", "let", "loop", "match", "mod", "move", "mut",
    "pub", "ref", "return", "self", "Self", "static", "struct", "super", "trait", "true",
    "type", "unsafe", "use", "where", "while",
  ]),
  sql: new Set([
    "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE",
    "CREATE", "TABLE", "ALTER", "DROP", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "ON",
    "GROUP", "BY", "ORDER", "LIMIT", "AS", "AND", "OR", "NOT", "NULL", "PRIMARY", "KEY",
    "select", "from", "where", "insert", "into", "values", "update", "set", "delete",
    "create", "table", "join", "on", "group", "by", "order", "limit", "as", "and", "or",
  ]),
};

function resolveLangFamily(lang: string): string {
  const l = (lang || "").toLowerCase().trim();
  if (["ts", "tsx", "typescript", "js", "jsx", "javascript", "mjs", "cjs"].includes(l)) return "js";
  if (["py", "python", "python3"].includes(l)) return "py";
  if (["json", "jsonc"].includes(l)) return "json";
  if (["sh", "bash", "zsh", "shell", "ps1", "powershell", "pwsh", "cmd"].includes(l)) return "sh";
  if (["go", "golang"].includes(l)) return "go";
  if (["rs", "rust"].includes(l)) return "rust";
  if (["sql", "sqlite", "postgres"].includes(l)) return "sql";
  if (["css", "scss", "less"].includes(l)) return "css";
  if (["html", "xml", "svg"].includes(l)) return "html";
  if (["diff", "patch"].includes(l)) return "diff";
  return "";
}

export function highlightCode(raw: string, lang: string): string {
  const family = resolveLangFamily(lang);
  if (!family || raw.length > 28000) {
    return escapeHtml(raw);
  }

  if (family === "diff") {
    return raw
      .split("\n")
      .map((line) => {
        const esc = escapeHtml(line);
        if (line.startsWith("+") && !line.startsWith("+++")) return `<span class="ag-syn-add">${esc}</span>`;
        if (line.startsWith("-") && !line.startsWith("---")) return `<span class="ag-syn-del">${esc}</span>`;
        if (line.startsWith("@@")) return `<span class="ag-syn-kw">${esc}</span>`;
        return esc;
      })
      .join("\n");
  }

  if (family === "json") {
    const tokenRe = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
    let out = "";
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = tokenRe.exec(raw)) !== null) {
      if (m.index > last) out += escapeHtml(raw.slice(last, m.index));
      if (m[1]) {
        const cls = m[2] ? "ag-syn-prop" : "ag-syn-str";
        out += `<span class="${cls}">${escapeHtml(m[1])}</span>${escapeHtml(m[2] || "")}`;
      } else if (m[3]) {
        out += `<span class="ag-syn-kw">${escapeHtml(m[3])}</span>`;
      } else {
        out += `<span class="ag-syn-num">${escapeHtml(m[0])}</span>`;
      }
      last = tokenRe.lastIndex;
    }
    if (last < raw.length) out += escapeHtml(raw.slice(last));
    return out;
  }

  if (family === "html") {
    const tokenRe = /(<!--[\s\S]*?-->)|(<\/?[A-Za-z][A-Za-z0-9:-]*)|(\s[A-Za-z_:][A-Za-z0-9_.:-]*)(=)("[^"]*"|'[^']*')/g;
    let out = "";
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = tokenRe.exec(raw)) !== null) {
      if (m.index > last) out += escapeHtml(raw.slice(last, m.index));
      if (m[1]) out += `<span class="ag-syn-com">${escapeHtml(m[1])}</span>`;
      else if (m[2]) out += `<span class="ag-syn-kw">${escapeHtml(m[2])}</span>`;
      else if (m[3]) {
        out += `<span class="ag-syn-prop">${escapeHtml(m[3])}</span>${escapeHtml(m[4])}<span class="ag-syn-str">${escapeHtml(m[5])}</span>`;
      }
      last = tokenRe.lastIndex;
    }
    if (last < raw.length) out += escapeHtml(raw.slice(last));
    return out;
  }

  if (family === "css") {
    const tokenRe = /(\/\*[\s\S]*?\*\/)|(--[A-Za-z0-9_-]+)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(#[0-9a-fA-F]{3,8}\b|\b\d+(?:\.\d+)?(?:px|rem|em|%|vh|vw|ms|s|deg)?\b)|(@[a-zA-Z-]+)/g;
    let out = "";
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = tokenRe.exec(raw)) !== null) {
      if (m.index > last) out += escapeHtml(raw.slice(last, m.index));
      if (m[1]) out += `<span class="ag-syn-com">${escapeHtml(m[1])}</span>`;
      else if (m[2]) out += `<span class="ag-syn-prop">${escapeHtml(m[2])}</span>`;
      else if (m[3]) out += `<span class="ag-syn-str">${escapeHtml(m[3])}</span>`;
      else if (m[4]) out += `<span class="ag-syn-num">${escapeHtml(m[4])}</span>`;
      else if (m[5]) out += `<span class="ag-syn-kw">${escapeHtml(m[5])}</span>`;
      last = tokenRe.lastIndex;
    }
    if (last < raw.length) out += escapeHtml(raw.slice(last));
    return out;
  }

  const kwSet = LANG_KEYWORDS[family] || new Set<string>();
  const commentPart = family === "py" || family === "sh" ? "(#[^\\n]*)" : "(\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/)";
  const tokenRe = new RegExp(
    `${commentPart}|("(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*'|\`(?:\\\\.|[^\`\\\\])*\`)|\\b(0x[0-9a-fA-F]+|\\d+(?:\\.\\d+)?)\\b|\\b([A-Za-z_][A-Za-z0-9_]*)\\b`,
    "g"
  );

  let out = "";
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = tokenRe.exec(raw)) !== null) {
    if (m.index > last) out += escapeHtml(raw.slice(last, m.index));
    if (m[1]) {
      out += `<span class="ag-syn-com">${escapeHtml(m[1])}</span>`;
    } else if (m[2]) {
      out += `<span class="ag-syn-str">${escapeHtml(m[2])}</span>`;
    } else if (m[3]) {
      out += `<span class="ag-syn-num">${escapeHtml(m[3])}</span>`;
    } else if (m[4]) {
      const word = m[4];
      const nextChar = raw[tokenRe.lastIndex] || "";
      if (kwSet.has(word)) {
        out += `<span class="ag-syn-kw">${escapeHtml(word)}</span>`;
      } else if (/^[A-Z][A-Za-z0-9_]*$/.test(word) && word.length > 1) {
        out += `<span class="ag-syn-type">${escapeHtml(word)}</span>`;
      } else if (nextChar === "(") {
        out += `<span class="ag-syn-fn">${escapeHtml(word)}</span>`;
      } else {
        out += escapeHtml(word);
      }
    }
    last = tokenRe.lastIndex;
  }
  if (last < raw.length) out += escapeHtml(raw.slice(last));
  return out;
}

// ---------------------------------------------------------------------------
// Inline Markdown Formatting (supports file:// clickable Antigravity links)
// ---------------------------------------------------------------------------

function parseCodexDirectiveAttrs(rawAttrs: string): Record<string, string> {
  const attrs: Record<string, string> = {};
  const attrRe = /([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s}]+))/g;
  let m: RegExpExecArray | null;
  while ((m = attrRe.exec(rawAttrs)) !== null) {
    attrs[m[1]] = m[2] ?? m[3] ?? m[4] ?? "";
  }
  return attrs;
}

function renderCodexFileCitation(explicitLabel: string | undefined, rawAttrs: string): string | null {
  const attrs = parseCodexDirectiveAttrs(rawAttrs);
  const rawPath = (attrs.path || "").trim();
  if (!rawPath) return null;

  const startNum = /^\d+$/.test((attrs.line_range_start || "").trim())
    ? Number(attrs.line_range_start.trim())
    : 0;
  const endNum = /^\d+$/.test((attrs.line_range_end || "").trim())
    ? Number(attrs.line_range_end.trim())
    : 0;

  let displayPath = rawPath;
  if (/^file:\/\//i.test(rawPath)) {
    try {
      displayPath = decodeURIComponent(rawPath.replace(/^file:\/\/\/?/i, ""));
    } catch {
      displayPath = rawPath.replace(/^file:\/\/\/?/i, "");
    }
  }
  const normalized = displayPath.replace(/\\/g, "/").replace(/\/+$/, "");
  const baseName = normalized.slice(normalized.lastIndexOf("/") + 1) || normalized || "File";
  const lineSuffix =
    startNum > 0
      ? endNum > startNum
        ? `:L${startNum}-L${endNum}`
        : `:L${startNum}`
      : "";
  const label = (explicitLabel || "").trim() || `${baseName}${lineSuffix}`;
  const title = `${displayPath}${lineSuffix}`;

  let fileUri = "";
  if (/^file:\/\//i.test(rawPath)) {
    fileUri = startNum > 0 && !rawPath.includes("#") ? `${rawPath}#L${startNum}` : rawPath;
  } else if (/^[A-Za-z]:[\\/]/.test(rawPath)) {
    const fwd = rawPath.replace(/\\/g, "/");
    fileUri = `file:///${encodeURI(fwd).replace(/#/g, "%23")}${startNum > 0 ? `#L${startNum}` : ""}`;
  } else if (/^\/(?!\/)/.test(rawPath)) {
    fileUri = `file://${encodeURI(rawPath).replace(/#/g, "%23")}${startNum > 0 ? `#L${startNum}` : ""}`;
  }

  if (fileUri) {
    return `<a class="ag-link ag-file-link ag-citation-chip" href="${escapeHtml(fileUri)}" data-open-file-uri="${escapeHtml(fileUri)}" title="${escapeHtml(title)}">${escapeHtml(label)}</a>`;
  }
  return `<span class="ag-citation-chip" title="${escapeHtml(title)}">${escapeHtml(label)}</span>`;
}

function renderInline(raw: string): string {
  const codeSlots: string[] = [];
  let text = raw.replace(/`([^`\n]+)`/g, (_, code) => {
    const idx = codeSlots.length;
    codeSlots.push(`<code class="ag-inline-code">${escapeHtml(code)}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });

  // Codex native inline file citations: :codex-file-citation{path="..." line_range_start="..."}
  text = text.replace(
    /:codex-file-citation(?:\[([^\]]*)\])?\{([^}]+)\}/g,
    (full, label: string | undefined, attrs: string) => {
      const html = renderCodexFileCitation(label, attrs);
      if (!html) return full;
      const idx = codeSlots.length;
      codeSlots.push(html);
      return `\u0000CODE${idx}\u0000`;
    }
  );

  text = escapeHtml(text);

  // Workspace file links [label](file:///...)
  text = text.replace(
    /\[([^\]]+)\]\((file:\/\/[^\s)]+)\)/g,
    '<a class="ag-link ag-file-link" href="$2" data-open-file-uri="$2">$1</a>'
  );
  // External HTTP(S) links
  text = text.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a class="ag-link" href="$2" data-open-link="$2">$1</a>'
  );

  // Emphasis & strikethrough
  text = text.replace(/\*\*\*([^*]+)\*\*\*/g, "<strong><em>$1</em></strong>");
  text = text.replace(/\*\*([^*]+)\*\*\*/g, "<strong>$1</strong>*");
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, "$1<em>$2</em>");
  text = text.replace(/~~([^~]+)~~/g, "<del>$1</del>");

  text = text.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeSlots[Number(idx)] ?? "");
  return text;
}

// ---------------------------------------------------------------------------
// Block-Level Markdown Parser (Enables Zero-Flicker Streaming DOM Diffing!)
// ---------------------------------------------------------------------------

interface MdBlock {
  raw: string;
  render: (streamingLast: boolean) => string;
}

function parseMarkdownBlocks(source: string): MdBlock[] {
  if (!source) return [];
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  const blocks: MdBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code block (tolerates open fence while streaming)
    const fenceMatch = line.match(/^\s*```([A-Za-z0-9_+#.-]*)\s*$/);
    if (fenceMatch) {
      const startIdx = i;
      const lang = fenceMatch[1] || "text";
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
        codeLines.push(lines[i]);
        i++;
      }
      const closed = i < lines.length;
      if (closed) i++;
      const rawCode = codeLines.join("\n");
      const rawBlock = lines.slice(startIdx, i).join("\n");
      blocks.push({
        raw: rawBlock,
        render: (streamingLast) => {
          const highlighted = highlightCode(rawCode, lang);
          return (
            `<div class="ag-code-block">` +
              `<div class="ag-code-header">` +
                `<span class="ag-code-lang">${escapeHtml(lang)}</span>` +
                `<button type="button" class="ag-code-copy" data-copy-code="1" title="Copy code" aria-label="Copy code">${icons.copy(14)}</button>` +
              `</div>` +
              `<pre class="ag-code-pre"><code>${highlighted}</code></pre>` +
            `</div>`
          );
        },
      });
      continue;
    }

    // Blank line
    if (!line.trim()) {
      i++;
      continue;
    }

    // Heading (# .. ####)
    const hMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (hMatch) {
      const level = hMatch[1].length;
      const content = hMatch[2].trim();
      blocks.push({
        raw: line,
        render: (streamingLast) =>
          `<h${level} class="ag-md-h${level}">${renderInline(content)}</h${level}>`,
      });
      i++;
      continue;
    }

    // Horizontal rule
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      blocks.push({ raw: line, render: () => `<hr class="ag-md-hr" />` });
      i++;
      continue;
    }

    // Blockquote
    if (/^\s*>\s?/.test(line)) {
      const startIdx = i;
      const qLines: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        qLines.push(lines[i].replace(/^\s*>\s?/, ""));
        i++;
      }
      const rawBlock = lines.slice(startIdx, i).join("\n");
      blocks.push({
        raw: rawBlock,
        render: (streamingLast) =>
          `<blockquote class="ag-md-quote">${qLines.map(renderInline).join("<br/>")}</blockquote>`,
      });
      continue;
    }

    // Markdown Table
    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])
    ) {
      const startIdx = i;
      const splitCells = (row: string) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const headers = splitCells(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitCells(lines[i]));
        i++;
      }
      const rawBlock = lines.slice(startIdx, i).join("\n");
      blocks.push({
        raw: rawBlock,
        render: () => {
          const thead = `<thead><tr>${headers.map((h) => `<th>${renderInline(h)}</th>`).join("")}</tr></thead>`;
          const tbody = `<tbody>${rows
            .map((r) => `<tr>${headers.map((_, ci) => `<td>${renderInline(r[ci] ?? "")}</td>`).join("")}</tr>`)
            .join("")}</tbody>`;
          return `<div class="ag-table-wrap"><table class="ag-md-table">${thead}${tbody}</table></div>`;
        },
      });
      continue;
    }

    // Unordered list
    if (/^\s*[-*+]\s+/.test(line)) {
      const startIdx = i;
      const itemLines: string[] = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        itemLines.push(lines[i].replace(/^\s*[-*+]\s+/, ""));
        i++;
      }
      const rawBlock = lines.slice(startIdx, i).join("\n");
      blocks.push({
        raw: rawBlock,
        render: (streamingLast) =>
          `<ul class="ag-md-list">${itemLines
            .map((txt, idx) => {
              return `<li>${renderInline(txt)}</li>`;
            })
            .join("")}</ul>`,
      });
      continue;
    }

    // Ordered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const startIdx = i;
      const itemLines: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        itemLines.push(lines[i].replace(/^\s*\d+\.\s+/, ""));
        i++;
      }
      const rawBlock = lines.slice(startIdx, i).join("\n");
      blocks.push({
        raw: rawBlock,
        render: (streamingLast) =>
          `<ol class="ag-md-list ag-md-olist">${itemLines
            .map((txt, idx) => {
              return `<li>${renderInline(txt)}</li>`;
            })
            .join("")}</ol>`,
      });
      continue;
    }

    // Paragraph
    const startIdx = i;
    const pLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\s*```/.test(lines[i]) &&
      !/^#{1,4}\s+/.test(lines[i]) &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !/^\s*>\s?/.test(lines[i])
    ) {
      pLines.push(lines[i]);
      i++;
    }
    const rawBlock = lines.slice(startIdx, i).join("\n");
    blocks.push({
      raw: rawBlock,
      render: (streamingLast) =>
        `<p class="ag-md-p">${pLines.map(renderInline).join("<br/>")}</p>`,
    });
  }

  return blocks;
}

/** One-shot Markdown HTML string (for static / collapsed renders). */
export function renderMarkdown(source: string, streaming = false): string {
  const blocks = parseMarkdownBlocks(source);
  if (blocks.length === 0) {
    return "";
  }
  return blocks.map((b, idx) => b.render(streaming && idx === blocks.length - 1)).join("");
}

/**
 * Surgical Block-Level Streaming Markdown Patcher.
 * Completed paragraphs, code blocks, tables, and lists are NEVER replaced during streaming,
 * eliminating flicker, preserving text selection & code-block scroll, and giving silky Antigravity reveal.
 */
export function patchStreamingMarkdown(host: HTMLElement, source: string, streaming: boolean): void {
  const blocks = parseMarkdownBlocks(source);

  if (blocks.length === 0) {
    const emptySig = streaming ? "__stream_empty__" : "__empty__";
    if (host.dataset.mdSig !== emptySig) {
      host.dataset.mdSig = emptySig;
      host.innerHTML = "";
    }
    return;
  }

  host.dataset.mdSig = "";
  const existing = Array.from(host.children) as HTMLElement[];

  for (let idx = 0; idx < blocks.length; idx++) {
    const blk = blocks[idx];
    const isLastStreaming = streaming && idx === blocks.length - 1;
    const sig = `${isLastStreaming ? "S:" : "F:"}${blk.raw}`;
    let slot = existing[idx];
    if (!slot) {
      slot = document.createElement("div");
      slot.className = "ag-md-block";
      host.appendChild(slot);
    }
    if (slot.dataset.blkSig !== sig) {
      slot.dataset.blkSig = sig;
      slot.innerHTML = blk.render(isLastStreaming);
    }
  }

  // Remove any trailing stale blocks if source shrank
  while (host.children.length > blocks.length) {
    host.lastElementChild?.remove();
  }
}

/** Render unified diff text with dual line numbers and native Antigravity subtle red/green tints. */
export function renderUnifiedDiff(diffText: string): string {
  if (!diffText || !diffText.trim()) {
    return `<div class="ag-diff-empty">No diff content available.</div>`;
  }
  const lines = diffText.replace(/\r\n/g, "\n").split("\n");
  let oldLine = 0;
  let newLine = 0;
  const rows: string[] = [];

  for (const line of lines) {
    if (line.startsWith("diff --git") || line.startsWith("index ") || line.startsWith("--- ") || line.startsWith("+++ ")) {
      rows.push(
        `<div class="ag-diff-row ag-diff-meta"><span class="ag-diff-ln"></span><span class="ag-diff-ln"></span><span class="ag-diff-code">${escapeHtml(line)}</span></div>`
      );
      continue;
    }
    const hunk = line.match(/^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@(.*)$/);
    if (hunk) {
      oldLine = Number(hunk[1]);
      newLine = Number(hunk[2]);
      rows.push(
        `<div class="ag-diff-row ag-diff-hunk"><span class="ag-diff-ln">…</span><span class="ag-diff-ln">…</span><span class="ag-diff-code">${escapeHtml(line)}</span></div>`
      );
      continue;
    }
    if (line.startsWith("+")) {
      const ln = newLine > 0 ? String(newLine++) : "";
      rows.push(
        `<div class="ag-diff-row ag-diff-add"><span class="ag-diff-ln"></span><span class="ag-diff-ln">${ln}</span><span class="ag-diff-code">${escapeHtml(line)}</span></div>`
      );
      continue;
    }
    if (line.startsWith("-")) {
      const ln = oldLine > 0 ? String(oldLine++) : "";
      rows.push(
        `<div class="ag-diff-row ag-diff-del"><span class="ag-diff-ln">${ln}</span><span class="ag-diff-ln"></span><span class="ag-diff-code">${escapeHtml(line)}</span></div>`
      );
      continue;
    }
    if (line === "" && rows.length === lines.length - 1) {
      continue;
    }
    const oStr = oldLine > 0 ? String(oldLine++) : "";
    const nStr = newLine > 0 ? String(newLine++) : "";
    rows.push(
      `<div class="ag-diff-row ag-diff-ctx"><span class="ag-diff-ln">${oStr}</span><span class="ag-diff-ln">${nStr}</span><span class="ag-diff-code">${escapeHtml(line)}</span></div>`
    );
  }

  return `<div class="ag-diff-view">${rows.join("")}</div>`;
}

/**
 * Syntax-highlight a shell/PowerShell command line matching native Antigravity 2.0's
 * command card (amber flags like -Force/-Depth, purple numbers, muted pipes/operators,
 * green quoted strings, crisp ink for commands & arguments).
 */
export function highlightShellCommand(cmd: string): string {
  const tokenRe =
    /("(?:\\.|[^"\\])*"|'(?:''|[^'])*'|\$[A-Za-z_][A-Za-z0-9_:]*|\|\||&&|[|;<>]|(?:^|(?<=\s))--?[A-Za-z][A-Za-z0-9_-]*|\b\d+(?:\.\d+)?\b)/g;

  let out = "";
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = tokenRe.exec(cmd)) !== null) {
    if (m.index > last) {
      out += escapeHtml(cmd.slice(last, m.index));
    }
    const tok = m[0];
    let cls = "";
    if (tok.startsWith('"') || tok.startsWith("'")) {
      cls = "ag-sh-str";
    } else if (tok.startsWith("$")) {
      cls = "ag-sh-var";
    } else if (tok === "|" || tok === "||" || tok === "&&" || tok === ";" || tok === ">" || tok === "<") {
      cls = "ag-sh-op";
    } else if (tok.startsWith("-")) {
      cls = "ag-sh-flag";
    } else if (/^\d/.test(tok)) {
      cls = "ag-sh-num";
    }
    out += cls ? `<span class="${cls}">${escapeHtml(tok)}</span>` : escapeHtml(tok);
    last = m.index + tok.length;
  }
  if (last < cmd.length) {
    out += escapeHtml(cmd.slice(last));
  }
  return out;
}
