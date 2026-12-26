"use client";

import { useCallback, useEffect, useState } from "react";
import { apiClient, ApiError } from "@/lib/api-client";
import { streamOrderEvents } from "@/lib/sse-client";
import type { OrderResponse } from "@/lib/types";

const TERMINAL_STATUSES = new Set(["DELIVERED", "CANCELLED"]);

export function useOrderStatus(orderId: string, onUnauthorized?: () => void) {
  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [loading, setLoading] = useState(Boolean(orderId));
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [streaming, setStreaming] = useState(false);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      if (!orderId) {
        setLoading(false);
        return null;
      }
      setLoading(true);
      setError(null);
      setNotFound(false);
      try {
        const fetched = await apiClient.getOrder(orderId, signal);
        setOrder(fetched);
        return fetched;
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return null;
        }
        if (err instanceof ApiError && err.isUnauthorized) {
          onUnauthorized?.();
          return null;
        }
        if (err instanceof ApiError && err.isNotFound) {
          setNotFound(true);
          setError("This order could not be found or belongs to another account.");
        } else {
          setError(err instanceof ApiError ? err.message : "Could not load order details.");
        }
        return null;
      } finally {
        setLoading(false);
      }
    },
    [orderId, onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const trackedOrderId = order?.order_id;
  const trackedStatus = order?.status;

  // Subscribe to live SSE updates once the initial order is loaded and non-terminal.
  useEffect(() => {
    if (!trackedOrderId || !trackedStatus || TERMINAL_STATUSES.has(trackedStatus)) {
      setStreaming(false);
      return;
    }
    const controller = new AbortController();
    setStreaming(true);

    streamOrderEvents({
      orderId: trackedOrderId,
      signal: controller.signal,
      onUnauthorized,
      onEvent: (evt) => {
        if (evt.type !== "order_status" || !evt.data) return;
        const nextStatus = evt.data.status;
        const nextHistory = evt.data.history;
        if (typeof nextStatus !== "string") return;
        setOrder((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            status: nextStatus,
            history: Array.isArray(nextHistory) ? nextHistory : prev.history,
          };
        });
        if (TERMINAL_STATUSES.has(nextStatus)) {
          setStreaming(false);
        }
      },
    })
      .catch(() => {
        // Non-fatal: user still sees last verified backend state and can refresh.
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setStreaming(false);
        }
      });

    return () => {
      controller.abort();
      setStreaming(false);
    };
  }, [trackedOrderId, trackedStatus, onUnauthorized]);

  return {
    order,
    loading,
    error,
    notFound,
    streaming,
    reload: () => load(),
  };
}
