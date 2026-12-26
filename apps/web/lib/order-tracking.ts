/**
 * Pure deterministic order lifecycle ordering, deduplication, and label helpers (G3).
 *
 * Security & correctness invariants:
 * - Never fabricates timestamps or intermediate transitions not sent by the backend.
 * - Deduplicates strictly by status within each order.
 * - Never appends `DELIVERED` or forward transitions after `CANCELLED`.
 * - Authoritative backend status controls cancellation eligibility.
 */

export const ORDER_LIFECYCLE_STEPS = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
] as const;

export type OrderLifecycleStep = (typeof ORDER_LIFECYCLE_STEPS)[number];

export const ORDER_STATUS_LABELS: Record<string, string> = {
  PLACED: "Order placed",
  ACCEPTED: "Restaurant accepted the order",
  PREPARING: "Food is being prepared",
  OUT_FOR_DELIVERY: "Order is on its way",
  DELIVERED: "Order delivered",
  CANCELLED: "Order cancelled",
};

const CANCELLABLE_SET = new Set(["PLACED", "ACCEPTED"]);
const TERMINAL_SET = new Set(["DELIVERED", "CANCELLED"]);
const STEP_RANK = new Map<string, number>(
  ORDER_LIFECYCLE_STEPS.map((step, index) => [step, index]),
);

export interface OrderHistoryEvent {
  status: string;
  at: string;
}

export function isCancellableStatus(status: string): boolean {
  return CANCELLABLE_SET.has(status);
}

export function isTerminalStatus(status: string): boolean {
  return TERMINAL_SET.has(status);
}

export function getOrderStatusLabel(status: string): string {
  return ORDER_STATUS_LABELS[status] ?? status;
}

export function getOrderStepIndex(status: string): number {
  return STEP_RANK.get(status) ?? -1;
}

/**
 * Merge incoming backend `order_status` history events with already-displayed events
 * for a single order. Preserves authoritative timestamps and backend ordering while
 * guaranteeing every status appears at most once and `CANCELLED` terminates forward steps.
 */
export function mergeOrderHistory(
  existing: readonly OrderHistoryEvent[],
  incoming: readonly OrderHistoryEvent[],
  currentStatus?: string,
): { status: string; history: OrderHistoryEvent[] } {
  const seen = new Map<string, OrderHistoryEvent>();
  let cancelled = false;

  const record = (ev: OrderHistoryEvent) => {
    if (!ev || typeof ev.status !== "string" || !ev.status) return;
    if (seen.has(ev.status)) return;
    if (ev.status === "CANCELLED") {
      cancelled = true;
      seen.set("CANCELLED", { status: "CANCELLED", at: typeof ev.at === "string" ? ev.at : "" });
      return;
    }
    if (cancelled && ev.status === "DELIVERED") {
      return;
    }
    if (STEP_RANK.has(ev.status)) {
      seen.set(ev.status, { status: ev.status, at: typeof ev.at === "string" ? ev.at : "" });
    }
  };

  for (const ev of existing) record(ev);
  for (const ev of incoming) record(ev);

  if (currentStatus === "CANCELLED" && !seen.has("CANCELLED")) {
    cancelled = true;
    seen.set("CANCELLED", { status: "CANCELLED", at: "" });
  }

  // Order forward steps canonically, and place CANCELLED at the end (never followed by DELIVERED).
  const ordered: OrderHistoryEvent[] = [];
  for (const step of ORDER_LIFECYCLE_STEPS) {
    if (cancelled && step === "DELIVERED") continue;
    const match = seen.get(step);
    if (match) ordered.push(match);
  }
  const cancelEvent = seen.get("CANCELLED");
  if (cancelEvent) {
    ordered.push(cancelEvent);
  }

  const latestStatus = cancelled
    ? "CANCELLED"
    : ordered.length > 0
      ? ordered[ordered.length - 1].status
      : (currentStatus ?? "PLACED");

  return {
    status: latestStatus,
    history: ordered,
  };
}

/**
 * Bounded exponential backoff delay for read-only order SSE reconnects.
 * Returns `null` once `maxAttempts` has been reached.
 */
export function getNextReconnectDelayMs(
  attempt: number,
  maxAttempts = 3,
  baseMs = 1000,
): number | null {
  if (attempt < 0 || attempt >= maxAttempts) {
    return null;
  }
  return baseMs * 2 ** attempt;
}
