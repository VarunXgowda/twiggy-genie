import assert from "node:assert/strict";
import test from "node:test";

import {
  findOrphanTrailingUserMessage,
  isCartItemBusy,
  isPreviewButtonLoading,
} from "../lib/chat-utils.ts";
import {
  CHECKOUT_PREVIEW_PROMPT,
  consumeInitialSessionMessage,
  stashCheckoutPreviewIntent,
  stashInitialSessionMessage,
} from "../lib/pending-message.ts";
import { parseInlineMarkdown, parseSafeMarkdown } from "../lib/safe-markdown.ts";

test("parseInlineMarkdown handles bold, italic, and inline code cleanly", () => {
  const tokens = parseInlineMarkdown(
    "Try **Rogan Josh** or *Butter Chicken* (`D0011`) tonight.",
  );
  assert.deepEqual(tokens, [
    { type: "text", value: "Try " },
    { type: "strong", value: "Rogan Josh" },
    { type: "text", value: " or " },
    { type: "em", value: "Butter Chicken" },
    { type: "text", value: " (" },
    { type: "code", value: "D0011" },
    { type: "text", value: ") tonight." },
  ]);
});

test("parseSafeMarkdown parses unordered and ordered lists and paragraphs", () => {
  const blocks = parseSafeMarkdown(
    "Here are options:\n\n1. **Idli Sambar** – ₹343\n2. **Dosa** – ₹180\n\n- Veg\n- Peanut-free",
  );
  assert.equal(blocks.length, 3);
  assert.equal(blocks[0].type, "paragraph");
  assert.equal(blocks[1].type, "ol");
  assert.equal(blocks[1].items.length, 2);
  assert.deepEqual(blocks[1].items[0][0], { type: "strong", value: "Idli Sambar" });
  assert.equal(blocks[2].type, "ul");
  assert.equal(blocks[2].items.length, 2);
});

test("parseSafeMarkdown treats raw HTML, javascript links, and remote images as plain text", () => {
  const payload =
    '<script>alert(1)</script> [click](javascript:alert(2)) ![x](https://evil.example/a.png)';
  const blocks = parseSafeMarkdown(payload);
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, "paragraph");
  assert.deepEqual(blocks[0].lines[0], [{ type: "text", value: payload }]);
});

test("findOrphanTrailingUserMessage detects unanswered user turn only when complete", () => {
  assert.equal(findOrphanTrailingUserMessage([]), null);
  assert.equal(
    findOrphanTrailingUserMessage([
      { id: "1", role: "user", text: "hi", status: "complete" },
      { id: "2", role: "assistant", text: "hello", status: "complete" },
    ]),
    null,
  );
  assert.equal(
    findOrphanTrailingUserMessage([
      { id: "1", role: "user", text: "Show butter chicken", status: "complete" },
      { id: "2", role: "assistant", text: "", status: "streaming" },
    ]),
    null,
  );
  const orphan = findOrphanTrailingUserMessage([
    { id: "1", role: "user", text: "Show me butter chicken under 350", status: "complete" },
  ]);
  assert.ok(orphan);
  assert.equal(orphan.text, "Show me butter chicken under 350");
});

test("isCartItemBusy scopes lock to single item unless whole-cart operation", () => {
  assert.equal(isCartItemBusy(false, null, "D0011"), false);
  assert.equal(isCartItemBusy(true, "D0011", "D0011"), true);
  assert.equal(isCartItemBusy(true, "D0011", "D0012"), false);
  assert.equal(isCartItemBusy(true, null, "D0011"), true);
  assert.equal(isCartItemBusy(true, null, "D0012"), true);
});

test("isPreviewButtonLoading stops spinning behind an open preview modal", () => {
  assert.equal(isPreviewButtonLoading("loading", false), true);
  assert.equal(isPreviewButtonLoading("loading", true), false);
  assert.equal(isPreviewButtonLoading("valid", false), false);
  assert.equal(isPreviewButtonLoading("idle", false), false);
});

test("stashCheckoutPreviewIntent is one-shot and does not auto-place orders", () => {
  stashCheckoutPreviewIntent("sess-checkout-1");
  const consumed = consumeInitialSessionMessage("sess-checkout-1");
  assert.equal(consumed, CHECKOUT_PREVIEW_PROMPT);
  assert.match(consumed, /Do NOT place the order/i);
  assert.equal(consumeInitialSessionMessage("sess-checkout-1"), null);

  stashInitialSessionMessage("sess-custom-1", "hi");
  assert.equal(consumeInitialSessionMessage("sess-custom-1"), "hi");
  assert.equal(consumeInitialSessionMessage("sess-custom-1"), null);
});
