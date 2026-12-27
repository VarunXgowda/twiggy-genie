"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth/AuthContext";
import { ConfirmOrderButton } from "@/components/confirmation/ConfirmOrderButton";
import { HighValueConfirmationDialog } from "@/components/confirmation/HighValueConfirmationDialog";
import { OrderConfirmationStatus } from "@/components/confirmation/OrderConfirmationStatus";
import { OrderPlacementError } from "@/components/confirmation/OrderPlacementError";
import { OrderSuccessCard } from "@/components/confirmation/OrderSuccessCard";
import { PreviewCard } from "@/components/preview/PreviewCard";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { useCart } from "@/hooks/useCart";
import { useChatMessages } from "@/hooks/useChatMessages";
import { useChatSession } from "@/hooks/useChatSession";
import { useChatStream } from "@/hooks/useChatStream";
import { useOrderConfirmation } from "@/hooks/useOrderConfirmation";
import { useOrderPreview } from "@/hooks/useOrderPreview";
import { useOrderStatusInChat } from "@/hooks/useOrderStatusInChat";
import {
  CHECKOUT_PREVIEW_PROMPT,
  consumeInitialSessionMessage,
  notifySessionsChanged,
  REQUEST_CHECKOUT_PREVIEW_EVENT,
} from "@/lib/pending-message";
import { findOrphanTrailingUserMessage } from "@/lib/chat-utils";
import { getEffectiveSessionStatus } from "@/lib/catalog-utils";
import { buildSafePreviewFromSse } from "@/lib/tool-formatters";
import type { ChatStreamEvent } from "@/lib/sse-types";
import type { ChatTurnResponse, OrderResponse } from "@/lib/types";
import { ChatErrorState } from "./ChatErrorState";
import { Composer } from "./Composer";
import { MessageList } from "./MessageList";
import { OrderStatusCard } from "./OrderStatusCard";

export interface ChatPaneProps {
  sessionId: string;
}

export function ChatPane({ sessionId }: ChatPaneProps) {
  const { status: authStatus, invalidateSession, profile } = useAuth();
  const { cart, refreshCart } = useCart();
  const {
    preview: activePreview,
    status: previewStatus,
    remainingSeconds: previewRemaining,
    invalidReason: previewInvalidReason,
    applyMcpPreview,
    clearPreview,
  } = useOrderPreview();

  const [draft, setDraft] = useState("");
  const hydratedSessionRef = useRef<string | null>(null);
  const hydratedOrderRef = useRef<string | null>(null);
  const cartToolNamesRef = useRef<Map<string, string>>(new Map());
  const syncedCartCallIdsRef = useRef<Set<string>>(new Set());
  const lastMcpPreviewDataRef = useRef<Record<string, unknown> | null>(null);

  const {
    detail,
    loading,
    error,
    notFound,
    reload,
    updateSummaryFromDone,
  } = useChatSession(sessionId);

  const {
    messages,
    hydrateFromHistory,
    beginTurn,
    applyStreamEvent,
    failActiveTurn,
    finalizeIfStillStreaming,
  } = useChatMessages();

  const handleUnauthorized = useCallback(() => {
    invalidateSession(`/chat/${sessionId}`);
  }, [invalidateSession, sessionId]);

  const orderTracking = useOrderStatusInChat({
    sessionId,
    onUnauthorized: handleUnauthorized,
  });

  const handleOrderPlaced = useCallback(
    (order: OrderResponse, turn: ChatTurnResponse) => {
      updateSummaryFromDone({
        consentState: turn.consent_state,
        awaiting: turn.awaiting,
        incrementTurn: true,
      });
      clearPreview();
      orderTracking.trackOrderSnapshot(order);
      void refreshCart({ silent: true });
      void reload();
    },
    [updateSummaryFromDone, clearPreview, orderTracking, refreshCart, reload],
  );

  const handleConfirmationStateChanged = useCallback(
    (turn: ChatTurnResponse) => {
      updateSummaryFromDone({
        consentState: turn.consent_state,
        awaiting: turn.awaiting,
        incrementTurn: true,
      });
      if (
        turn.stopped_reason === "CONFIRMATION_EXPIRED" ||
        turn.stopped_reason === "CART_CHANGED" ||
        turn.stopped_reason === "CONFIRMATION_INVALID" ||
        turn.stopped_reason === "CONFIRMATION_USED"
      ) {
        clearPreview();
      }
      void reload();
    },
    [updateSummaryFromDone, clearPreview, reload],
  );

  const confirmation = useOrderConfirmation({
    sessionId,
    onOrderPlaced: handleOrderPlaced,
    onStateChanged: handleConfirmationStateChanged,
    onUnauthorized: handleUnauthorized,
  });

  // Clear pending confirmation UI if user logs out.
  useEffect(() => {
    if (authStatus === "unauthenticated") {
      confirmation.reset();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authStatus]);

  const handleStreamEvent = useCallback(
    (event: ChatStreamEvent) => {
      applyStreamEvent(event);

      // Track cart and preview_order MCP tool calls strictly from allowlisted SSE events.
      if (event.type === "tool_start") {
        const callId = typeof event.data.id === "string" ? event.data.id : "";
        const toolName = typeof event.data.name === "string" ? event.data.name : "";
        if (
          callId &&
          (toolName === "add_to_cart" ||
            toolName === "view_cart" ||
            toolName === "preview_order")
        ) {
          cartToolNamesRef.current.set(callId, toolName);
        }
      } else if (event.type === "tool_end") {
        const callId = typeof event.data.id === "string" ? event.data.id : "";
        const toolName = callId ? cartToolNamesRef.current.get(callId) : undefined;
        if (callId && toolName && event.data.ok === true) {
          if (toolName === "add_to_cart" || toolName === "view_cart") {
            if (!syncedCartCallIdsRef.current.has(callId)) {
              syncedCartCallIdsRef.current.add(callId);
              void refreshCart({ silent: true });
            }
          } else if (toolName === "preview_order") {
            const safeData =
              event.data.data &&
              typeof event.data.data === "object" &&
              !Array.isArray(event.data.data)
                ? event.data.data
                : null;
            lastMcpPreviewDataRef.current = safeData;
            if (safeData) {
              const built = buildSafePreviewFromSse(
                safeData,
                null,
                profile?.updated_at ?? null,
              );
              if (built) {
                confirmation.clearError();
                applyMcpPreview(built);
              }
            }
          }
        }
      } else if (event.type === "preview") {
        if (lastMcpPreviewDataRef.current) {
          const built = buildSafePreviewFromSse(
            lastMcpPreviewDataRef.current,
            event.data,
            profile?.updated_at ?? null,
          );
          if (built) {
            applyMcpPreview(built);
          }
        }
      }

      if (event.type === "done") {
        updateSummaryFromDone({
          consentState: event.data.consent_state,
          awaiting: event.data.awaiting,
          incrementTurn: true,
        });
        if (event.data.consent_state === "AWAITING_HIGH_VALUE_CONFIRMATION") {
          void reload();
        }
        if (
          typeof event.data.placed_order_id === "string" &&
          event.data.placed_order_id
        ) {
          void orderTracking.trackOrderById(event.data.placed_order_id);
          void refreshCart({ silent: true });
        }
        notifySessionsChanged();
      }
    },
    [
      applyStreamEvent,
      updateSummaryFromDone,
      refreshCart,
      applyMcpPreview,
      profile?.updated_at,
      confirmation,
      orderTracking,
      reload,
    ],
  );

  const { isStreaming, streamError, sendMessage, clearError } = useChatStream({
    sessionId,
    onEvent: handleStreamEvent,
    onUnauthorized: handleUnauthorized,
    onStreamError: failActiveTurn,
    onStreamComplete: finalizeIfStillStreaming,
  });

  useEffect(() => {
    if (!detail || detail.session.id !== sessionId) return;
    if (hydratedSessionRef.current === sessionId) return;
    hydratedSessionRef.current = sessionId;
    hydrateFromHistory(detail.messages);
  }, [detail, sessionId, hydrateFromHistory]);

  // Attach live SSE tracking to this session's most recent placed order across reloads.
  useEffect(() => {
    if (!detail || detail.session.id !== sessionId) return;
    const lastOrderId = detail.last_order_id;
    if (!lastOrderId) return;
    const key = `${sessionId}:${lastOrderId}`;
    if (hydratedOrderRef.current === key) return;
    hydratedOrderRef.current = key;
    void orderTracking.trackOrderById(lastOrderId);
  }, [detail, sessionId, orderTracking]);

  // If navigated from `/chat` after creating a new session, send the one-shot message once.
  useEffect(() => {
    if (!detail || detail.session.id !== sessionId) return;
    if (hydratedSessionRef.current !== sessionId) return;

    const timer = window.setTimeout(() => {
      const pending = consumeInitialSessionMessage(sessionId);
      if (!pending) return;
      beginTurn(pending);
      void sendMessage(pending);
    }, 0);

    return () => window.clearTimeout(timer);
  }, [detail, sessionId, beginTurn, sendMessage]);

  const handleSend = useCallback(() => {
    const cleaned = draft.trim();
    if (!cleaned || isStreaming || confirmation.isBusy) return;
    clearError();
    confirmation.clearError();
    setDraft("");
    beginTurn(cleaned);
    void sendMessage(cleaned);
  }, [draft, isStreaming, confirmation, clearError, beginTurn, sendMessage]);

  const handleSyncHistory = useCallback(() => {
    clearError();
    void reload().then((fresh) => {
      if (fresh && fresh.session.id === sessionId) {
        hydratedSessionRef.current = sessionId;
        hydrateFromHistory(fresh.messages);
      }
    });
  }, [clearError, reload, sessionId, hydrateFromHistory]);

  const handleRequestMcpRefresh = useCallback(
    (customPrompt?: string) => {
      if (isStreaming || confirmation.isBusy) return;
      clearPreview();
      confirmation.clearError();
      const prompt = customPrompt ?? CHECKOUT_PREVIEW_PROMPT;
      beginTurn(prompt);
      void sendMessage(prompt);
    },
    [isStreaming, confirmation, clearPreview, beginTurn, sendMessage],
  );

  // Handle in-session checkout handoff from PreviewModal without spawning a duplicate session.
  useEffect(() => {
    function onRequestCheckoutPreview() {
      handleRequestMcpRefresh(CHECKOUT_PREVIEW_PROMPT);
    }
    window.addEventListener(REQUEST_CHECKOUT_PREVIEW_EVENT, onRequestCheckoutPreview);
    return () => {
      window.removeEventListener(
        REQUEST_CHECKOUT_PREVIEW_EVENT,
        onRequestCheckoutPreview,
      );
    };
  }, [handleRequestMcpRefresh]);

  const handleRetryOrphanMessage = useCallback(
    (text: string) => {
      if (isStreaming || confirmation.isBusy) return;
      clearError();
      confirmation.clearError();
      beginTurn(text);
      void sendMessage(text);
    },
    [isStreaming, confirmation, clearError, beginTurn, sendMessage],
  );

  if (loading && !detail) {
    return <LoadingState label="Loading conversation…" />;
  }

  if (error || !detail) {
    return (
      <div className="space-y-4">
        <ErrorState
          title={notFound ? "Conversation not found" : "Unable to load conversation"}
          message={error ?? "Conversation details are unavailable."}
          onRetry={notFound ? undefined : () => void reload()}
        />
        <Link href="/chat">
          <Button variant="secondary" size="sm">
            Back to assistant
          </Button>
        </Link>
      </div>
    );
  }

  const cartVersionMatches =
    !activePreview || !cart || cart.version === activePreview.cartVersion;
  const canConfirmInline = Boolean(
    authStatus === "authenticated" &&
      activePreview &&
      activePreview.source === "mcp" &&
      previewStatus === "valid" &&
      cartVersionMatches &&
      !isStreaming &&
      !confirmation.isBusy,
  );
  const showInlineMcpPreview = Boolean(
    activePreview && activePreview.source === "mcp" && previewStatus !== "idle",
  );
  const showPersistedAwaitingBanner =
    !showInlineMcpPreview &&
    !confirmation.placedOrder &&
    (detail.session.consent_state === "AWAITING_CONFIRMATION" ||
      detail.session.consent_state === "AWAITING_HIGH_VALUE_CONFIRMATION") &&
    Boolean(detail.pending_preview);
  const orphanUserMessage =
    !loading &&
    !isStreaming &&
    !confirmation.isBusy &&
    !streamError &&
    !showInlineMcpPreview &&
    !showPersistedAwaitingBanner &&
    !confirmation.placedOrder
      ? findOrphanTrailingUserMessage(messages)
      : null;

  const activeTrackedOrder =
    (detail.last_order_id
      ? orderTracking.trackedOrders.find((o) => o.orderId === detail.last_order_id)
      : undefined) ??
    orderTracking.trackedOrders[orderTracking.trackedOrders.length - 1];
  const headerStatus = getEffectiveSessionStatus(
    detail.session.consent_state,
    activeTrackedOrder?.status,
  );

  return (
    <div className="flex min-h-[calc(100vh-14rem)] flex-col gap-4 lg:h-[calc(100vh-7rem)] lg:min-h-0">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
        <div className="min-w-0">
          <h1 className="truncate text-lg font-semibold tracking-tight text-ink">
            {detail.session.title.trim() || "Untitled conversation"}
          </h1>
          <div className="mt-0.5 flex flex-wrap items-center gap-2 font-mono text-[11px] text-ink-subtle">
            <Badge
              tone={
                headerStatus === "DELIVERED"
                  ? "success"
                  : headerStatus === "CANCELLED"
                    ? "danger"
                    : "neutral"
              }
              className="font-mono text-[10px]"
            >
              {headerStatus}
            </Badge>
            <span>turn {detail.session.turn}</span>
          </div>
        </div>
        <Link href="/chat">
          <Button variant="ghost" size="sm">
            New chat
          </Button>
        </Link>
      </header>

      <MessageList
        messages={messages}
        onSelectPrompt={(prompt) => setDraft(prompt)}
        composerDisabled={isStreaming || confirmation.isBusy}
      />

      {confirmation.placedOrder ? (
        <div className="shrink-0">
          <OrderSuccessCard
            order={confirmation.placedOrder}
            liveStatus={
              orderTracking.trackedOrders.find(
                (o) => o.orderId === confirmation.placedOrder?.order_id,
              )?.status
            }
          />
        </div>
      ) : null}

      {orderTracking.trackedOrders.length > 0 ? (
        <div className="max-h-[38vh] shrink-0 space-y-2.5 overflow-y-auto">
          {orderTracking.trackedOrders.map((tracked) => (
            <OrderStatusCard
              key={`${sessionId}-${tracked.orderId}`}
              order={tracked}
              onRefresh={(oid) => void orderTracking.refreshOrder(oid)}
              onCancel={(oid) => void orderTracking.cancelOrder(oid)}
            />
          ))}
        </div>
      ) : null}

      {confirmation.errorMessage ? (
        <div className="shrink-0">
          <OrderPlacementError
            phase={confirmation.phase}
            message={confirmation.errorMessage}
            code={confirmation.errorCode}
            onRefreshPreview={() => handleRequestMcpRefresh()}
            onDismiss={confirmation.clearError}
          />
        </div>
      ) : null}

      {showInlineMcpPreview && activePreview ? (
        <div className="max-h-[50vh] shrink-0 overflow-y-auto rounded-xl">
          <PreviewCard
            preview={activePreview}
            status={previewStatus}
            remainingSeconds={previewRemaining}
            invalidReason={previewInvalidReason}
            refreshing={previewStatus === "loading" || isStreaming}
            onRefresh={() => handleRequestMcpRefresh()}
            onEditCart={() => {
              clearPreview();
              confirmation.clearError();
            }}
            confirmAction={
              detail.session.consent_state === "AWAITING_HIGH_VALUE_CONFIRMATION" ? (
                <ConfirmOrderButton
                  disabled={isStreaming || confirmation.isBusy || previewStatus !== "valid"}
                  loading={confirmation.isBusy}
                  label="Review Second Confirmation"
                  onConfirm={() => confirmation.openExistingHighValue(detail.pending_preview)}
                />
              ) : (
                <ConfirmOrderButton
                  disabled={!canConfirmInline}
                  loading={confirmation.isBusy}
                  label="Confirm Order"
                  onConfirm={() => void confirmation.submitConfirm()}
                />
              )
            }
          />
        </div>
      ) : null}

      {showPersistedAwaitingBanner ? (
        <div className="shrink-0">
          <OrderConfirmationStatus
            consentState={detail.session.consent_state}
            pendingPreview={detail.pending_preview}
            busy={confirmation.isBusy || isStreaming}
            onConfirm={() => void confirmation.submitConfirm()}
            onOpenHighValue={() => confirmation.openExistingHighValue(detail.pending_preview)}
            onRequestFreshPreview={() => handleRequestMcpRefresh()}
          />
        </div>
      ) : null}

      {orphanUserMessage ? (
        <div
          role="alert"
          className="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-xl border border-warning-border bg-warning-soft px-4 py-3 text-xs text-warning"
        >
          <div className="min-w-0">
            <p className="font-semibold text-ink">
              Your last message didn&apos;t receive a reply
            </p>
            <p className="mt-0.5 text-ink-muted">
              The previous response may have been interrupted or timed out. Check your
              cart or orders before retrying if it involved an order action.
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleSyncHistory}
            >
              Sync history
            </Button>
            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={() => handleRetryOrphanMessage(orphanUserMessage.text)}
            >
              Retry message
            </Button>
          </div>
        </div>
      ) : null}

      {streamError ? (
        <ChatErrorState
          message={streamError}
          onSyncHistory={handleSyncHistory}
          onDismiss={clearError}
        />
      ) : null}

      <div className="shrink-0">
        <Composer
          value={draft}
          onChange={setDraft}
          onSubmit={handleSend}
          disabled={isStreaming || confirmation.isBusy}
          submitting={isStreaming}
        />
      </div>

      <HighValueConfirmationDialog
        open={confirmation.highValueDialogOpen}
        preview={confirmation.highValuePreview ?? detail.pending_preview}
        totalFallback={activePreview?.total ?? null}
        loading={confirmation.isBusy}
        onConfirm={() => void confirmation.submitConfirm({ isHighValueSecondStep: true })}
        onCancel={confirmation.dismissHighValueDialog}
      />
    </div>
  );
}
