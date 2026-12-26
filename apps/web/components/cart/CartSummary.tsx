import type { CartResponse } from "@/lib/types";

export interface CartSummaryProps {
  cart: CartResponse;
  itemCount: number;
}

export function CartSummary({ cart, itemCount }: CartSummaryProps) {
  return (
    <div className="space-y-2 border-t border-border pt-3 text-sm">
      <div className="flex items-center justify-between text-ink-muted">
        <span>Items</span>
        <span className="font-mono">{itemCount}</span>
      </div>
      <div className="flex items-center justify-between text-ink-muted">
        <span>Subtotal</span>
        <span className="font-mono">₹{cart.subtotal}</span>
      </div>
      {cart.eta_minutes !== null ? (
        <div className="flex items-center justify-between text-ink-muted">
          <span>Estimated ETA</span>
          <span className="font-mono">{cart.eta_minutes} min</span>
        </div>
      ) : null}
      {cart.eta ? (
        <p className="font-mono text-[10px] text-ink-subtle">
          {cart.eta.distance_km.toFixed(1)} km · {cart.eta.travel_minutes}m travel +{" "}
          {cart.eta.prep_minutes}m prep
        </p>
      ) : null}
      <div className="flex items-center justify-between border-t border-border pt-2.5 text-base font-semibold text-ink">
        <span>Total</span>
        <span className="font-mono">₹{cart.total}</span>
      </div>
    </div>
  );
}
