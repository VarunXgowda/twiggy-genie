/**
 * Pure, defensive helpers for converting allowlisted SSE tool events into
 * safe UI summaries and structured restaurant/dish card data.
 *
 * Security rules:
 * - Never extract structured facts from assistant prose.
 * - Never emit raw confirmation IDs, tokens, or unexpected fields.
 * - Unknown/missing fields are omitted gracefully.
 */

import type {
  SseDish,
  SseExcludedCounts,
  SsePreviewPayload,
  SseRestaurant,
  StructuredRestaurantGroup,
  StructuredToolCards,
} from "./sse-types";
import type { SafeOrderPreview, SafeOrderPreviewItem } from "./types";

const TOOL_LABELS: Record<string, { active: string; done: string }> = {
  search_restaurants: { active: "Searching restaurants", done: "Searched restaurants" },
  get_menu: { active: "Loading menu", done: "Loaded menu" },
  add_to_cart: { active: "Updating cart", done: "Updated cart" },
  view_cart: { active: "Checking cart", done: "Checked cart" },
  preview_order: { active: "Preparing order preview", done: "Prepared order preview" },
  place_order: { active: "Placing order", done: "Order placement request" },
  track_order: { active: "Tracking order", done: "Tracked order" },
  cancel_order: { active: "Cancelling order", done: "Cancelled order" },
};

export function getToolDisplayLabel(
  toolName: string,
  status: "running" | "completed" | "failed",
): string {
  const known = TOOL_LABELS[toolName];
  if (known) {
    return status === "running" ? known.active : known.done;
  }
  return toolName ? toolName.replace(/_/g, " ") : "Tool action";
}

export function formatToolSummary(
  toolName: string,
  status: "running" | "completed" | "failed",
  durationMs?: number,
): string {
  const label = getToolDisplayLabel(toolName, status);
  if (status === "running") {
    return `${label}…`;
  }
  const suffix = status === "completed" ? "completed" : "failed";
  if (typeof durationMs === "number" && Number.isFinite(durationMs) && durationMs >= 0) {
    return `${label} — ${suffix} in ${Math.round(durationMs)} ms`;
  }
  return `${label} — ${suffix}`;
}

function asRestaurant(value: unknown): SseRestaurant | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const r = value as Record<string, unknown>;
  const name = typeof r.name === "string" ? r.name : undefined;
  const restaurantId = typeof r.restaurant_id === "string" ? r.restaurant_id : undefined;
  if (!name && !restaurantId) return null;
  return {
    restaurant_id: restaurantId,
    name,
    city: typeof r.city === "string" ? r.city : undefined,
    cuisine: typeof r.cuisine === "string" ? r.cuisine : undefined,
    rating: typeof r.rating === "number" ? r.rating : undefined,
    price_band: typeof r.price_band === "number" ? r.price_band : undefined,
    is_open: typeof r.is_open === "boolean" ? r.is_open : undefined,
    eta_minutes: typeof r.eta_minutes === "number" ? r.eta_minutes : null,
  };
}

function asDish(value: unknown): SseDish | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const d = value as Record<string, unknown>;
  const name = typeof d.name === "string" ? d.name : undefined;
  const dishId = typeof d.dish_id === "string" ? d.dish_id : undefined;
  if (!name && !dishId) return null;
  const vegType =
    d.veg_type === "veg" || d.veg_type === "egg" || d.veg_type === "nonveg"
      ? d.veg_type
      : undefined;
  return {
    dish_id: dishId,
    name,
    restaurant_id: typeof d.restaurant_id === "string" ? d.restaurant_id : undefined,
    price: typeof d.price === "number" ? d.price : undefined,
    veg_type: vegType,
    jain_friendly: typeof d.jain_friendly === "boolean" ? d.jain_friendly : undefined,
    spice_level: typeof d.spice_level === "number" ? d.spice_level : undefined,
    allergens: Array.isArray(d.allergens)
      ? d.allergens.filter((a): a is string => typeof a === "string")
      : undefined,
    rating: typeof d.rating === "number" ? d.rating : undefined,
    eta_minutes: typeof d.eta_minutes === "number" ? d.eta_minutes : null,
  };
}

function asExcludedCounts(value: unknown): SseExcludedCounts | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const c = value as Record<string, unknown>;
  const out: SseExcludedCounts = {};
  for (const key of [
    "diet",
    "allergen",
    "price",
    "eta",
    "spice",
    "veg_only",
    "query",
  ] as const) {
    if (typeof c[key] === "number" && c[key] > 0) {
      out[key] = c[key];
    }
  }
  return Object.keys(out).length > 0 ? out : undefined;
}

/**
 * Extract structured restaurant/dish card groups strictly from allowlisted
 * `search_restaurants` or `get_menu` `tool_end.data`. Returns `null` otherwise.
 */
export function extractStructuredCards(
  toolName: string,
  data: Record<string, unknown> | undefined,
  ok: boolean,
): StructuredToolCards | null {
  if (!ok || !data) return null;

  if (toolName === "search_restaurants") {
    const rawResults = data.results;
    if (!Array.isArray(rawResults)) return null;
    const groups: StructuredRestaurantGroup[] = [];
    for (const item of rawResults) {
      if (!item || typeof item !== "object" || Array.isArray(item)) continue;
      const record = item as Record<string, unknown>;
      const restaurant = asRestaurant(record.restaurant);
      if (!restaurant) continue;
      const dishes = Array.isArray(record.dishes)
        ? record.dishes.map(asDish).filter((d): d is SseDish => d !== null)
        : [];
      groups.push({ restaurant, dishes });
    }
    if (groups.length === 0) return null;
    return {
      sourceTool: "search_restaurants",
      groups,
      excludedCounts: asExcludedCounts(data.excluded_counts),
    };
  }

  if (toolName === "get_menu") {
    const restaurant = asRestaurant(data.restaurant);
    const dishes = Array.isArray(data.dishes)
      ? data.dishes.map(asDish).filter((d): d is SseDish => d !== null)
      : [];
    if (!restaurant && dishes.length === 0) return null;
    return {
      sourceTool: "get_menu",
      groups: restaurant ? [{ restaurant, dishes }] : [],
      hiddenUnsafeCount:
        typeof data.hidden_unsafe_count === "number"
          ? data.hidden_unsafe_count
          : undefined,
    };
  }

  return null;
}

/**
 * Produce a compact, secret-free metadata object for expanded ToolTrace details.
 */
export function buildSafeToolResultMeta(
  toolName: string,
  data: Record<string, unknown> | undefined,
  ok: boolean,
): Record<string, unknown> | undefined {
  if (!data) return undefined;
  if (!ok) {
    const out: Record<string, unknown> = {};
    if (typeof data.code === "string") out.code = data.code;
    if (typeof data.message === "string") out.message = data.message;
    if (typeof data.next_step === "string") out.next_step = data.next_step;
    return Object.keys(out).length > 0 ? out : undefined;
  }

  if (toolName === "search_restaurants") {
    const count = Array.isArray(data.results) ? data.results.length : 0;
    const excluded = asExcludedCounts(data.excluded_counts);
    return excluded ? { matches: count, excluded } : { matches: count };
  }
  if (toolName === "get_menu") {
    const dishesCount = Array.isArray(data.dishes) ? data.dishes.length : 0;
    const hidden =
      typeof data.hidden_unsafe_count === "number" ? data.hidden_unsafe_count : 0;
    return { safe_dishes: dishesCount, hidden_unsafe: hidden };
  }
  if (toolName === "add_to_cart" || toolName === "view_cart") {
    const items = Array.isArray(data.items) ? data.items.length : 0;
    const meta: Record<string, unknown> = { items };
    if (typeof data.total === "number") meta.total_inr = data.total;
    if (typeof data.eta_minutes === "number") meta.eta_minutes = data.eta_minutes;
    return meta;
  }
  if (toolName === "preview_order") {
    const meta: Record<string, unknown> = {};
    if (typeof data.requires_high_value_confirmation === "boolean") {
      meta.high_value_check = data.requires_high_value_confirmation;
    }
    if (typeof data.expires_at === "string") meta.expires_at = data.expires_at;
    return Object.keys(meta).length > 0 ? meta : undefined;
  }
  if (toolName === "track_order" || toolName === "place_order" || toolName === "cancel_order") {
    const meta: Record<string, unknown> = {};
    if (typeof data.status === "string") meta.status = data.status;
    if (typeof data.total === "number") meta.total_inr = data.total;
    if (typeof data.eta_minutes === "number") meta.eta_minutes = data.eta_minutes;
    return Object.keys(meta).length > 0 ? meta : undefined;
  }
  return undefined;
}

/**
 * Convert allowlisted SSE `preview_order` `tool_end.data` (+ optional `event: preview` metadata)
 * into a safe, secret-free `SafeOrderPreview`. Never reads prose or `confirmation_id`.
 */
export function buildSafePreviewFromSse(
  toolEndData: Record<string, unknown> | undefined,
  previewEvent?: SsePreviewPayload | null,
  profileUpdatedAtSnapshot?: string | null,
): SafeOrderPreview | null {
  if (!toolEndData) return null;
  const cartRaw =
    toolEndData.cart && typeof toolEndData.cart === "object" && !Array.isArray(toolEndData.cart)
      ? (toolEndData.cart as Record<string, unknown>)
      : null;
  const addressRaw =
    toolEndData.address &&
    typeof toolEndData.address === "object" &&
    !Array.isArray(toolEndData.address)
      ? (toolEndData.address as Record<string, unknown>)
      : null;
  const restRaw =
    cartRaw?.restaurant &&
    typeof cartRaw.restaurant === "object" &&
    !Array.isArray(cartRaw.restaurant)
      ? (cartRaw.restaurant as Record<string, unknown>)
      : null;

  const expiresAt =
    typeof previewEvent?.expires_at === "string"
      ? previewEvent.expires_at
      : typeof toolEndData.expires_at === "string"
        ? toolEndData.expires_at
        : "";
  if (!expiresAt) return null;

  const items: SafeOrderPreviewItem[] = [];
  if (Array.isArray(cartRaw?.items)) {
    for (const rawItem of cartRaw.items) {
      if (!rawItem || typeof rawItem !== "object" || Array.isArray(rawItem)) continue;
      const itemRec = rawItem as Record<string, unknown>;
      const dish = asDish(itemRec.dish);
      const quantity = typeof itemRec.quantity === "number" ? itemRec.quantity : 0;
      const lineTotal = typeof itemRec.line_total === "number" ? itemRec.line_total : 0;
      if (!dish || quantity <= 0) continue;
      items.push({
        dish_id: dish.dish_id ?? "",
        name: dish.name ?? dish.dish_id ?? "Dish",
        unit_price: typeof dish.price === "number" ? dish.price : 0,
        quantity,
        line_total: lineTotal,
      });
    }
  }

  const cartTotal = typeof cartRaw?.total === "number" ? cartRaw.total : 0;
  const total =
    typeof previewEvent?.total === "number" ? previewEvent.total : cartTotal;
  const cartVersion =
    typeof previewEvent?.cart_version === "number"
      ? previewEvent.cart_version
      : typeof cartRaw?.version === "number"
        ? cartRaw.version
        : 0;
  const etaBasisRaw = addressRaw?.eta_basis;
  const etaBasis =
    etaBasisRaw === "city_centroid" || etaBasisRaw === "profile_coordinates"
      ? etaBasisRaw
      : undefined;

  return {
    source: "mcp",
    createdAtMs: Date.now(),
    expiresAt,
    cartVersion,
    restaurantName:
      typeof restRaw?.name === "string" ? restRaw.name : "Restaurant",
    restaurantId:
      typeof restRaw?.restaurant_id === "string" ? restRaw.restaurant_id : undefined,
    restaurantCuisine:
      typeof restRaw?.cuisine === "string" ? restRaw.cuisine : undefined,
    restaurantCity:
      typeof restRaw?.city === "string" ? restRaw.city : undefined,
    items,
    subtotal: cartTotal,
    total,
    etaMinutes:
      typeof cartRaw?.eta_minutes === "number" ? cartRaw.eta_minutes : null,
    etaBasis,
    address: {
      address: typeof addressRaw?.address === "string" ? addressRaw.address : "",
      city: typeof addressRaw?.city === "string" ? addressRaw.city : "",
      eta_basis: etaBasis,
    },
    requiresHighValueConfirmation: Boolean(
      previewEvent?.high_value ?? toolEndData.requires_high_value_confirmation,
    ),
    askedTwice:
      typeof previewEvent?.asked_twice === "boolean"
        ? previewEvent.asked_twice
        : undefined,
    warnings: Array.isArray(cartRaw?.warnings)
      ? cartRaw.warnings.filter((w): w is string => typeof w === "string")
      : [],
    profileUpdatedAtSnapshot: profileUpdatedAtSnapshot ?? null,
  };
}
