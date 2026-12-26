"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiClient, ApiError } from "@/lib/api-client";
import {
  getNextReconnectDelayMs,
  isTerminalStatus,
  mergeOrderHistory,
  type OrderHistoryEvent,
} from "@/lib/order-tracking";
import { streamOrderEvents } from "@/lib/sse-client";
import type { OrderResponse } from "@/lib/types";

export interface TrackedOrderEntry {
  orderId: string;
  restaurantId?: string;
  status: string;
  history: OrderHistoryEvent[];
  streaming: boolean;
  reconnecting: boolean;
  disconnected: boolean;
  cancelling: boolean;
  cancelError: string | null;
  streamError: string | null;
}

export interface UseOrderStatusInChatOptions {
  sessionId: string;
  onUnauthorized?: () => void;
}

const MAX_RECONNECT_ATTEMPTS = 3;

export function useOrderStatusInChat({
  sessionId,
  onUnauthorized,
}: UseOrderStatusInChatOptions) {
  const [trackedOrders, setTrackedOrders] = useState<TrackedOrderEntry[]>([]);
  const activeSessionRef = useRef(sessionId);
  const controllersRef = useRef<Map<string, AbortController>>(new Map());
  const timersRef = useRef<Map<string, number>>(new Map());
  const attemptsRef = useRef<Map<string, number>>(new Map());
  const mountedRef = useRef(true);

  const stopOrderStream = useCallback((orderId: string) => {
    const timer = timersRef.current.get(orderId);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timersRef.current.delete(orderId);
    }
    const ctrl = controllersRef.current.get(orderId);
    if (ctrl) {
      ctrl.abort();
      controllersRef.current.delete(orderId);
    }
  }, []);

  const stopAllStreams = useCallback(() => {
    for (const timer of timersRef.current.values()) {
      window.clearTimeout(timer);
    }
    timersRef.current.clear();
    for (const ctrl of controllersRef.current.values()) {
      ctrl.abort();
    }
    controllersRef.current.clear();
    attemptsRef.current.clear();
  }, []);

  // Reset all state and abort all SSE subscriptions when switching sessions or unmounting.
  useEffect(() => {
    mountedRef.current = true;
    activeSessionRef.current = sessionId;
    stopAllStreams();
    setTrackedOrders([]);
    return () => {
      mountedRef.current = false;
      stopAllStreams();
    };
  }, [sessionId, stopAllStreams]);

  const applyAuthoritativeUpdate = useCallback(
    (
      targetSessionId: string,
      orderId: string,
      incomingHistory: readonly OrderHistoryEvent[],
      currentStatus?: string,
      meta?: Partial<
        Pick<
          TrackedOrderEntry,
          "restaurantId" | "streaming" | "reconnecting" | "disconnected" | "streamError"
        >
      >,
    ) => {
      if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
      setTrackedOrders((prev) => {
        const idx = prev.findIndex((o) => o.orderId === orderId);
        if (idx === -1) {
          const merged = mergeOrderHistory([], incomingHistory, currentStatus);
          const terminal = isTerminalStatus(merged.status);
          return [
            ...prev,
            {
              orderId,
              restaurantId: meta?.restaurantId,
              status: merged.status,
              history: merged.history,
              streaming: terminal ? false : (meta?.streaming ?? false),
              reconnecting: terminal ? false : (meta?.reconnecting ?? false),
              disconnected: terminal ? false : (meta?.disconnected ?? false),
              cancelling: false,
              cancelError: null,
              streamError: terminal ? null : (meta?.streamError ?? null),
            },
          ];
        }
        const existing = prev[idx];
        const merged = mergeOrderHistory(existing.history, incomingHistory, currentStatus);
        const terminal = isTerminalStatus(merged.status);
        const nextEntry: TrackedOrderEntry = {
          ...existing,
          restaurantId: meta?.restaurantId ?? existing.restaurantId,
          status: merged.status,
          history: merged.history,
          streaming: terminal ? false : (meta?.streaming ?? existing.streaming),
          reconnecting: terminal ? false : (meta?.reconnecting ?? existing.reconnecting),
          disconnected: terminal ? false : (meta?.disconnected ?? existing.disconnected),
          streamError: terminal ? null : (meta?.streamError ?? existing.streamError),
        };
        const copy = [...prev];
        copy[idx] = nextEntry;
        return copy;
      });
    },
    [],
  );

  const openStream = useCallback(
    (orderId: string, targetSessionId: string) => {
      if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
      if (controllersRef.current.has(orderId)) return;

      const controller = new AbortController();
      controllersRef.current.set(orderId, controller);

      setTrackedOrders((prev) =>
        prev.map((o) =>
          o.orderId === orderId
            ? { ...o, streaming: true, reconnecting: false, disconnected: false, streamError: null }
            : o,
        ),
      );

      let reachedTerminal = false;

      streamOrderEvents({
        orderId,
        signal: controller.signal,
        onUnauthorized: () => {
          stopOrderStream(orderId);
          onUnauthorized?.();
        },
        onEvent: (evt) => {
          if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
          if (evt.type !== "order_status" || !evt.data) return;
          // Reset reconnect backoff on any healthy status update.
          attemptsRef.current.set(orderId, 0);
          const incomingHistory = Array.isArray(evt.data.history) ? evt.data.history : [];
          const nextStatus = typeof evt.data.status === "string" ? evt.data.status : undefined;
          applyAuthoritativeUpdate(targetSessionId, orderId, incomingHistory, nextStatus, {
            streaming: true,
            reconnecting: false,
            disconnected: false,
            streamError: null,
          });
          if (nextStatus && isTerminalStatus(nextStatus)) {
            reachedTerminal = true;
            stopOrderStream(orderId);
          }
        },
      })
        .catch((err: unknown) => {
          if (controller.signal.aborted || !mountedRef.current) return;
          if (activeSessionRef.current !== targetSessionId) return;
          if (err instanceof ApiError && (err.isUnauthorized || err.isNotFound)) {
            stopOrderStream(orderId);
            setTrackedOrders((prev) =>
              prev.map((o) =>
                o.orderId === orderId
                  ? {
                      ...o,
                      streaming: false,
                      reconnecting: false,
                      disconnected: true,
                      streamError: err.message,
                    }
                  : o,
              ),
            );
            return;
          }

          const attempt = attemptsRef.current.get(orderId) ?? 0;
          const delayMs = getNextReconnectDelayMs(attempt, MAX_RECONNECT_ATTEMPTS, 1000);
          if (delayMs === null) {
            setTrackedOrders((prev) =>
              prev.map((o) =>
                o.orderId === orderId
                  ? {
                      ...o,
                      streaming: false,
                      reconnecting: false,
                      disconnected: true,
                      streamError: "Live updates paused. Use Refresh status to reconcile.",
                    }
                  : o,
              ),
            );
            return;
          }

          attemptsRef.current.set(orderId, attempt + 1);
          setTrackedOrders((prev) =>
            prev.map((o) =>
              o.orderId === orderId
                ? { ...o, streaming: false, reconnecting: true, disconnected: false }
                : o,
            ),
          );

          const timer = window.setTimeout(() => {
            timersRef.current.delete(orderId);
            if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
            // Reconcile authoritative state first before reopening SSE stream.
            apiClient
              .getOrder(orderId)
              .then((fresh) => {
                if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
                applyAuthoritativeUpdate(
                  targetSessionId,
                  orderId,
                  fresh.history,
                  fresh.status,
                  { restaurantId: fresh.restaurant_id },
                );
                if (!isTerminalStatus(fresh.status)) {
                  openStream(orderId, targetSessionId);
                }
              })
              .catch(() => {
                if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
                openStream(orderId, targetSessionId);
              });
          }, delayMs);
          timersRef.current.set(orderId, timer);
        })
        .finally(() => {
          if (controllersRef.current.get(orderId) === controller) {
            controllersRef.current.delete(orderId);
          }
          if (!controller.signal.aborted && !reachedTerminal && mountedRef.current) {
            setTrackedOrders((prev) =>
              prev.map((o) =>
                o.orderId === orderId && !isTerminalStatus(o.status) && !o.reconnecting
                  ? { ...o, streaming: false }
                  : o,
              ),
            );
          }
        });
    },
    [applyAuthoritativeUpdate, onUnauthorized, stopOrderStream],
  );

  const trackOrderSnapshot = useCallback(
    (order: OrderResponse) => {
      const targetSessionId = activeSessionRef.current;
      if (!order.order_id || !targetSessionId) return;
      applyAuthoritativeUpdate(
        targetSessionId,
        order.order_id,
        order.history,
        order.status,
        { restaurantId: order.restaurant_id },
      );
      if (!isTerminalStatus(order.status)) {
        openStream(order.order_id, targetSessionId);
      } else {
        stopOrderStream(order.order_id);
      }
    },
    [applyAuthoritativeUpdate, openStream, stopOrderStream],
  );

  const trackOrderById = useCallback(
    async (orderId: string) => {
      const targetSessionId = activeSessionRef.current;
      if (!orderId || !targetSessionId) return;
      try {
        const fresh = await apiClient.getOrder(orderId);
        if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
        trackOrderSnapshot(fresh);
      } catch (err: unknown) {
        if (err instanceof ApiError && err.isUnauthorized) {
          onUnauthorized?.();
        }
      }
    },
    [onUnauthorized, trackOrderSnapshot],
  );

  const refreshOrder = useCallback(
    async (orderId: string) => {
      const targetSessionId = activeSessionRef.current;
      if (!orderId || !targetSessionId) return;
      stopOrderStream(orderId);
      attemptsRef.current.set(orderId, 0);
      await trackOrderById(orderId);
    },
    [stopOrderStream, trackOrderById],
  );

  const cancelOrder = useCallback(
    async (orderId: string) => {
      const targetSessionId = activeSessionRef.current;
      if (!orderId || !targetSessionId) return;
      setTrackedOrders((prev) =>
        prev.map((o) =>
          o.orderId === orderId ? { ...o, cancelling: true, cancelError: null } : o,
        ),
      );
      try {
        const updated = await apiClient.cancelOrder(orderId);
        if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
        if (isTerminalStatus(updated.status)) {
          stopOrderStream(orderId);
        }
        applyAuthoritativeUpdate(
          targetSessionId,
          orderId,
          updated.history,
          updated.status,
          { restaurantId: updated.restaurant_id, streaming: false, disconnected: false },
        );
        setTrackedOrders((prev) =>
          prev.map((o) =>
            o.orderId === orderId ? { ...o, cancelling: false, cancelError: null } : o,
          ),
        );
      } catch (err: unknown) {
        if (!mountedRef.current || activeSessionRef.current !== targetSessionId) return;
        if (err instanceof ApiError && err.isUnauthorized) {
          onUnauthorized?.();
          return;
        }
        const message =
          err instanceof ApiError
            ? err.message
            : "Could not cancel the order. Please refresh status.";
        setTrackedOrders((prev) =>
          prev.map((o) =>
            o.orderId === orderId ? { ...o, cancelling: false, cancelError: message } : o,
          ),
        );
        // Reconcile actual backend status (e.g. race with simulator moving past ACCEPTED).
        void trackOrderById(orderId);
      }
    },
    [applyAuthoritativeUpdate, onUnauthorized, stopOrderStream, trackOrderById],
  );

  return {
    trackedOrders,
    trackOrderSnapshot,
    trackOrderById,
    refreshOrder,
    cancelOrder,
  };
}
