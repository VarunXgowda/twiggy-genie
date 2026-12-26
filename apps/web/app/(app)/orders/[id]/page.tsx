"use client";

import { useCallback } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/Card";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { useOrderStatus } from "@/hooks/useOrderStatus";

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

export default function OrderDetailsPage() {
  const params = useParams<{ id: string }>();
  const orderId = typeof params.id === "string" ? params.id : "";
  const { invalidateSession } = useAuth();

  const handleUnauthorized = useCallback(() => {
    invalidateSession(`/orders/${orderId}`);
  }, [invalidateSession, orderId]);

  const { order, loading, error, notFound, streaming, reload } = useOrderStatus(
    orderId,
    handleUnauthorized,
  );

  if (loading && !order) {
    return <LoadingState label="Loading order status…" />;
  }

  if (error || !order) {
    return (
      <div className="space-y-4">
        <ErrorState
          title={notFound ? "Order not found" : "Unable to load order"}
          message={error ?? "Order details are unavailable."}
          onRetry={notFound ? undefined : () => void reload()}
        />
        <Link href="/orders">
          <Button variant="secondary" size="sm">
            Back to orders
          </Button>
        </Link>
      </div>
    );
  }

  const addressText = [
    typeof order.address?.address === "string" ? order.address.address : "",
    typeof order.address?.city === "string" ? order.address.city : "",
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <Badge tone={statusTone(order.status)}>{order.status}</Badge>
            {streaming ? (
              <Badge tone="neutral" className="font-mono text-[10px]">
                Live updates
              </Badge>
            ) : null}
          </div>
          <h1 className="break-all font-mono text-xl font-semibold tracking-tight text-ink">
            {order.order_id}
          </h1>
          <p className="mt-1 text-xs text-ink-subtle">
            Restaurant {order.restaurant_id} · Placed{" "}
            {new Date(order.placed_at).toLocaleString()}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={() => void reload()}>
            Refresh
          </Button>
          <Link href="/orders">
            <Button variant="secondary" size="sm">
              Back to orders
            </Button>
          </Link>
        </div>
      </div>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Order summary</CardTitle>
          <CardDescription>
            Estimated delivery time: <span className="font-mono">{order.eta_minutes} min</span>
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <ul className="divide-y divide-border text-sm">
            {order.items.map((item) => (
              <li
                key={item.dish_id}
                className="flex items-start justify-between gap-3 py-2.5"
              >
                <div className="min-w-0">
                  <p className="truncate font-medium text-ink">{item.name}</p>
                  <p className="font-mono text-xs text-ink-subtle">
                    {item.quantity} × ₹{item.unit_price}
                  </p>
                </div>
                <span className="shrink-0 font-mono font-semibold text-ink">
                  ₹{item.line_total}
                </span>
              </li>
            ))}
          </ul>

          <div className="flex items-center justify-between border-t border-border pt-3 text-base font-semibold text-ink">
            <span>Total</span>
            <span className="font-mono">₹{order.total}</span>
          </div>

          {addressText ? (
            <div className="rounded-lg border border-border bg-paper px-3 py-2 text-xs">
              <p className="font-medium text-ink">Delivery address</p>
              <p className="mt-0.5 text-ink-muted">{addressText}</p>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Status timeline</CardTitle>
          <CardDescription>
            Authoritative lifecycle transitions streamed from the backend.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="space-y-3" aria-label="Order status timeline">
            {order.history.map((event, idx) => (
              <li
                key={`${event.status}-${event.at}-${idx}`}
                className="flex items-center justify-between gap-3 rounded-lg border border-border bg-paper px-3 py-2 text-sm"
              >
                <Badge tone={statusTone(event.status)}>{event.status}</Badge>
                <span className="font-mono text-xs text-ink-subtle">
                  {new Date(event.at).toLocaleTimeString()}
                </span>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
    </div>
  );
}
