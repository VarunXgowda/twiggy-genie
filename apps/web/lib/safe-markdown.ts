/**
 * Pure, XSS-safe Markdown block/inline parser for assistant chat replies.
 *
 * Security invariants:
 * - Never outputs raw HTML or uses `dangerouslySetInnerHTML`.
 * - Never creates `<a>` or `<img>` elements from untrusted text, eliminating
 *   `javascript:` link injection and remote image tracking pixels.
 * - Preserves unclosed markers as literal text.
 */

export type InlineToken =
  | { type: "text"; value: string }
  | { type: "strong"; value: string }
  | { type: "em"; value: string }
  | { type: "code"; value: string };

export type MarkdownBlock =
  | { type: "paragraph"; lines: InlineToken[][] }
  | { type: "ul"; items: InlineToken[][] }
  | { type: "ol"; items: InlineToken[][] };

const INLINE_PATTERN = /(`[^`\n]+`|\*\*[^*\n]+?\*\*|\*[^*\n]+?\*)/g;

export function parseInlineMarkdown(input: string): InlineToken[] {
  if (!input) return [];
  const tokens: InlineToken[] = [];
  let lastIndex = 0;

  for (const match of input.matchAll(INLINE_PATTERN)) {
    const start = match.index ?? 0;
    if (start > lastIndex) {
      tokens.push({ type: "text", value: input.slice(lastIndex, start) });
    }
    const raw = match[0];
    if (raw.startsWith("`") && raw.endsWith("`") && raw.length >= 3) {
      tokens.push({ type: "code", value: raw.slice(1, -1) });
    } else if (raw.startsWith("**") && raw.endsWith("**") && raw.length >= 5) {
      tokens.push({ type: "strong", value: raw.slice(2, -2) });
    } else if (raw.startsWith("*") && raw.endsWith("*") && raw.length >= 3) {
      tokens.push({ type: "em", value: raw.slice(1, -1) });
    } else {
      tokens.push({ type: "text", value: raw });
    }
    lastIndex = start + raw.length;
  }

  if (lastIndex < input.length) {
    tokens.push({ type: "text", value: input.slice(lastIndex) });
  }
  return tokens;
}

const UNORDERED_ITEM_RE = /^\s*[-*]\s+(.+)$/;
const ORDERED_ITEM_RE = /^\s*\d+\.\s+(.+)$/;

export function parseSafeMarkdown(text: string): MarkdownBlock[] {
  const normalized = text.replace(/\r\n/g, "\n");
  if (!normalized.trim()) return [];

  const lines = normalized.split("\n");
  const blocks: MarkdownBlock[] = [];
  let paragraphLines: string[] = [];
  let ulItems: string[] = [];
  let olItems: string[] = [];

  const flushParagraph = () => {
    if (paragraphLines.length === 0) return;
    blocks.push({
      type: "paragraph",
      lines: paragraphLines.map((line) => parseInlineMarkdown(line)),
    });
    paragraphLines = [];
  };

  const flushUl = () => {
    if (ulItems.length === 0) return;
    blocks.push({
      type: "ul",
      items: ulItems.map((item) => parseInlineMarkdown(item)),
    });
    ulItems = [];
  };

  const flushOl = () => {
    if (olItems.length === 0) return;
    blocks.push({
      type: "ol",
      items: olItems.map((item) => parseInlineMarkdown(item)),
    });
    olItems = [];
  };

  const flushAll = () => {
    flushParagraph();
    flushUl();
    flushOl();
  };

  for (const line of lines) {
    if (!line.trim()) {
      flushAll();
      continue;
    }

    const ulMatch = UNORDERED_ITEM_RE.exec(line);
    if (ulMatch) {
      flushParagraph();
      flushOl();
      ulItems.push(ulMatch[1]);
      continue;
    }

    const olMatch = ORDERED_ITEM_RE.exec(line);
    if (olMatch) {
      flushParagraph();
      flushUl();
      olItems.push(olMatch[1]);
      continue;
    }

    flushUl();
    flushOl();
    paragraphLines.push(line);
  }

  flushAll();
  return blocks;
}
