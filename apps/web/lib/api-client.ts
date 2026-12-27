import { publicConfig } from "./config";
import { getStoredToken } from "./token-store";
import type {
  ApiErrorDetailItem,
  ApiErrorEnvelope,
  CartItemWriteRequest,
  CartResponse,
  ChatSessionDetailResponse,
  ChatSessionListResponse,
  ChatSessionSummaryResponse,
  ChatTurnResponse,
  CreateChatSessionRequest,
  DishSearchResponse,
  LoginRequest,
  LoginResponse,
  LogoutResponse,
  OrderListResponse,
  OrderPreviewRequest,
  OrderResponse,
  ProfilePatchRequest,
  ProfileResponse,
  RestaurantDiscoveryResponse,
  RestaurantListParams,
  RestaurantMenuParams,
  RestaurantMenuResponse,
  RestaurantSummaryResponse,
  SafeOrderPreview,
  SignupRequest,
  SignupResponse,
} from "./types";

export type UnauthorizedHandler = () => void;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly fieldErrors: ApiErrorDetailItem[];

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    fieldErrors?: ApiErrorDetailItem[];
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? {};
    this.fieldErrors = params.fieldErrors ?? [];
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isNotFound(): boolean {
    return this.status === 404;
  }

  get isConflict(): boolean {
    return this.status === 409;
  }

  get isValidationError(): boolean {
    return this.status === 422;
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  auth?: boolean;
  token?: string | null;
  notifyUnauthorized?: boolean;
  signal?: AbortSignal;
}

export interface ApiClientConfig {
  baseUrl?: string;
  getToken?: () => string | null;
  onUnauthorized?: UnauthorizedHandler;
}

function normalizeBaseUrl(raw: string): string {
  return raw.replace(/\/+$/, "");
}

function isErrorEnvelope(value: unknown): value is ApiErrorEnvelope {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  const err = candidate.error;
  return (
    typeof err === "object" &&
    err !== null &&
    typeof (err as Record<string, unknown>).code === "string" &&
    typeof (err as Record<string, unknown>).message === "string"
  );
}

function defaultMessageForStatus(status: number): string {
  switch (status) {
    case 401:
      return "Your session has expired. Please sign in again.";
    case 404:
      return "The requested resource could not be found.";
    case 409:
      return "This action conflicts with the current state.";
    case 422:
      return "Please check your input and try again.";
    default:
      return "Something went wrong while communicating with the server.";
  }
}

function defaultCodeForStatus(status: number): string {
  switch (status) {
    case 401:
      return "UNAUTHENTICATED";
    case 404:
      return "NOT_FOUND";
    case 409:
      return "CONFLICT";
    case 422:
      return "VALIDATION_ERROR";
    default:
      return `HTTP_${status}`;
  }
}

export class TwiggyApiClient {
  private readonly baseUrl: string;
  private readonly getTokenFn: () => string | null;
  private onUnauthorizedFn: UnauthorizedHandler | null;

  constructor(config: ApiClientConfig = {}) {
    this.baseUrl = normalizeBaseUrl(config.baseUrl ?? publicConfig.apiUrl);
    this.getTokenFn = config.getToken ?? getStoredToken;
    this.onUnauthorizedFn = config.onUnauthorized ?? null;
  }

  setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
    this.onUnauthorizedFn = handler;
  }

  private async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const {
      method = "GET",
      body,
      auth = true,
      token: explicitToken,
      notifyUnauthorized = true,
      signal,
    } = options;

    const headers: Record<string, string> = {
      Accept: "application/json",
    };

    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }

    if (auth) {
      const token = explicitToken !== undefined ? explicitToken : this.getTokenFn();
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
    }

    let response: Response;
    try {
      response = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        cache: "no-store",
        signal,
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        throw error;
      }
      throw new ApiError({
        status: 0,
        code: "NETWORK_ERROR",
        message: "Could not reach the Twiggy Genie server. Please check your connection.",
      });
    }

    const contentType = response.headers.get("content-type") ?? "";
    const isJson = contentType.includes("application/json");
    let parsed: unknown = null;
    if (isJson) {
      try {
        parsed = await response.json();
      } catch {
        parsed = null;
      }
    }

    if (!response.ok) {
      let code = defaultCodeForStatus(response.status);
      let message = defaultMessageForStatus(response.status);
      let details: Record<string, unknown> = {};
      let fieldErrors: ApiErrorDetailItem[] = [];

      if (isErrorEnvelope(parsed)) {
        code = parsed.error.code;
        message = parsed.error.message;
        details = parsed.error.details ?? {};
        if (Array.isArray(parsed.error.details?.errors)) {
          fieldErrors = parsed.error.details.errors;
        }
      }

      if (response.status === 401 && auth && notifyUnauthorized && this.onUnauthorizedFn) {
        this.onUnauthorizedFn();
      }

      throw new ApiError({
        status: response.status,
        code,
        message,
        details,
        fieldErrors,
      });
    }

    return parsed as T;
  }

  // ---- Authentication ----

  signup(payload: SignupRequest): Promise<SignupResponse> {
    return this.request<SignupResponse>("/api/auth/signup", {
      method: "POST",
      body: payload,
      auth: false,
      notifyUnauthorized: false,
    });
  }

  login(payload: LoginRequest): Promise<LoginResponse> {
    return this.request<LoginResponse>("/api/auth/login", {
      method: "POST",
      body: payload,
      auth: false,
      notifyUnauthorized: false,
    });
  }

  logout(token?: string | null): Promise<LogoutResponse> {
    return this.request<LogoutResponse>("/api/auth/logout", {
      method: "POST",
      auth: true,
      token,
      notifyUnauthorized: false,
    });
  }

  // ---- Profile ----

  getProfile(options?: { token?: string | null; notifyUnauthorized?: boolean; signal?: AbortSignal }): Promise<ProfileResponse> {
    return this.request<ProfileResponse>("/api/profile", {
      method: "GET",
      auth: true,
      token: options?.token,
      notifyUnauthorized: options?.notifyUnauthorized ?? true,
      signal: options?.signal,
    });
  }

  patchProfile(payload: ProfilePatchRequest): Promise<ProfileResponse> {
    return this.request<ProfileResponse>("/api/profile", {
      method: "PATCH",
      body: payload,
      auth: true,
    });
  }

  // ---- Chat Sessions ----

  createChatSession(payload: CreateChatSessionRequest = {}): Promise<ChatSessionSummaryResponse> {
    return this.request<ChatSessionSummaryResponse>("/api/chat/sessions", {
      method: "POST",
      body: payload,
      auth: true,
    });
  }

  listChatSessions(params?: { limit?: number; offset?: number; signal?: AbortSignal }): Promise<ChatSessionListResponse> {
    const search = new URLSearchParams();
    if (params?.limit !== undefined) search.set("limit", String(params.limit));
    if (params?.offset !== undefined) search.set("offset", String(params.offset));
    const qs = search.toString();
    return this.request<ChatSessionListResponse>(`/api/chat/sessions${qs ? `?${qs}` : ""}`, {
      method: "GET",
      auth: true,
      signal: params?.signal,
    });
  }

  getChatSession(sessionId: string, params?: { historyLimit?: number; signal?: AbortSignal }): Promise<ChatSessionDetailResponse> {
    const search = new URLSearchParams();
    if (params?.historyLimit !== undefined) {
      search.set("history_limit", String(params.historyLimit));
    }
    const qs = search.toString();
    return this.request<ChatSessionDetailResponse>(
      `/api/chat/sessions/${encodeURIComponent(sessionId)}${qs ? `?${qs}` : ""}`,
      {
        method: "GET",
        auth: true,
        signal: params?.signal,
      },
    );
  }

  /**
   * Confirm the server-stored pending preview for a chat session.
   * Security invariant: sends an empty body `{}` — never transmits any raw `confirmation_id`.
   * Backend enforces consent state, expiry, cart version, high-value step, and idempotency.
   */
  confirmChatSessionOrder(sessionId: string): Promise<ChatTurnResponse> {
    return this.request<ChatTurnResponse>(
      `/api/chat/sessions/${encodeURIComponent(sessionId)}/confirm`,
      {
        method: "POST",
        body: {},
        auth: true,
      },
    );
  }

  // ---- Orders ----

  listOrders(params?: { limit?: number; signal?: AbortSignal }): Promise<OrderListResponse> {
    const search = new URLSearchParams();
    if (params?.limit !== undefined) search.set("limit", String(params.limit));
    const qs = search.toString();
    return this.request<OrderListResponse>(`/api/orders${qs ? `?${qs}` : ""}`, {
      method: "GET",
      auth: true,
      signal: params?.signal,
    });
  }

  getOrder(orderId: string, signal?: AbortSignal): Promise<OrderResponse> {
    return this.request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}`, {
      method: "GET",
      auth: true,
      signal,
    });
  }

  /**
   * Request a server-frozen order preview via POST /api/orders/preview.
   * Security invariant: immediately discards raw `confirmation_id` and `lat`/`lng`
   * before returning so they never enter React state, storage, DOM, or logs.
   */
  async previewOrder(
    payload: OrderPreviewRequest = {},
    options?: { profileUpdatedAt?: string | null },
  ): Promise<SafeOrderPreview> {
    const body: OrderPreviewRequest =
      payload.max_total !== undefined && payload.max_total !== null
        ? { max_total: payload.max_total }
        : {};
    const raw = await this.request<Record<string, unknown>>("/api/orders/preview", {
      method: "POST",
      body,
      auth: true,
    });

    const cart = (raw.cart ?? {}) as CartResponse;
    const rawAddress = (raw.address ?? {}) as Record<string, unknown>;
    const etaBasisRaw = rawAddress.eta_basis;
    const etaBasis =
      etaBasisRaw === "city_centroid" || etaBasisRaw === "profile_coordinates"
        ? etaBasisRaw
        : cart.eta?.eta_basis;

    return {
      source: "cart",
      createdAtMs: Date.now(),
      expiresAt: typeof raw.expires_at === "string" ? raw.expires_at : "",
      cartVersion: typeof cart.version === "number" ? cart.version : 0,
      restaurantName: cart.restaurant?.name ?? "Restaurant",
      restaurantId: cart.restaurant?.restaurant_id,
      restaurantCuisine: cart.restaurant?.cuisine,
      restaurantCity: cart.restaurant?.city,
      items: Array.isArray(cart.items)
        ? cart.items.map((item) => ({
            dish_id: item.dish_id,
            name: item.name,
            unit_price: item.unit_price,
            quantity: item.quantity,
            line_total: item.line_total,
          }))
        : [],
      subtotal: typeof cart.subtotal === "number" ? cart.subtotal : 0,
      total:
        typeof raw.total === "number"
          ? raw.total
          : typeof cart.total === "number"
            ? cart.total
            : 0,
      etaMinutes:
        typeof raw.eta_minutes === "number"
          ? raw.eta_minutes
          : (cart.eta_minutes ?? null),
      etaBasis,
      address: {
        address: typeof rawAddress.address === "string" ? rawAddress.address : "",
        city: typeof rawAddress.city === "string" ? rawAddress.city : "",
        eta_basis: etaBasis,
      },
      requiresHighValueConfirmation: Boolean(raw.requires_high_value_confirmation),
      warnings: Array.isArray(raw.warnings)
        ? raw.warnings.filter((w): w is string => typeof w === "string")
        : Array.isArray(cart.warnings)
          ? cart.warnings.filter((w): w is string => typeof w === "string")
          : [],
      profileUpdatedAtSnapshot: options?.profileUpdatedAt ?? null,
    };
  }

  // ---- Catalog (Discovery & Menus) ----

  listRestaurants(
    params: RestaurantListParams = {},
    signal?: AbortSignal,
  ): Promise<RestaurantDiscoveryResponse> {
    const search = new URLSearchParams();
    if (params.city) search.set("city", params.city);
    if (params.query?.trim()) search.set("query", params.query.trim());
    if (params.cuisine?.trim()) search.set("cuisine", params.cuisine.trim());
    if (params.veg_only) search.set("veg_only", "true");
    if (params.max_price !== undefined && params.max_price > 0) {
      search.set("max_price", String(params.max_price));
    }
    if (params.min_rating !== undefined && params.min_rating > 0) {
      search.set("min_rating", String(params.min_rating));
    }
    if (params.max_eta_minutes !== undefined && params.max_eta_minutes > 0) {
      search.set("max_eta_minutes", String(params.max_eta_minutes));
    }
    if (params.min_spice !== undefined && params.min_spice >= 0) {
      search.set("min_spice", String(params.min_spice));
    }
    if (params.extra_allergens && params.extra_allergens.length > 0) {
      for (const allergen of params.extra_allergens) {
        if (allergen.trim()) search.append("extra_allergens", allergen.trim());
      }
    }
    if (params.include_closed) search.set("include_closed", "true");
    if (params.limit !== undefined) search.set("limit", String(params.limit));
    const qs = search.toString();
    return this.request<RestaurantDiscoveryResponse>(
      `/api/restaurants${qs ? `?${qs}` : ""}`,
      {
        method: "GET",
        auth: true,
        signal,
      },
    );
  }

  getRestaurant(
    restaurantId: string,
    signal?: AbortSignal,
  ): Promise<RestaurantSummaryResponse> {
    return this.request<RestaurantSummaryResponse>(
      `/api/restaurants/${encodeURIComponent(restaurantId)}`,
      {
        method: "GET",
        auth: true,
        signal,
      },
    );
  }

  getRestaurantMenu(
    restaurantId: string,
    params: RestaurantMenuParams = {},
    signal?: AbortSignal,
  ): Promise<RestaurantMenuResponse> {
    const search = new URLSearchParams();
    if (params.query?.trim()) search.set("query", params.query.trim());
    if (params.veg_only) search.set("veg_only", "true");
    if (params.max_price !== undefined && params.max_price > 0) {
      search.set("max_price", String(params.max_price));
    }
    if (params.min_spice !== undefined && params.min_spice >= 0) {
      search.set("min_spice", String(params.min_spice));
    }
    if (params.max_eta_minutes !== undefined && params.max_eta_minutes > 0) {
      search.set("max_eta_minutes", String(params.max_eta_minutes));
    }
    if (params.extra_allergens && params.extra_allergens.length > 0) {
      for (const allergen of params.extra_allergens) {
        if (allergen.trim()) search.append("extra_allergens", allergen.trim());
      }
    }
    if (params.limit !== undefined) search.set("limit", String(params.limit));
    if (params.offset !== undefined) search.set("offset", String(params.offset));
    const qs = search.toString();
    return this.request<RestaurantMenuResponse>(
      `/api/restaurants/${encodeURIComponent(restaurantId)}/menu${qs ? `?${qs}` : ""}`,
      {
        method: "GET",
        auth: true,
        signal,
      },
    );
  }

  searchDishes(
    params: RestaurantListParams & { offset?: number } = {},
    signal?: AbortSignal,
  ): Promise<DishSearchResponse> {
    const search = new URLSearchParams();
    if (params.city) search.set("city", params.city);
    if (params.query?.trim()) search.set("query", params.query.trim());
    if (params.cuisine?.trim()) search.set("cuisine", params.cuisine.trim());
    if (params.veg_only) search.set("veg_only", "true");
    if (params.max_price !== undefined && params.max_price > 0) {
      search.set("max_price", String(params.max_price));
    }
    if (params.min_rating !== undefined && params.min_rating > 0) {
      search.set("min_rating", String(params.min_rating));
    }
    if (params.max_eta_minutes !== undefined && params.max_eta_minutes > 0) {
      search.set("max_eta_minutes", String(params.max_eta_minutes));
    }
    if (params.min_spice !== undefined && params.min_spice >= 0) {
      search.set("min_spice", String(params.min_spice));
    }
    if (params.include_closed) search.set("include_closed", "true");
    if (params.limit !== undefined) search.set("limit", String(params.limit));
    if (params.offset !== undefined) search.set("offset", String(params.offset));
    const qs = search.toString();
    return this.request<DishSearchResponse>(
      `/api/dishes/search${qs ? `?${qs}` : ""}`,
      {
        method: "GET",
        auth: true,
        signal,
      },
    );
  }

  // ---- Cart ----

  getCart(signal?: AbortSignal): Promise<CartResponse> {
    return this.request<CartResponse>("/api/cart", {
      method: "GET",
      auth: true,
      signal,
    });
  }

  mutateCartItem(payload: CartItemWriteRequest): Promise<CartResponse> {
    return this.request<CartResponse>("/api/cart/items", {
      method: "POST",
      body: payload,
      auth: true,
    });
  }

  clearCart(): Promise<CartResponse> {
    return this.request<CartResponse>("/api/cart", {
      method: "DELETE",
      auth: true,
    });
  }

  cancelOrder(orderId: string, signal?: AbortSignal): Promise<OrderResponse> {
    return this.request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: "POST",
      auth: true,
      signal,
    });
  }
}

export const apiClient = new TwiggyApiClient();

export function safeInternalPath(raw: string | null | undefined, fallback = "/chat"): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("://")) {
    return fallback;
  }
  return raw;
}
