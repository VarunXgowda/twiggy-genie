"use client";

import Link from "next/link";
import { Badge } from "@/components/ui/Badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { ShoppingBagIcon } from "@/components/ui/Icons";
import type { CartResponse } from "@/lib/types";

export interface SidePanelProps {
  cart: CartResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onNavigate?: () => void;
}

export function SidePanel({
  cart,
  loading,
  error,
  onRetry,
  onNavigate,
}: SidePanelProps) {
  const itemCount = cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  return (
    <div className="flex h-full flex-col bg-surface text-ink">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-4">
        <div className="flex items-center gap-2">
          <ShoppingBagIcon size={16} className="text-ink-muted" />
          <h2 className="text-sm font-semibold text-ink">Cart &amp; Context</h2>
        </div>
        <Badge tone="neutral" className="font-mono">
          {itemCount} {itemCount === 1 ? "item" : "items"}
        </Badge>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {loading ? <LoadingState compact label="Loading cart…" /> : null}

        {!loading && error ? (
          <ErrorState title="Cart unavailable" message={error} onRetry={onRetry} />
        ) : null}

        {!loading && !error && (!cart || cart.items.length === 0) ? (
          <EmptyState
            icon={<ShoppingBagIcon size={18} />}
            title="Your cart is empty"
            description="Read-only cart summary from GET /api/cart. Adding items and checkout confirmation arrive in the next phase."
          />
        ) : null}

        {!loading && !error && cart && cart.items.length > 0 ? (
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">
                {cart.restaurant?.name ?? "Active cart"}
              </CardTitle>
              <CardDescription className="font-mono text-xs">
                v{cart.version}
                {cart.eta_minutes !== null ? ` · ETA ${cart.eta_minutes} min` : ""}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2.5">
              <ul className="divide-y divide-border">
                {cart.items.map((item) => (
                  <li
                    key={item.dish_id}
                    className="flex items-start justify-between gap-3 py-2 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-ink">{item.name}</p>
                      <p className="font-mono text-xs text-ink-subtle">
                        {item.quantity} × ₹{item.unit_price}
                      </p>
                    </div>
                    <span className="shrink-0 font-mono text-sm font-medium text-ink">
                      ₹{item.line_total}
                    </span>
                  </li>
                ))}
              </ul>
              <div className="flex items-center justify-between border-t border-border pt-2.5 text-sm font-semibold">
                <span>Total</span>
                <span className="font-mono">₹{cart.total}</span>
              </div>
              {cart.warnings.length > 0 ? (
                <div className="rounded-lg border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning">
                  {cart.warnings.join(" ")}
                </div>
              ) : null}
            </CardContent>
          </Card>
        ) : null}

        <Card className="bg-paper">
          <CardHeader className="pb-2">
            <CardTitle className="text-xs font-semibold uppercase tracking-wider text-ink-subtle">
              Contextual panel
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs leading-relaxed text-ink-muted">
            <p>
              This side panel is read-only during Phase 8 Step 3. Cart mutations,
              order previews, and explicit order confirmation controls will be wired
              to the backend in a later step.
            </p>
            <Link
              href="/orders"
              onClick={onNavigate}
              className="inline-block font-medium text-accent hover:underline"
            >
              View order history →
            </Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
