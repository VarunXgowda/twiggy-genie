"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { ChevronRightIcon, PackageIcon } from "@/components/ui/Icons";
import { apiClient, ApiError } from "@/lib/api-client";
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
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadOrders = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiClient.listOrders({ limit: 20, signal });
      setOrders(response.orders);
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
          Select any order to view live lifecycle updates streamed from the backend.
        </p>
      </div>

      {loading ? <LoadingState label="Loading orders…" /> : null}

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
          description="Once orders are placed through the confirmed checkout flow, they will appear here newest-first."
        />
      ) : null}

      {!loading && !error && orders.length > 0 ? (
        <div className="space-y-3">
          {orders.map((order) => (
            <Link key={order.order_id} href={`/orders/${encodeURIComponent(order.order_id)}`} className="block">
              <Card className="transition-colors hover:border-border-strong">
                <CardHeader className="flex-row items-center justify-between gap-3 pb-2">
                  <div className="min-w-0">
                    <CardTitle className="truncate font-mono text-sm">
                      {order.order_id}
                    </CardTitle>
                    <p className="mt-0.5 text-xs text-ink-subtle">
                      Restaurant {order.restaurant_id} ·{" "}
                      {new Date(order.placed_at).toLocaleString()}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge tone={statusTone(order.status)}>{order.status}</Badge>
                    <ChevronRightIcon size={16} className="text-ink-subtle" />
                  </div>
                </CardHeader>
                <CardContent className="flex items-center justify-between pt-0 text-sm">
                  <span className="text-ink-muted">
                    {order.items.reduce((sum, item) => sum + item.quantity, 0)} item(s) · ETA{" "}
                    {order.eta_minutes} min
                  </span>
                  <span className="font-mono font-semibold text-ink">₹{order.total}</span>
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  );
}
