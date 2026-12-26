"use client";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import type { PendingPreviewSummary } from "@/lib/types";

export interface OrderConfirmationStatusProps {
  consentState: string;
  pendingPreview: PendingPreviewSummary | null;
  busy: boolean;
  onConfirm: () => void;
  onOpenHighValue: () => void;
  onRequestFreshPreview: () => void;
}

export function OrderConfirmationStatus({
  consentState,
  pendingPreview,
  busy,
  onConfirm,
  onOpenHighValue,
  onRequestFreshPreview,
}: OrderConfirmationStatusProps) {
  if (consentState === "AWAITING_HIGH_VALUE_CONFIRMATION" && pendingPreview) {
    return (
      <div
        role="status"
        className="space-y-3 rounded-xl border border-warning-border bg-warning-soft px-4 py-3 text-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Badge tone="warning">Awaiting high-value confirmation</Badge>
          <span className="font-mono font-semibold text-ink">
            ₹{pendingPreview.total.toLocaleString("en-IN")}
          </span>
        </div>
        <p className="text-xs text-amber-900">
          Your first approval was recorded for this order (above ₹2,000). A separate
          second approval is required before placement.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="primary"
            size="sm"
            loading={busy}
            disabled={busy}
            onClick={onOpenHighValue}
          >
            Review second confirmation
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={busy}
            onClick={onRequestFreshPreview}
          >
            Refresh preview
          </Button>
        </div>
      </div>
    );
  }

  if (consentState === "AWAITING_CONFIRMATION" && pendingPreview) {
    return (
      <div
        role="status"
        className="space-y-3 rounded-xl border border-orange-200 bg-accent-soft px-4 py-3 text-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Badge tone="accent">Awaiting confirmation</Badge>
          <span className="font-mono font-semibold text-ink">
            ₹{pendingPreview.total.toLocaleString("en-IN")}
          </span>
        </div>
        <p className="text-xs text-ink-muted">
          A server-validated preview (cart v{pendingPreview.cart_version}) is pending
          your approval. Click Confirm Order to authorize placement.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="primary"
            size="sm"
            loading={busy}
            disabled={busy}
            onClick={onConfirm}
          >
            Confirm Order
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={busy}
            onClick={onRequestFreshPreview}
          >
            Refresh preview
          </Button>
        </div>
      </div>
    );
  }

  return null;
}
