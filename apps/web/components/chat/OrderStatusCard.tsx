"use client";

import Link from "next/link";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { cn } from "@/components/ui/cn";
import { AlertCircleIcon, CheckCircleIcon } from "@/components/ui/Icons";
import type { TrackedOrderEntry } from "@/hooks/useOrderStatusInChat";
import {
  getOrderStatusLabel,
  getOrderStepIndex,
  isCancellableStatus,
  ORDER_LIFECYCLE_STEPS,
} from "@/lib/order-tracking";

export interface OrderStatusCardProps {
  order: TrackedOrderEntry;
  onRefresh: (orderId: string) => void;
  onCancel: (orderId: string) => void;
}

function statusTone(status: string): BadgeTone {
  switch (status) {
    case "DELIVERED":
      return "success";
    case "CANCELLED":
      return "danger";
    case "OUT_FOR_DELIVERY":
    case "PREPARING":
      return "warning";
    default:
      return "accent";
  }
}

export function OrderStatusCard({
  order,
  onRefresh,
  onCancel,
}: OrderStatusCardProps) {
  const isCancelled = order.status === "CANCELLED";
  const currentStepIdx = getOrderStepIndex(order.status);
  const canCancel = isCancellableStatus(order.status) && !order.cancelling;

  return (
    <Card
      aria-label={`Live status for order ${order.orderId}`}
      className={cn(
        isCancelled
          ? "border-danger-border bg-danger-soft/20"
          : order.status === "DELIVERED"
            ? "border-success-border bg-success-soft/25"
            : "border-border bg-surface",
      )}
    >
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
              <span className="break-all font-mono text-xs text-ink">{order.orderId}</span>
              <Badge tone={statusTone(order.status)}>{order.status}</Badge>
              {order.streaming ? (
                <Badge tone="neutral" className="font-mono text-[10px]">
                  Live
                </Badge>
              ) : order.reconnecting ? (
                <Badge tone="warning" className="font-mono text-[10px]">
                  Reconnecting…
                </Badge>
              ) : null}
            </CardTitle>
          </div>
          <Link
            href={`/orders/${encodeURIComponent(order.orderId)}`}
            className="shrink-0 text-xs font-medium text-accent hover:underline"
          >
            Details →
          </Link>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 text-xs">
        {!isCancelled ? (
          <ol
            aria-label="Order progress"
            className="grid grid-cols-5 gap-1.5"
          >
            {ORDER_LIFECYCLE_STEPS.map((step, idx) => {
              const reached = currentStepIdx >= idx;
              return (
                <li key={step} className="flex flex-col items-center gap-1 text-center">
                  <span
                    aria-current={currentStepIdx === idx ? "step" : undefined}
                    className={cn(
                      "h-2 w-full rounded-full transition-colors",
                      reached ? "bg-accent" : "bg-border",
                    )}
                  />
                  <span
                    className={cn(
                      "hidden truncate text-[10px] font-medium sm:block",
                      reached ? "text-ink" : "text-ink-subtle",
                    )}
                  >
                    {step === "OUT_FOR_DELIVERY"
                      ? "On way"
                      : step.charAt(0) + step.slice(1).toLowerCase()}
                  </span>
                </li>
              );
            })}
          </ol>
        ) : null}

        <ul aria-label="Order status updates" className="space-y-1.5">
          {order.history.map((ev) => (
            <li
              key={`${order.orderId}-${ev.status}`}
              className="flex items-center justify-between gap-2 rounded-lg border border-border bg-paper px-2.5 py-1.5"
            >
              <span className="flex min-w-0 items-center gap-1.5 text-ink">
                {ev.status === "CANCELLED" ? (
                  <AlertCircleIcon size={13} className="shrink-0 text-danger" />
                ) : (
                  <CheckCircleIcon
                    size={13}
                    className={cn(
                      "shrink-0",
                      ev.status === "DELIVERED" ? "text-success" : "text-accent",
                    )}
                  />
                )}
                <span className="truncate font-medium">
                  {getOrderStatusLabel(ev.status)}
                </span>
              </span>
              {ev.at ? (
                <span className="shrink-0 font-mono text-[10px] text-ink-subtle">
                  {new Date(ev.at).toLocaleTimeString()}
                </span>
              ) : null}
            </li>
          ))}
        </ul>

        {order.streamError ? (
          <p className="text-[11px] text-warning">{order.streamError}</p>
        ) : null}

        {order.cancelError ? (
          <p role="alert" className="text-[11px] text-danger">
            {order.cancelError}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-2">
          {isCancellableStatus(order.status) ? (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!canCancel}
              onClick={() => onCancel(order.orderId)}
            >
              {order.cancelling ? "Cancelling…" : "Cancel order"}
            </Button>
          ) : null}

          {order.disconnected ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => onRefresh(order.orderId)}
            >
              Refresh status
            </Button>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
