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
import { useCart } from "@/hooks/useCart";
import { apiClient, ApiError } from "@/lib/api-client";
import type { PreviewStatus, SafeOrderPreview } from "@/lib/types";

export interface OrderPreviewContextValue {
  preview: SafeOrderPreview | null;
  status: PreviewStatus;
  modalOpen: boolean;
  error: string | null;
  errorCode: string | null;
  invalidReason: string | null;
  remainingSeconds: number | null;
  requestPreview: (options?: { maxTotal?: number | null; openModal?: boolean }) => Promise<SafeOrderPreview | null>;
  applyMcpPreview: (preview: SafeOrderPreview) => void;
  openModal: () => void;
  closeModal: () => void;
  clearPreview: () => void;
}

const OrderPreviewContext = createContext<OrderPreviewContextValue | null>(null);

function computeRemainingSeconds(expiresAt: string): number | null {
  if (!expiresAt) return null;
  const target = Date.parse(expiresAt);
  if (Number.isNaN(target)) return null;
  return Math.max(0, Math.floor((target - Date.now()) / 1000));
}

function mapPreviewErrorMessage(err: unknown): { message: string; code: string } {
  if (err instanceof ApiError) {
    if (err.isUnauthorized) {
      return {
        message: "Your session has expired. Please sign in again to preview your order.",
        code: err.code,
      };
    }
    if (err.status === 429) {
      return {
        message: "Too many preview requests. Please wait a moment and try again.",
        code: err.code,
      };
    }
    if (err.code === "CART_EMPTY") {
      return {
        message: "Your cart is empty. Add at least one dish before reviewing your order.",
        code: err.code,
      };
    }
    if (err.code === "RESTAURANT_CLOSED") {
      return {
        message: "This restaurant is currently closed. Please edit your cart or try another restaurant.",
        code: err.code,
      };
    }
    return { message: err.message, code: err.code };
  }
  return {
    message: "Could not generate an order preview right now. Please try again.",
    code: "PREVIEW_ERROR",
  };
}

export function OrderPreviewProvider({ children }: { children: ReactNode }) {
  const { status: authStatus, profile } = useAuth();
  const { cart } = useCart();

  const [preview, setPreview] = useState<SafeOrderPreview | null>(null);
  const [status, setStatus] = useState<PreviewStatus>("idle");
  const [modalOpen, setModalOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [invalidReason, setInvalidReason] = useState<string | null>(null);
  const [remainingSeconds, setRemainingSeconds] = useState<number | null>(null);

  const requestSeqRef = useRef(0);
  const profileUpdatedAtRef = useRef<string | null>(profile?.updated_at ?? null);

  useEffect(() => {
    profileUpdatedAtRef.current = profile?.updated_at ?? null;
  }, [profile?.updated_at]);

  // Clear preview on logout.
  useEffect(() => {
    if (authStatus === "unauthenticated") {
      requestSeqRef.current += 1;
      setPreview(null);
      setStatus("idle");
      setModalOpen(false);
      setError(null);
      setErrorCode(null);
      setInvalidReason(null);
      setRemainingSeconds(null);
    }
  }, [authStatus]);

  // Live expiry countdown against the real backend `expires_at` timestamp.
  useEffect(() => {
    if (!preview || status !== "valid") return;
    const sync = () => {
      const rem = computeRemainingSeconds(preview.expiresAt);
      setRemainingSeconds(rem);
      if (rem !== null && rem <= 0) {
        setStatus("expired");
        setInvalidReason("This order preview has expired. Refresh to verify current prices and availability.");
      }
    };
    sync();
    const timer = window.setInterval(sync, 1000);
    return () => window.clearInterval(timer);
  }, [preview, status]);

  // Invalidate preview immediately when cart version changes or cart empties.
  useEffect(() => {
    if (!preview || status !== "valid" || !cart) return;
    if (cart.items.length === 0) {
      setStatus("invalidated");
      setInvalidReason("Your cart is now empty. Add items before requesting a new preview.");
      return;
    }
    if (cart.version !== preview.cartVersion) {
      setStatus("invalidated");
      setInvalidReason(
        "Your cart changed after this preview was generated. Refresh to review updated totals and ETA.",
      );
    }
  }, [cart, preview, status]);

  // Invalidate preview when profile / delivery address / diet changes.
  useEffect(() => {
    if (!preview || status !== "valid") return;
    const snapshot = preview.profileUpdatedAtSnapshot;
    const currentUpdated = profile?.updated_at ?? null;
    if (snapshot && currentUpdated && currentUpdated !== snapshot) {
      setStatus("invalidated");
      setInvalidReason(
        "Your profile or delivery details changed after this preview was generated. Refresh to revalidate.",
      );
    }
  }, [profile?.updated_at, preview, status]);

  const requestPreview = useCallback(
    async (options?: {
      maxTotal?: number | null;
      openModal?: boolean;
    }): Promise<SafeOrderPreview | null> => {
      if (options?.openModal !== false) {
        setModalOpen(true);
      }
      const seq = ++requestSeqRef.current;
      setStatus("loading");
      setError(null);
      setErrorCode(null);
      setInvalidReason(null);

      try {
        const fresh = await apiClient.previewOrder(
          { max_total: options?.maxTotal ?? null },
          { profileUpdatedAt: profileUpdatedAtRef.current },
        );
        if (seq !== requestSeqRef.current) {
          return null;
        }
        setPreview(fresh);
        const rem = computeRemainingSeconds(fresh.expiresAt);
        setRemainingSeconds(rem);
        if (rem !== null && rem <= 0) {
          setStatus("expired");
          setInvalidReason("This order preview has expired. Please refresh.");
        } else {
          setStatus("valid");
        }
        return fresh;
      } catch (err: unknown) {
        if (seq !== requestSeqRef.current) {
          return null;
        }
        const mapped = mapPreviewErrorMessage(err);
        setError(mapped.message);
        setErrorCode(mapped.code);
        setStatus("error");
        return null;
      }
    },
    [],
  );

  const applyMcpPreview = useCallback((incoming: SafeOrderPreview) => {
    requestSeqRef.current += 1;
    setPreview({
      ...incoming,
      profileUpdatedAtSnapshot:
        incoming.profileUpdatedAtSnapshot ?? profileUpdatedAtRef.current,
    });
    setError(null);
    setErrorCode(null);
    setInvalidReason(null);
    const rem = computeRemainingSeconds(incoming.expiresAt);
    setRemainingSeconds(rem);
    if (rem !== null && rem <= 0) {
      setStatus("expired");
      setInvalidReason("This order preview has expired. Refresh to generate a new preview.");
    } else {
      setStatus("valid");
    }
  }, []);

  const clearPreview = useCallback(() => {
    requestSeqRef.current += 1;
    setPreview(null);
    setStatus("idle");
    setError(null);
    setErrorCode(null);
    setInvalidReason(null);
    setRemainingSeconds(null);
  }, []);

  const value = useMemo<OrderPreviewContextValue>(
    () => ({
      preview,
      status,
      modalOpen,
      error,
      errorCode,
      invalidReason,
      remainingSeconds,
      requestPreview,
      applyMcpPreview,
      openModal: () => setModalOpen(true),
      closeModal: () => setModalOpen(false),
      clearPreview,
    }),
    [
      preview,
      status,
      modalOpen,
      error,
      errorCode,
      invalidReason,
      remainingSeconds,
      requestPreview,
      applyMcpPreview,
      clearPreview,
    ],
  );

  return (
    <OrderPreviewContext.Provider value={value}>
      {children}
    </OrderPreviewContext.Provider>
  );
}

export function useOrderPreviewContext(): OrderPreviewContextValue {
  const ctx = useContext(OrderPreviewContext);
  if (!ctx) {
    throw new Error("useOrderPreview must be used within an OrderPreviewProvider.");
  }
  return ctx;
}
