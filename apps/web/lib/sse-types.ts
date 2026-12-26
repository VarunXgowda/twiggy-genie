/**
 * Strict TypeScript types mirroring the backend Phase 8 Step 2A SSE allowlists
 * in `apps/api/app/agent/sse.py`. Never include confirmation_id or secret fields.
 */

import type { VegType } from "./types";

export interface SseDish {
  dish_id?: string;
  name?: string;
  restaurant_id?: string;
  price?: number;
  veg_type?: VegType;
  jain_friendly?: boolean;
  spice_level?: number;
  allergens?: string[];
  rating?: number;
  eta_minutes?: number | null;
}

export interface SseRestaurant {
  restaurant_id?: string;
  name?: string;
  city?: string;
  cuisine?: string;
  rating?: number;
  price_band?: number;
  is_open?: boolean;
  eta_minutes?: number | null;
}

export interface SseExcludedCounts {
  diet?: number;
  allergen?: number;
  price?: number;
  eta?: number;
  spice?: number;
  veg_only?: number;
  query?: number;
}

export interface SseSearchResultItem {
  restaurant?: SseRestaurant | null;
  dishes?: SseDish[];
}

export interface SseSearchRestaurantsData {
  results?: SseSearchResultItem[];
  excluded_counts?: SseExcludedCounts;
}

export interface SseGetMenuData {
  restaurant?: SseRestaurant | null;
  dishes?: SseDish[];
  hidden_unsafe_count?: number;
}

export interface SseToolErrorData {
  code?: string;
  message?: string;
  next_step?: string;
}

export interface SseUsage {
  input_tokens?: number;
  output_tokens?: number;
  cached_tokens?: number;
  total_tokens?: number;
}

export interface SseTokenPayload {
  text?: string;
}

export interface SseToolStartPayload {
  id?: string;
  name?: string;
  args?: Record<string, unknown>;
}

export interface SseToolEndPayload {
  id?: string;
  ok?: boolean;
  ms?: number;
  error_code?: string;
  data?: Record<string, unknown>;
}

export interface SsePreviewPayload {
  total?: number;
  expires_at?: string;
  high_value?: boolean;
  asked_twice?: boolean;
  cart_version?: number;
}

export interface SseErrorPayload {
  code?: string;
  message?: string;
}

export interface SseDonePayload {
  usage?: SseUsage;
  consent_state?: string;
  awaiting?: string | null;
  stopped_reason?: string;
  placed_order_id?: string | null;
}

export type ChatStreamEvent =
  | { type: "heartbeat" }
  | { type: "token"; data: SseTokenPayload }
  | { type: "tool_start"; data: SseToolStartPayload }
  | { type: "tool_end"; data: SseToolEndPayload }
  | { type: "preview"; data: SsePreviewPayload }
  | { type: "error"; data: SseErrorPayload }
  | { type: "done"; data: SseDonePayload };

export interface LiveToolTraceEntry {
  id: string;
  name: string;
  status: "running" | "completed" | "failed";
  durationMs?: number;
  errorCode?: string;
  summary: string;
  safeArgs?: Record<string, unknown>;
  safeResultMeta?: Record<string, unknown>;
}

export interface StructuredRestaurantGroup {
  restaurant: SseRestaurant;
  dishes: SseDish[];
}

export interface StructuredToolCards {
  sourceTool: "search_restaurants" | "get_menu";
  groups: StructuredRestaurantGroup[];
  excludedCounts?: SseExcludedCounts;
  hiddenUnsafeCount?: number;
}

export interface ChatUiMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  createdAt: string;
  status: "complete" | "streaming" | "error";
  toolTraces: LiveToolTraceEntry[];
  structuredCards: StructuredToolCards[];
  errorCode?: string;
  stoppedReason?: string;
}
