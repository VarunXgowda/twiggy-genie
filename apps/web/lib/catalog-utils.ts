/**
 * Pure R1 helpers for catalog filtering, restaurant-ID validation, excluded-count
 * summaries, and effective order-aware chat header status labels.
 * Kept framework-free so Node unit tests can import them directly.
 */

const RESTAURANT_ID_RE = /^R\d{3}$/;

export function isValidRestaurantId(value: string | null | undefined): value is string {
  return Boolean(value && RESTAURANT_ID_RE.test(value));
}

export interface ExcludedCountsLike {
  diet?: number;
  allergen?: number;
  price?: number;
  eta?: number;
  spice?: number;
  veg_only?: number;
  query?: number;
}

export function formatExcludedCounts(counts: ExcludedCountsLike | null | undefined): string {
  if (!counts) return "";
  const parts: string[] = [];
  if (counts.diet && counts.diet > 0) parts.push(`${counts.diet} diet`);
  if (counts.allergen && counts.allergen > 0) parts.push(`${counts.allergen} allergen`);
  if (counts.price && counts.price > 0) parts.push(`${counts.price} price`);
  if (counts.eta && counts.eta > 0) parts.push(`${counts.eta} ETA`);
  if (counts.spice && counts.spice > 0) parts.push(`${counts.spice} spice`);
  if (counts.veg_only && counts.veg_only > 0) parts.push(`${counts.veg_only} veg-only`);
  if (counts.query && counts.query > 0) parts.push(`${counts.query} search`);
  return parts.join(" · ");
}

/**
 * Synchronize the displayed chat session header status badge with the live
 * authoritative order state when a tracked order exists for this session.
 */
export function getEffectiveSessionStatus(
  sessionConsentState: string,
  trackedOrderStatus?: string | null,
): string {
  if (trackedOrderStatus && trackedOrderStatus.trim()) {
    return trackedOrderStatus.trim();
  }
  return sessionConsentState;
}
