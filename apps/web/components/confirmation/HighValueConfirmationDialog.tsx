"use client";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import type { PendingPreviewSummary } from "@/lib/types";

export interface HighValueConfirmationDialogProps {
  open: boolean;
  preview: PendingPreviewSummary | null;
  totalFallback?: number | null;
  loading: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function HighValueConfirmationDialog({
  open,
  preview,
  totalFallback,
  loading,
  onConfirm,
  onCancel,
}: HighValueConfirmationDialogProps) {
  const displayTotal = preview?.total ?? totalFallback ?? null;

  return (
    <Modal
      open={open}
      onClose={loading ? () => {} : onCancel}
      title="Second confirmation required"
      description="Orders strictly above ₹2,000 require an extra deliberate approval before placement."
    >
      <div className="space-y-4">
        <div className="rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning">
          <div className="flex items-center justify-between gap-2">
            <Badge tone="warning">High-value order</Badge>
            {displayTotal !== null ? (
              <span className="font-mono text-lg font-semibold text-ink">
                ₹{displayTotal.toLocaleString("en-IN")}
              </span>
            ) : null}
          </div>
          <p className="mt-2 text-xs leading-relaxed text-amber-900">
            Your first approval was recorded, and no order has been placed yet. Please
            confirm once more to authorize placing this high-value order.
          </p>
        </div>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="secondary"
            size="md"
            disabled={loading}
            onClick={onCancel}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="primary"
            size="md"
            loading={loading}
            disabled={loading}
            onClick={onConfirm}
          >
            Confirm High-Value Order
          </Button>
        </div>
      </div>
    </Modal>
  );
}
