"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useAuth } from "@/components/auth/AuthContext";
import { apiClient, ApiError } from "@/lib/api-client";
import type { CartItemWriteRequest, CartResponse } from "@/lib/types";

export const MAX_CART_ITEM_QUANTITY = 20;
const FOCUS_REFRESH_THROTTLE_MS = 2000;

export interface CartConflictState {
  dishId: string;
  dishName?: string;
  quantity: number;
  currentRestaurantId: string;
  currentRestaurantName?: string;
  requestedRestaurantId: string;
  requestedRestaurantName?: string;
}

export interface CartActionResult {
  ok: boolean;
  conflict?: boolean;
  errorMessage?: string;
  errorCode?: string;
}

export interface CartContextValue {
  cart: CartResponse | null;
  itemCount: number;
  loading: boolean;
  mutating: boolean;
  mutatingDishId: string | null;
  error: string | null;
  conflict: CartConflictState | null;
  refreshCart: (options?: { silent?: boolean }) => Promise<CartResponse | null>;
  addItem: (params: {
    dishId: string;
    dishName?: string;
    restaurantId?: string;
    restaurantName?: string;
    quantity?: number;
  }) => Promise<CartActionResult>;
  setItemQuantity: (dishId: string, quantity: number) => Promise<CartActionResult>;
  removeItem: (dishId: string) => Promise<CartActionResult>;
  clearCart: () => Promise<CartActionResult>;
  confirmReplaceCart: () => Promise<CartActionResult>;
  dismissConflict: () => void;
  clearError: () => void;
}

const CartContext = createContext<CartContextValue | null>(null);

function formatCartError(err: unknown): { message: string; code: string } {
  if (err instanceof ApiError) {
    if (err.isUnauthorized) {
      return {
        message: "Your session has expired. Please sign in again.",
        code: err.code,
      };
    }
    if (err.status === 429) {
      return {
        message: "Too many cart requests. Please wait a moment and try again.",
        code: err.code,
      };
    }
    if (err.isValidationError && err.fieldErrors.length > 0) {
      return { message: err.fieldErrors[0].msg, code: err.code };
    }
    return { message: err.message, code: err.code };
  }
  return {
    message: "Could not update your cart right now. Please try again.",
    code: "CART_ERROR",
  };
}

function shouldApplyCartUpdate(
  current: CartResponse | null,
  incoming: CartResponse,
  seq: number,
  latestAppliedSeq: number,
): boolean {
  if (seq < latestAppliedSeq) {
    return false;
  }
  // Guard against an older version overwriting a newer cart row from the same cart_id.
  if (
    current &&
    current.cart_id &&
    incoming.cart_id &&
    current.cart_id === incoming.cart_id &&
    incoming.version < current.version
  ) {
    return false;
  }
  return true;
}

export function CartProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [mutatingDishId, setMutatingDishId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<CartConflictState | null>(null);

  const requestSeqRef = useRef(0);
  const latestAppliedSeqRef = useRef(0);
  const inFlightMutationRef = useRef(false);
  const lastRefreshAtRef = useRef(0);
  const cartRef = useRef<CartResponse | null>(null);

  useEffect(() => {
    cartRef.current = cart;
  }, [cart]);

  const applyCart = useCallback((incoming: CartResponse, seq: number) => {
    if (shouldApplyCartUpdate(cartRef.current, incoming, seq, latestAppliedSeqRef.current)) {
      latestAppliedSeqRef.current = seq;
      cartRef.current = incoming;
      setCart(incoming);
    }
  }, []);

  const refreshCart = useCallback(
    async (options?: { silent?: boolean }): Promise<CartResponse | null> => {
      if (status !== "authenticated") return null;
      const silent = options?.silent ?? false;
      const seq = ++requestSeqRef.current;
      lastRefreshAtRef.current = Date.now();
      if (!silent) {
        setLoading(true);
      }
      setError(null);
      try {
        const response = await apiClient.getCart();
        applyCart(response, seq);
        return response;
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return null;
        }
        if (seq >= latestAppliedSeqRef.current && !silent) {
          setError(formatCartError(err).message);
        }
        return null;
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [status, applyCart],
  );

  // Initial authenticated load; clear local cart on logout/unauthenticated.
  useEffect(() => {
    if (status === "authenticated") {
      void refreshCart();
    } else if (status === "unauthenticated") {
      requestSeqRef.current += 1;
      latestAppliedSeqRef.current = requestSeqRef.current;
      cartRef.current = null;
      setCart(null);
      setConflict(null);
      setError(null);
    }
  }, [status, refreshCart]);

  // Refresh cart when browser tab regains focus (throttled to avoid noisy bursts).
  useEffect(() => {
    if (status !== "authenticated") return;
    function maybeRefresh() {
      if (document.visibilityState === "hidden") return;
      if (Date.now() - lastRefreshAtRef.current < FOCUS_REFRESH_THROTTLE_MS) return;
      void refreshCart({ silent: true });
    }
    window.addEventListener("focus", maybeRefresh);
    document.addEventListener("visibilitychange", maybeRefresh);
    return () => {
      window.removeEventListener("focus", maybeRefresh);
      document.removeEventListener("visibilitychange", maybeRefresh);
    };
  }, [status, refreshCart]);

  const runMutation = useCallback(
    async (
      payload: CartItemWriteRequest,
      meta?: {
        dishName?: string;
        requestedRestaurantId?: string;
        requestedRestaurantName?: string;
      },
    ): Promise<CartActionResult> => {
      if (inFlightMutationRef.current) {
        return { ok: false, errorMessage: "A cart update is already in progress." };
      }
      inFlightMutationRef.current = true;
      setMutating(true);
      setMutatingDishId(payload.dish_id);
      setError(null);
      const seq = ++requestSeqRef.current;
      try {
        const updated = await apiClient.mutateCartItem(payload);
        applyCart(updated, seq);
        setConflict(null);
        // Ensure cart state matches authoritative backend view without stale overwrite.
        lastRefreshAtRef.current = Date.now();
        return { ok: true };
      } catch (err: unknown) {
        if (err instanceof ApiError && err.code === "CART_RESTAURANT_CONFLICT") {
          const currentId =
            typeof err.details.current_restaurant_id === "string"
              ? err.details.current_restaurant_id
              : (cartRef.current?.restaurant?.restaurant_id ?? "");
          const requestedId =
            typeof err.details.requested_restaurant_id === "string"
              ? err.details.requested_restaurant_id
              : (meta?.requestedRestaurantId ?? "");
          setConflict({
            dishId: payload.dish_id,
            dishName: meta?.dishName,
            quantity: payload.quantity ?? 1,
            currentRestaurantId: currentId,
            currentRestaurantName: cartRef.current?.restaurant?.name,
            requestedRestaurantId: requestedId,
            requestedRestaurantName: meta?.requestedRestaurantName,
          });
          return {
            ok: false,
            conflict: true,
            errorCode: err.code,
            errorMessage: err.message,
          };
        }
        const formatted = formatCartError(err);
        setError(formatted.message);
        return {
          ok: false,
          errorCode: formatted.code,
          errorMessage: formatted.message,
        };
      } finally {
        inFlightMutationRef.current = false;
        setMutating(false);
        setMutatingDishId(null);
      }
    },
    [applyCart],
  );

  const addItem = useCallback(
    (params: {
      dishId: string;
      dishName?: string;
      restaurantId?: string;
      restaurantName?: string;
      quantity?: number;
    }) =>
      runMutation(
        {
          dish_id: params.dishId,
          quantity: params.quantity ?? 1,
          mode: "add",
        },
        {
          dishName: params.dishName,
          requestedRestaurantId: params.restaurantId,
          requestedRestaurantName: params.restaurantName,
        },
      ),
    [runMutation],
  );

  const setItemQuantity = useCallback(
    (dishId: string, quantity: number) =>
      runMutation({
        dish_id: dishId,
        quantity,
        mode: "set",
      }),
    [runMutation],
  );

  const removeItem = useCallback(
    (dishId: string) =>
      runMutation({
        dish_id: dishId,
        quantity: 0,
        mode: "set",
      }),
    [runMutation],
  );

  const confirmReplaceCart = useCallback(async (): Promise<CartActionResult> => {
    if (!conflict) {
      return { ok: false, errorMessage: "No restaurant conflict to resolve." };
    }
    return runMutation(
      {
        dish_id: conflict.dishId,
        quantity: conflict.quantity,
        mode: "set",
        replace_cart: true,
      },
      {
        dishName: conflict.dishName,
        requestedRestaurantId: conflict.requestedRestaurantId,
        requestedRestaurantName: conflict.requestedRestaurantName,
      },
    );
  }, [conflict, runMutation]);

  const clearCart = useCallback(async (): Promise<CartActionResult> => {
    if (inFlightMutationRef.current) {
      return { ok: false, errorMessage: "A cart update is already in progress." };
    }
    inFlightMutationRef.current = true;
    setMutating(true);
    setMutatingDishId(null);
    setError(null);
    const seq = ++requestSeqRef.current;
    try {
      const updated = await apiClient.clearCart();
      applyCart(updated, seq);
      setConflict(null);
      lastRefreshAtRef.current = Date.now();
      return { ok: true };
    } catch (err: unknown) {
      const formatted = formatCartError(err);
      setError(formatted.message);
      return {
        ok: false,
        errorCode: formatted.code,
        errorMessage: formatted.message,
      };
    } finally {
      inFlightMutationRef.current = false;
      setMutating(false);
    }
  }, [applyCart]);

  const itemCount = useMemo(
    () => cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0,
    [cart],
  );

  const value = useMemo<CartContextValue>(
    () => ({
      cart,
      itemCount,
      loading,
      mutating,
      mutatingDishId,
      error,
      conflict,
      refreshCart,
      addItem,
      setItemQuantity,
      removeItem,
      clearCart,
      confirmReplaceCart,
      dismissConflict: () => setConflict(null),
      clearError: () => setError(null),
    }),
    [
      cart,
      itemCount,
      loading,
      mutating,
      mutatingDishId,
      error,
      conflict,
      refreshCart,
      addItem,
      setItemQuantity,
      removeItem,
      clearCart,
      confirmReplaceCart,
    ],
  );

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCartContext(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) {
    throw new Error("useCart must be used within a CartProvider.");
  }
  return ctx;
}
