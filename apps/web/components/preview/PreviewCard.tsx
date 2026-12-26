"use client";

import type { ReactNode } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/Card";
import { cn } from "@/components/ui/cn";
import type { PreviewStatus, SafeOrderPreview } from "@/lib/types";
import { PreviewExpiry } from "./PreviewExpiry";
import { PreviewItem } from "./PreviewItem";
import { PreviewSummary } from "./PreviewSummary";

export interface PreviewCardProps {
  preview: SafeOrderPreview;
  status: PreviewStatus;
  remainingSeconds: number | null;
  invalidReason: string | null;
  refreshing?: boolean;
  onRefresh: () => void;
  onEditCart?: () => void;
  confirmAction?: ReactNode;
  consentNotice?: string;
  className?: string;
}

export function PreviewCard({
  preview,
  status,
  remainingSeconds,
  invalidReason,
  refreshing = false,
  onRefresh,
  onEditCart,
  confirmAction,
  consentNotice,
  className,
}: PreviewCardProps) {
  const isStale = status === "expired" || status === "invalidated";
  const formattedAddress = [preview.address.address, preview.address.city]
    .filter((part) => part && part.trim().length > 0)
    .join(", ");

  return (
    <Card
      className={cn(
        "overflow-hidden",
        isStale && "border-danger-border bg-surface/80",
        className,
      )}
    >
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <CardTitle className="truncate text-base">
              {preview.restaurantName}
            </CardTitle>
            <CardDescription className="text-xs">
              {[preview.restaurantCuisine, preview.restaurantCity]
                .filter(Boolean)
                .join(" · ") || "Order preview"}
            </CardDescription>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <Badge tone="neutral" className="font-mono text-[10px]">
              v{preview.cartVersion}
            </Badge>
            <Badge tone={preview.source === "mcp" ? "accent" : "neutral"} className="text-[10px]">
              {preview.source === "mcp" ? "Assistant preview" : "Cart preview"}
            </Badge>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4 pt-1">
        <PreviewExpiry
          status={status}
          remainingSeconds={remainingSeconds}
          invalidReason={invalidReason}
          refreshing={refreshing}
          onRefresh={onRefresh}
        />

        <ul className="divide-y divide-border" aria-label="Order preview items">
          {preview.items.map((item) => (
            <PreviewItem key={item.dish_id || item.name} item={item} />
          ))}
        </ul>

        <PreviewSummary preview={preview} />

        <div className="rounded-lg border border-border bg-paper px-3 py-2.5 text-xs">
          <p className="font-medium text-ink">Delivery details</p>
          <p className="mt-0.5 text-ink-muted">
            {formattedAddress || "City-level delivery estimate"}
          </p>
          {preview.etaBasis ? (
            <p className="mt-1 font-mono text-[10px] text-ink-subtle">
              ETA basis: {preview.etaBasis.replace(/_/g, " ")}
            </p>
          ) : null}
        </div>

        {preview.warnings.length > 0 ? (
          <div
            role="status"
            className="rounded-lg border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning"
          >
            {preview.warnings.join(" ")}
          </div>
        ) : null}

        <div className="space-y-3 border-t border-border pt-3">
          {confirmAction ? <div>{confirmAction}</div> : null}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[11px] text-ink-subtle">
              {consentNotice ??
                "Preview only — no order has been placed until you explicitly confirm."}
            </p>
            {onEditCart ? (
              <Button type="button" variant="secondary" size="sm" onClick={onEditCart}>
                Edit cart
              </Button>
            ) : null}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
