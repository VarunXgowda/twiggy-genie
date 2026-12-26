"use client";

import Link from "next/link";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { AlertCircleIcon } from "@/components/ui/Icons";
import type { ConfirmationUiPhase } from "@/hooks/useOrderConfirmation";

export interface OrderPlacementErrorProps {
  phase: ConfirmationUiPhase;
  message: string;
  code: string | null;
  onRefreshPreview?: () => void;
  onDismiss?: () => void;
}

export function OrderPlacementError({
  phase,
  message,
  code,
  onRefreshPreview,
  onDismiss,
}: OrderPlacementErrorProps) {
  const isUncertain = phase === "uncertain";
  const needsFreshPreview = phase === "expired" || phase === "invalidated";

  return (
    <div
      role="alert"
      className={
        isUncertain
          ? "space-y-2.5 rounded-xl border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning"
          : "space-y-2.5 rounded-xl border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger"
      }
    >
      <div className="flex items-start gap-2.5">
        <AlertCircleIcon size={16} className="mt-0.5 shrink-0" />
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-semibold">
              {isUncertain
                ? "Order status unconfirmed"
                : needsFreshPreview
                  ? "Preview no longer valid"
                  : "Could not place order"}
            </p>
            {code ? (
              <Badge
                tone={isUncertain ? "warning" : "danger"}
                className="font-mono text-[10px]"
              >
                {code}
              </Badge>
            ) : null}
          </div>
          <p className="mt-1 text-xs">{message}</p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {isUncertain ? (
          <Link href="/orders">
            <Button type="button" variant="secondary" size="sm">
              Check order history
            </Button>
          </Link>
        ) : null}
        {needsFreshPreview && onRefreshPreview ? (
          <Button type="button" variant="secondary" size="sm" onClick={onRefreshPreview}>
            Generate fresh preview
          </Button>
        ) : null}
        {onDismiss ? (
          <Button type="button" variant="ghost" size="sm" onClick={onDismiss}>
            Dismiss
          </Button>
        ) : null}
      </div>
    </div>
  );
}
