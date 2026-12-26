"use client";

import { useCallback, useRef, useState } from "react";
import { apiClient, ApiError } from "@/lib/api-client";
import { notifySessionsChanged } from "@/lib/pending-message";
import type { ChatTurnResponse, OrderResponse, PendingPreviewSummary } from "@/lib/types";

export type ConfirmationUiPhase =
  | "idle"
  | "confirming"
  | "awaiting_high_value"
  | "placing"
  | "placed"
  | "expired"
  | "invalidated"
  | "error"
  | "uncertain";

export interface UseOrderConfirmationOptions {
  sessionId: string;
  onOrderPlaced?: (order: OrderResponse, turn: ChatTurnResponse) => void;
  onStateChanged?: (turn: ChatTurnResponse) => void;
  onUnauthorized?: () => void;
}

function mapFailurePhase(code: string): ConfirmationUiPhase {
  if (code === "CONFIRMATION_EXPIRED") return "expired";
  if (
    code === "CART_CHANGED" ||
    code === "CONFIRMATION_INVALID" ||
    code === "CONFIRMATION_USED" ||
    code === "NO_PENDING_PREVIEW" ||
    code === "RESTAURANT_CLOSED"
  ) {
    return "invalidated";
  }
  if (code === "placement_uncertain" || code === "PLACEMENT_UNCERTAIN") {
    return "uncertain";
  }
  return "error";
}

function safeMessageForCode(code: string, fallback: string): string {
  switch (code) {
    case "CONFIRMATION_EXPIRED":
      return "This order preview expired before placement. Please generate a fresh preview.";
    case "CART_CHANGED":
      return "Your cart changed after the preview. Please generate a fresh preview before confirming.";
    case "RESTAURANT_CLOSED":
      return "This restaurant is now closed. Please update your cart and preview again.";
    case "CONFIRMATION_USED":
      return "This confirmation was already used. Check your orders before starting another order.";
    case "CONFIRMATION_INVALID":
    case "NO_PENDING_PREVIEW":
      return "No valid pending preview is active for this conversation. Please request a fresh preview.";
    case "TURN_IN_PROGRESS":
      return "Another action is already running for this conversation. Please wait a moment.";
    case "placement_uncertain":
    case "PLACEMENT_UNCERTAIN":
      return "Could not verify whether your order was placed due to a connection interruption. It will NOT be retried automatically — please check your order history.";
    default:
      return fallback;
  }
}

export function useOrderConfirmation({
  sessionId,
  onOrderPlaced,
  onStateChanged,
  onUnauthorized,
}: UseOrderConfirmationOptions) {
  const [phase, setPhase] = useState<ConfirmationUiPhase>("idle");
  const [highValueDialogOpen, setHighValueDialogOpen] = useState(false);
  const [highValuePreview, setHighValuePreview] = useState<PendingPreviewSummary | null>(null);
  const [placedOrder, setPlacedOrder] = useState<OrderResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const inFlightRef = useRef(false);

  const reset = useCallback(() => {
    setPhase("idle");
    setHighValueDialogOpen(false);
    setHighValuePreview(null);
    setPlacedOrder(null);
    setErrorMessage(null);
    setErrorCode(null);
    inFlightRef.current = false;
  }, []);

  const dismissHighValueDialog = useCallback(() => {
    // Closing the dialog never places an order; keep user safe.
    setHighValueDialogOpen(false);
  }, []);

  const clearError = useCallback(() => {
    setErrorMessage(null);
    setErrorCode(null);
    setPhase((prev) => (prev === "error" || prev === "expired" || prev === "invalidated" ? "idle" : prev));
  }, []);

  const reconcileAfterNetworkError = useCallback(async (): Promise<void> => {
    try {
      const sessionDetail = await apiClient.getChatSession(sessionId);
      if (sessionDetail.last_order_id && sessionDetail.session.consent_state === "PLACED") {
        const order = await apiClient.getOrder(sessionDetail.last_order_id);
        setPlacedOrder(order);
        setPhase("placed");
        setErrorMessage(null);
        setErrorCode(null);
        notifySessionsChanged();
        return;
      }
      if (sessionDetail.session.consent_state === "AWAITING_HIGH_VALUE_CONFIRMATION") {
        setHighValuePreview(sessionDetail.pending_preview);
        setPhase("awaiting_high_value");
        setHighValueDialogOpen(true);
        setErrorMessage(null);
        setErrorCode(null);
        return;
      }
    } catch {
      // Fall through to uncertain status without ever retrying POST /confirm.
    }
    setPhase("uncertain");
    setErrorCode("PLACEMENT_UNCERTAIN");
    setErrorMessage(
      safeMessageForCode("PLACEMENT_UNCERTAIN", "Order status could not be confirmed."),
    );
  }, [sessionId]);

  const submitConfirm = useCallback(
    async ({ isHighValueSecondStep = false }: { isHighValueSecondStep?: boolean } = {}) => {
      if (!sessionId || inFlightRef.current) return;

      inFlightRef.current = true;
      setErrorMessage(null);
      setErrorCode(null);
      setPhase(isHighValueSecondStep ? "placing" : "confirming");

      try {
        // Sends `{}` only — zero raw `confirmation_id` leaves the server.
        const turn = await apiClient.confirmChatSessionOrder(sessionId);
        onStateChanged?.(turn);
        notifySessionsChanged();

        if (turn.stopped_reason === "order_placed" && turn.placed_order_id) {
          setHighValueDialogOpen(false);
          setHighValuePreview(null);
          const order = await apiClient.getOrder(turn.placed_order_id);
          setPlacedOrder(order);
          setPhase("placed");
          onOrderPlaced?.(order, turn);
          return;
        }

        if (
          turn.consent_state === "AWAITING_HIGH_VALUE_CONFIRMATION" ||
          turn.stopped_reason === "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
        ) {
          setHighValuePreview(turn.pending_preview);
          setPhase("awaiting_high_value");
          setHighValueDialogOpen(true);
          return;
        }

        // Backend rejected/expired/invalidated placement via consent gate.
        setHighValueDialogOpen(false);
        const code = turn.stopped_reason || "CONFIRMATION_FAILED";
        setErrorCode(code);
        setErrorMessage(safeMessageForCode(code, turn.reply));
        setPhase(mapFailurePhase(code));
      } catch (err: unknown) {
        setHighValueDialogOpen(false);
        if (err instanceof ApiError) {
          if (err.isUnauthorized) {
            onUnauthorized?.();
            return;
          }
          if (err.status === 0) {
            // Ambiguous network error — NEVER auto-retry POST /confirm; reconcile safely!
            await reconcileAfterNetworkError();
            return;
          }
          if (err.status === 429) {
            setErrorCode("RATE_LIMITED");
            setErrorMessage("Too many confirmation attempts. Please wait a moment.");
            setPhase("error");
            return;
          }
          setErrorCode(err.code);
          setErrorMessage(safeMessageForCode(err.code, err.message));
          setPhase(mapFailurePhase(err.code));
          return;
        }
        await reconcileAfterNetworkError();
      } finally {
        inFlightRef.current = false;
      }
    },
    [sessionId, onOrderPlaced, onStateChanged, onUnauthorized, reconcileAfterNetworkError],
  );

  const openExistingHighValue = useCallback((pending: PendingPreviewSummary | null) => {
    setHighValuePreview(pending);
    setPhase("awaiting_high_value");
    setHighValueDialogOpen(true);
  }, []);

  return {
    phase,
    isBusy: phase === "confirming" || phase === "placing",
    highValueDialogOpen,
    highValuePreview,
    placedOrder,
    errorMessage,
    errorCode,
    submitConfirm,
    dismissHighValueDialog,
    openExistingHighValue,
    clearError,
    reset,
  };
}
