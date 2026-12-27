"use client";

import { useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { ArrowRightIcon } from "@/components/ui/Icons";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { useOrderPreview } from "@/hooks/useOrderPreview";
import { apiClient, ApiError } from "@/lib/api-client";
import {
  notifySessionsChanged,
  requestInSessionCheckoutPreview,
  stashCheckoutPreviewIntent,
} from "@/lib/pending-message";
import { PreviewCard } from "./PreviewCard";
import { PreviewError } from "./PreviewError";

const ACTIVE_CHAT_SESSION_RE = /^\/chat\/([^/]+)$/;

export function PreviewModal() {
  const router = useRouter();
  const pathname = usePathname();
  const {
    preview,
    status,
    modalOpen,
    error,
    errorCode,
    invalidReason,
    remainingSeconds,
    requestPreview,
    closeModal,
  } = useOrderPreview();

  const [handoffBusy, setHandoffBusy] = useState(false);
  const [handoffError, setHandoffError] = useState<string | null>(null);
  const handoffLockRef = useRef(false);

  const refreshing = status === "loading";
  const canContinue = status === "valid" && Boolean(preview) && !handoffBusy;

  async function handleContinueToConfirm() {
    if (!canContinue || handoffLockRef.current) return;
    handoffLockRef.current = true;
    setHandoffBusy(true);
    setHandoffError(null);

    try {
      const inSession = ACTIVE_CHAT_SESSION_RE.test(pathname ?? "");
      if (inSession) {
        closeModal();
        requestInSessionCheckoutPreview();
        return;
      }

      const created = await apiClient.createChatSession({
        title: preview?.restaurantName
          ? `Checkout · ${preview.restaurantName}`.slice(0, 60)
          : "Order checkout",
      });
      stashCheckoutPreviewIntent(created.id);
      notifySessionsChanged();
      closeModal();
      router.push(`/chat/${created.id}`);
    } catch (err: unknown) {
      setHandoffError(
        err instanceof ApiError
          ? err.message
          : "Could not open checkout confirmation right now. Please try again.",
      );
    } finally {
      handoffLockRef.current = false;
      setHandoffBusy(false);
    }
  }

  return (
    <Modal
      open={modalOpen}
      onClose={() => {
        if (!handoffBusy) {
          setHandoffError(null);
          closeModal();
        }
      }}
      title="Order preview"
      description="Server-calculated snapshot before confirmation. Reviewing does not place an order."
      className="max-h-[88vh] max-w-lg overflow-y-auto"
    >
      {status === "loading" && !preview ? (
        <LoadingState compact label="Generating server preview…" />
      ) : null}

      {status === "error" && error ? (
        <PreviewError
          message={error}
          code={errorCode}
          onRetry={() => void requestPreview({ openModal: true })}
        />
      ) : null}

      {preview && status !== "error" ? (
        <PreviewCard
          preview={preview}
          status={status}
          remainingSeconds={remainingSeconds}
          invalidReason={invalidReason}
          refreshing={refreshing}
          onRefresh={() => {
            setHandoffError(null);
            void requestPreview({ openModal: true });
          }}
          onEditCart={() => {
            setHandoffError(null);
            closeModal();
          }}
          confirmAction={
            preview.source === "cart" ? (
              <div className="space-y-2">
                {handoffError ? (
                  <p role="alert" className="text-xs font-medium text-danger">
                    {handoffError}
                  </p>
                ) : null}
                <Button
                  type="button"
                  variant="primary"
                  size="lg"
                  className="w-full"
                  loading={handoffBusy}
                  disabled={!canContinue}
                  onClick={() => void handleContinueToConfirm()}
                >
                  Continue to Confirm Order
                  <ArrowRightIcon size={15} />
                </Button>
              </div>
            ) : undefined
          }
          consentNotice={
            preview.source === "cart"
              ? "Next step opens Genie to show the session-bound Confirm Order button without exposing confirmation IDs to the browser."
              : undefined
          }
        />
      ) : null}
    </Modal>
  );
}
