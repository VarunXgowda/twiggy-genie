"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { ChevronRightIcon, PackageIcon } from "@/components/ui/Icons";
import { OrderRowSkeleton } from "@/components/ui/Skeleton";
import { apiClient, ApiError } from "@/lib/api-client";
import { resolveRestaurantNameMap } from "@/lib/restaurant-cache";
import type { OrderResponse } from "@/lib/types";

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

export default function OrdersPage() {
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [restaurantNames, setRestaurantNames] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadOrders = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiClient.listOrders({ limit: 20, signal });
      setOrders(response.orders);
      if (response.orders.length > 0) {
        void resolveRestaurantNameMap(
          response.orders.map((o) => o.restaurant_id),
        ).then((map) => setRestaurantNames((prev) => ({ ...prev, ...map })));
      }
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(
        err instanceof ApiError ? err.message : "Could not load your orders.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadOrders(controller.signal);
    return () => controller.abort();
  }, [loadOrders]);

  return (
    <div className="space-y-6">
      <div>
        <Badge tone="neutral" className="mb-2 font-mono text-[11px] uppercase tracking-wider">
          Order history
        </Badge>
        <h1 className="text-2xl font-semibold tracking-tight text-ink">Orders</h1>
        <p className="mt-1 text-sm text-ink-muted">
          Track live order progress and view past meals.
        </p>
      </div>

      {loading ? <OrderRowSkeleton count={3} /> : null}

      {!loading && error ? (
        <ErrorState
          title="Could not load orders"
          message={error}
          onRetry={() => void loadOrders()}
        />
      ) : null}

      {!loading && !error && orders.length === 0 ? (
        <EmptyState
          icon={<PackageIcon size={20} />}
          title="No orders yet"
          description="Once you confirm and place an order, it will appear here with live status tracking."
          action={
            <Link href="/discover">
              <Button variant="primary" size="sm">
                Browse restaurants
              </Button>
            </Link>
          }
        />
      ) : null}

      {!loading && !error && orders.length > 0 ? (
        <div className="space-y-3">
          {orders.map((order) => {
            const restaurantLabel =
              restaurantNames[order.restaurant_id] ?? `Restaurant ${order.restaurant_id}`;
            return (
              <Link
                key={order.order_id}
                href={`/orders/${encodeURIComponent(order.order_id)}`}
                className="block"
              >
                <Card className="transition-colors hover:border-border-strong hover:bg-surface">
                  <CardHeader className="flex-row items-center justify-between gap-3 pb-2">
                    <div className="min-w-0">
                      <CardTitle className="truncate text-base">
                        {restaurantLabel}
                      </CardTitle>
                      <p className="mt-0.5 text-xs text-ink-subtle">
                        {new Date(order.placed_at).toLocaleString()} ·{" "}
                        <span className="font-mono text-[11px]">{order.order_id}</span>
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Badge tone={statusTone(order.status)}>{order.status}</Badge>
                      <ChevronRightIcon size={16} className="text-ink-subtle" />
                    </div>
                  </CardHeader>
                  <CardContent className="flex items-center justify-between pt-0 text-sm">
                    <span className="text-ink-muted tabular-nums">
                      {order.items.reduce((sum, item) => sum + item.quantity, 0)} item(s) · ETA{" "}
                      {order.eta_minutes} min
                    </span>
                    <span className="text-base font-bold tabular-nums text-ink">
                      ₹{order.total}
                    </span>
                  </CardContent>
                </Card>
              </Link>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
