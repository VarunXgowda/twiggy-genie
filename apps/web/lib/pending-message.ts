/**
 * In-memory one-shot handoff for starting a new conversation from `/chat`
 * or handing off a cart checkout preview into Genie's session-scoped flow.
 * Keeps user text and preview prompts out of URLs and prevents duplicate sends.
 */

export const CHECKOUT_PREVIEW_PROMPT =
  "Please prepare an order preview for my cart. Do NOT place the order.";

export const REQUEST_CHECKOUT_PREVIEW_EVENT = "twiggy:request-checkout-preview";

const pendingMessages = new Map<string, string>();

export function stashInitialSessionMessage(sessionId: string, message: string): void {
  pendingMessages.set(sessionId, message);
}

export function stashCheckoutPreviewIntent(sessionId: string): void {
  pendingMessages.set(sessionId, CHECKOUT_PREVIEW_PROMPT);
}

export function consumeInitialSessionMessage(sessionId: string): string | null {
  const value = pendingMessages.get(sessionId) ?? null;
  if (value !== null) {
    pendingMessages.delete(sessionId);
  }
  return value;
}

export function notifySessionsChanged(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("twiggy:sessions-changed"));
  }
}

export function requestInSessionCheckoutPreview(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(REQUEST_CHECKOUT_PREVIEW_EVENT));
  }
}
