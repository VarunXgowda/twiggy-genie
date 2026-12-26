"use client";

import Link from "next/link";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/Card";
import { CheckCircleIcon } from "@/components/ui/Icons";
import type { OrderResponse } from "@/lib/types";

export interface OrderSuccessCardProps {
  order: OrderResponse;
  liveStatus?: string;
}

export function OrderSuccessCard({ order, liveStatus }: OrderSuccessCardProps) {
  const displayStatus = liveStatus ?? order.status;
  const addressText = [
    typeof order.address?.address === "string" ? order.address.address : "",
    typeof order.address?.city === "string" ? order.address.city : "",
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <Card className="border-success-border bg-success-soft/40">
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <CheckCircleIcon size={18} className="shrink-0 text-success" />
            <CardTitle className="text-base text-ink">Order placed</CardTitle>
          </div>
          <Badge tone={displayStatus === "CANCELLED" ? "danger" : "success"}>
            {displayStatus}
          </Badge>
        </div>
        <CardDescription className="break-all font-mono text-xs text-ink-muted">
          {order.order_id} · {order.restaurant_id}
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-3 text-sm">
        <ul className="divide-y divide-border/80">
          {order.items.map((item) => (
            <li
              key={item.dish_id}
              className="flex items-center justify-between gap-2 py-1.5"
            >
              <span className="truncate text-ink">
                {item.quantity} × {item.name}
              </span>
              <span className="shrink-0 font-mono font-medium text-ink">
                ₹{item.line_total}
              </span>
            </li>
          ))}
        </ul>

        <div className="space-y-1 border-t border-border pt-2.5">
          <div className="flex items-center justify-between text-ink-muted">
            <span>Estimated ETA</span>
            <span className="font-mono">{order.eta_minutes} min</span>
          </div>
          {addressText ? (
            <div className="flex items-start justify-between gap-3 text-ink-muted">
              <span>Delivery</span>
              <span className="text-right text-xs text-ink">{addressText}</span>
            </div>
          ) : null}
          <div className="flex items-center justify-between pt-1 text-base font-semibold text-ink">
            <span>Total</span>
            <span className="font-mono">₹{order.total}</span>
          </div>
        </div>

        <div className="pt-1">
          <Link href={`/orders/${encodeURIComponent(order.order_id)}`}>
            <Button type="button" variant="primary" size="md" className="w-full">
              Track order
            </Button>
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}
