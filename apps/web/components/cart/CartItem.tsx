"use client";

import { Badge } from "@/components/ui/Badge";
import { MinusIcon, PlusIcon, TrashIcon } from "@/components/ui/Icons";
import { VegMark } from "@/components/ui/VegMark";
import type { CartItemResponse } from "@/lib/types";
import { MAX_CART_ITEM_QUANTITY } from "./CartContext";

export interface CartItemProps {
  item: CartItemResponse;
  busy: boolean;
  onIncrease: () => void;
  onDecrease: () => void;
  onRemove: () => void;
}

export function CartItem({
  item,
  busy,
  onIncrease,
  onDecrease,
  onRemove,
}: CartItemProps) {
  const canIncrease = !busy && item.quantity < MAX_CART_ITEM_QUANTITY;

  return (
    <li className="space-y-2 py-3">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-start gap-2">
          <VegMark type={item.veg_type} className="mt-1 shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-ink">{item.name}</p>
            <p className="mt-0.5 text-xs tabular-nums text-ink-subtle">
              ₹{item.unit_price} each
            </p>
          </div>
        </div>
        <span className="shrink-0 text-sm font-bold tabular-nums text-ink">
          ₹{item.line_total}
        </span>
      </div>

      {item.warnings.length > 0 ? (
        <div className="rounded-md border border-warning-border bg-warning-soft px-2.5 py-1.5 text-[11px] text-warning">
          {item.warnings.join(" ")}
        </div>
      ) : null}

      <div className="flex items-center justify-between gap-2">
        <div
          role="group"
          aria-label={`Quantity controls for ${item.name}`}
          className="inline-flex items-center rounded-lg border border-border-strong bg-surface"
        >
          <button
            type="button"
            disabled={busy}
            onClick={onDecrease}
            aria-label={
              item.quantity <= 1
                ? `Decrease and remove ${item.name}`
                : `Decrease quantity of ${item.name}`
            }
            className="flex h-8 w-8 items-center justify-center text-ink-muted hover:bg-surface-subtle hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
          >
            <MinusIcon size={14} />
          </button>
          <span
            aria-live="polite"
            className="min-w-7 px-1 text-center font-mono text-xs font-semibold text-ink"
          >
            {item.quantity}
          </span>
          <button
            type="button"
            disabled={!canIncrease}
            onClick={onIncrease}
            aria-label={`Increase quantity of ${item.name}`}
            className="flex h-8 w-8 items-center justify-center text-ink-muted hover:bg-surface-subtle hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
          >
            <PlusIcon size={14} />
          </button>
        </div>

        <div className="flex items-center gap-2">
          {item.quantity >= MAX_CART_ITEM_QUANTITY ? (
            <Badge tone="neutral" className="font-mono text-[10px]">
              Max {MAX_CART_ITEM_QUANTITY}
            </Badge>
          ) : null}
          <button
            type="button"
            disabled={busy}
            onClick={onRemove}
            aria-label={`Remove ${item.name} from cart`}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-ink-subtle hover:bg-danger-soft hover:text-danger disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
          >
            <TrashIcon size={14} />
          </button>
        </div>
      </div>
    </li>
  );
}
