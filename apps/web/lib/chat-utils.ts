/**
 * Pure R0 helpers for orphan-turn detection and scoped cart/preview loading states.
 * Kept framework-free so Node unit tests can import them directly.
 */

export interface MinimalChatMessage {
  id: string;
  role: string;
  text: string;
  status: string;
}

/**
 * Returns the trailing user message if the conversation ended without any assistant
 * response (e.g., interrupted turn or empty assistant row skipped during hydration).
 */
export function findOrphanTrailingUserMessage<T extends MinimalChatMessage>(
  messages: readonly T[],
): T | null {
  if (messages.length === 0) return null;
  const last = messages[messages.length - 1];
  if (last.role === "user" && last.text.trim().length > 0 && last.status === "complete") {
    return last;
  }
  return null;
}

/**
 * Scopes busy/disabled UI state to the specific dish being mutated, or to all items
 * during a whole-cart operation (`mutatingDishId === null`, such as Clear cart).
 */
export function isCartItemBusy(
  mutating: boolean,
  mutatingDishId: string | null,
  dishId: string,
): boolean {
  if (!mutating) return false;
  if (mutatingDishId === null) return true;
  return mutatingDishId === dishId;
}

/**
 * Only show the spinner on the Cart Panel's Review & Checkout button while the modal
 * is not already open displaying a preview or refreshing inside the modal.
 */
export function isPreviewButtonLoading(
  previewStatus: string,
  modalOpen: boolean,
): boolean {
  return previewStatus === "loading" && !modalOpen;
}

/**
 * Formats internal session consent state enums into concise customer-facing labels.
 */
export function formatConsentStateLabel(consentState: string): string {
  switch (consentState) {
    case "IDLE":
      return "Ready";
    case "AWAITING_CONFIRMATION":
      return "Awaiting confirm";
    case "AWAITING_HIGH_VALUE_CONFIRMATION":
      return "Confirm again";
    case "ORDER_PLACED":
    case "PLACED":
      return "Order placed";
    case "ACCEPTED":
      return "Accepted";
    case "PREPARING":
      return "Preparing";
    case "OUT_FOR_DELIVERY":
      return "On the way";
    case "DELIVERED":
      return "Delivered";
    case "CANCELLED":
      return "Cancelled";
    default:
      return consentState
        .toLowerCase()
        .replace(/_/g, " ")
        .replace(/^\w/, (ch) => ch.toUpperCase());
  }
}
