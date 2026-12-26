"use client";

import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { useOrderPreview } from "@/hooks/useOrderPreview";
import { PreviewCard } from "./PreviewCard";
import { PreviewError } from "./PreviewError";

export function PreviewModal() {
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

  const refreshing = status === "loading";

  return (
    <Modal
      open={modalOpen}
      onClose={closeModal}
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
          onRefresh={() => void requestPreview({ openModal: true })}
          onEditCart={closeModal}
          consentNotice={
            preview.source === "cart"
              ? "To confirm and place an order securely without exposing confirmation IDs to the browser, ask Twiggy Genie to preview your order in chat and click Confirm Order there."
              : undefined
          }
        />
      ) : null}
    </Modal>
  );
}
