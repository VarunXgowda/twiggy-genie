/**
 * In-memory one-shot handoff for starting a new conversation from `/chat`.
 * Keeps user text out of URLs and prevents duplicate session creation.
 */

const pendingMessages = new Map<string, string>();

export function stashInitialSessionMessage(sessionId: string, message: string): void {
  pendingMessages.set(sessionId, message);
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
