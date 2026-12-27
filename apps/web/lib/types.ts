/**
 * Exact TypeScript DTOs mirroring the FastAPI backend Pydantic schemas.
 * Do not invent fields or endpoints here.
 */

export const DIET_VALUES = ["veg", "jain", "eggetarian", "nonveg"] as const;
export type DietValue = (typeof DIET_VALUES)[number];

export const CITY_VALUES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
] as const;
export type CityValue = (typeof CITY_VALUES)[number];

export const CANONICAL_ALLERGENS = [
  "dairy",
  "egg",
  "gluten",
  "peanut",
  "shellfish",
  "soy",
  "tree_nut",
] as const;

export const ORDER_STATUS_VALUES = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
  "CANCELLED",
] as const;
export type OrderStatus = (typeof ORDER_STATUS_VALUES)[number];

// ---- Error envelope (app/errors.py) ----

export interface ApiErrorDetailItem {
  loc: string[];
  msg: string;
  type: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  details: Record<string, unknown> & {
    errors?: ApiErrorDetailItem[];
  };
}

export interface ApiErrorEnvelope {
  error: ApiErrorBody;
}

// ---- Auth & Profile (app/api/schemas.py) ----

export interface UserResponse {
  id: string;
  email: string | null;
  is_eval: boolean;
  created_at: string;
}

export interface ProfileResponse {
  user_id: string;
  name: string;
  diet: string;
  allergens: string[];
  address: string;
  city: string;
  lat: number;
  lng: number;
  default_budget: number | null;
  updated_at: string;
}

export interface SignupRequest {
  email: string;
  password: string;
  name?: string;
  diet?: string;
  allergens?: string[];
  address?: string;
  city?: string;
  default_budget?: number | null;
}

export interface SignupResponse {
  user: UserResponse;
  profile: ProfileResponse;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface LoginResponse {
  token: string;
  token_type: string;
  expires_at: string;
  user: UserResponse;
}

export interface LogoutResponse {
  status: string;
}

export interface ProfilePatchRequest {
  name?: string | null;
  diet?: string | null;
  allergens?: string[] | null;
  address?: string | null;
  city?: string | null;
  default_budget?: number | null;
}

// ---- Chat (app/api/chat_schemas.py) ----

export interface CreateChatSessionRequest {
  title?: string;
}

export interface PendingPreviewSummary {
  total: number;
  expires_at: string;
  high_value: boolean;
  asked_twice: boolean;
  cart_version: number;
}

export interface ChatSessionSummaryResponse {
  id: string;
  title: string;
  consent_state: string;
  awaiting: string | null;
  turn: number;
  created_at: string;
  updated_at: string;
}

export interface ChatSessionListResponse {
  sessions: ChatSessionSummaryResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface ChatMessageItemResponse {
  id: number;
  role: string;
  content: Record<string, unknown>;
  usage: Record<string, unknown> | null;
  created_at: string;
}

export interface ChatSessionDetailResponse {
  session: ChatSessionSummaryResponse;
  constraints: Record<string, unknown>;
  pending_preview: PendingPreviewSummary | null;
  last_order_id: string | null;
  messages: ChatMessageItemResponse[];
}

export interface ToolTraceItem {
  call_id: string;
  name: string;
  ok: boolean;
  error_code: string | null;
  duration_ms: number;
  blocked_by_gate: boolean;
  repaired: boolean;
}

export interface UsageSummary {
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  total_tokens: number;
}

export interface ChatTurnResponse {
  session_id: string;
  reply: string;
  turn: number;
  consent_state: string;
  awaiting: string | null;
  stopped_reason: string;
  preview_created: boolean;
  placed_order_id: string | null;
  pending_preview: PendingPreviewSummary | null;
  tool_trace: ToolTraceItem[];
  usage: UsageSummary;
}

// ---- Commerce & Cart (app/api/commerce_schemas.py) ----

export type VegType = "veg" | "egg" | "nonveg";

export interface EtaBreakdownResponse {
  distance_km: number;
  travel_minutes: number;
  prep_minutes: number;
  eta_minutes: number;
  eta_basis: "city_centroid" | "profile_coordinates";
}

export interface RestaurantSummaryResponse {
  restaurant_id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  opens: string;
  closes: string;
  is_open: boolean;
  price_band: number;
  eta_minutes: number | null;
  eta: EtaBreakdownResponse | null;
}

export const CANONICAL_CUISINES = [
  "Biryani",
  "Chinese",
  "Desserts",
  "Healthy",
  "North Indian",
  "Seafood",
  "South Indian",
  "Street Food",
] as const;
export type CuisineValue = (typeof CANONICAL_CUISINES)[number];

export interface DishSummaryResponse {
  dish_id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  eta_minutes: number;
  eta: EtaBreakdownResponse;
  warnings: string[];
}

export interface ExcludedCountsResponse {
  diet: number;
  allergen: number;
  price: number;
  eta: number;
  spice: number;
  veg_only: number;
  query: number;
}

export interface RestaurantDiscoveryItem {
  restaurant: RestaurantSummaryResponse;
  dishes: DishSummaryResponse[];
}

export interface RestaurantDiscoveryResponse {
  city: string;
  eta_basis: "city_centroid" | "profile_coordinates";
  results: RestaurantDiscoveryItem[];
  excluded_counts: ExcludedCountsResponse;
  total_matching_restaurants: number;
}

export interface RestaurantMenuResponse {
  restaurant: RestaurantSummaryResponse;
  dishes: DishSummaryResponse[];
  hidden_unsafe_count: number;
  excluded_counts: ExcludedCountsResponse;
  total_safe_matching: number;
}

export interface DishSearchItem {
  dish: DishSummaryResponse;
  restaurant: RestaurantSummaryResponse;
}

export interface DishSearchResponse {
  city: string;
  eta_basis: "city_centroid" | "profile_coordinates";
  results: DishSearchItem[];
  excluded_counts: ExcludedCountsResponse;
  total_matches: number;
}

export interface RestaurantListParams {
  city?: string;
  query?: string;
  cuisine?: string;
  veg_only?: boolean;
  max_price?: number;
  min_rating?: number;
  max_eta_minutes?: number;
  min_spice?: number;
  extra_allergens?: string[];
  include_closed?: boolean;
  limit?: number;
}

export interface RestaurantMenuParams {
  query?: string;
  veg_only?: boolean;
  max_price?: number;
  min_spice?: number;
  max_eta_minutes?: number;
  extra_allergens?: string[];
  limit?: number;
  offset?: number;
}

export interface CartItemWriteRequest {
  dish_id: string;
  quantity?: number;
  mode?: "add" | "set";
  replace_cart?: boolean;
  exclude_allergens?: string[];
  diet?: string | null;
}

export interface CartItemResponse {
  dish_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price: number;
  quantity: number;
  line_total: number;
  prep_minutes: number;
  warnings: string[];
}

export interface CartResponse {
  cart_id: string | null;
  version: number;
  restaurant: RestaurantSummaryResponse | null;
  items: CartItemResponse[];
  subtotal: number;
  total: number;
  eta_minutes: number | null;
  eta: EtaBreakdownResponse | null;
  warnings: string[];
}

// ---- Orders (app/api/order_schemas.py) ----

export interface OrderItemResponse {
  dish_id: string;
  name: string;
  unit_price: number;
  quantity: number;
  line_total: number;
}

export interface OrderStatusEventResponse {
  status: string;
  at: string;
}

export interface OrderResponse {
  order_id: string;
  restaurant_id: string;
  status: string;
  items: OrderItemResponse[];
  total: number;
  eta_minutes: number;
  address: Record<string, unknown>;
  placed_at: string;
  history: OrderStatusEventResponse[];
}

export interface OrderListResponse {
  orders: OrderResponse[];
}

// ---- Order Preview (app/api/order_schemas.py — secret-stripped client view) ----

export interface OrderPreviewRequest {
  max_total?: number | null;
}

export type PreviewStatus =
  | "idle"
  | "loading"
  | "valid"
  | "expired"
  | "invalidated"
  | "error";

export interface SafeOrderPreviewAddress {
  address: string;
  city: string;
  eta_basis?: "city_centroid" | "profile_coordinates";
}

export interface SafeOrderPreviewItem {
  dish_id: string;
  name: string;
  unit_price: number;
  quantity: number;
  line_total: number;
}

/**
 * Security-hardened client representation of an order preview.
 * Intentionally omits raw `confirmation_id` and coordinate fields (`lat`/`lng`).
 */
export interface SafeOrderPreview {
  source: "cart" | "mcp";
  createdAtMs: number;
  expiresAt: string;
  cartVersion: number;
  restaurantName: string;
  restaurantId?: string;
  restaurantCuisine?: string;
  restaurantCity?: string;
  items: SafeOrderPreviewItem[];
  subtotal: number;
  total: number;
  etaMinutes: number | null;
  etaBasis?: "city_centroid" | "profile_coordinates";
  address: SafeOrderPreviewAddress;
  requiresHighValueConfirmation: boolean;
  askedTwice?: boolean;
  warnings: string[];
  profileUpdatedAtSnapshot?: string | null;
}
