"use client";

import { useState } from "react";
import Link from "next/link";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { ShoppingBagIcon } from "@/components/ui/Icons";
import { useOrderPreview } from "@/hooks/useOrderPreview";
import { isCartItemBusy, isPreviewButtonLoading } from "@/lib/chat-utils";
import { isValidRestaurantId } from "@/lib/catalog-utils";
import { CartBadge } from "./CartBadge";
import { useCartContext } from "./CartContext";
import { CartItem } from "./CartItem";
import { CartSummary } from "./CartSummary";

export interface CartPanelProps {
  onNavigate?: () => void;
}

export function CartPanel({ onNavigate }: CartPanelProps) {
  const {
    cart,
    itemCount,
    loading,
    mutating,
    mutatingDishId,
    error,
    refreshCart,
    setItemQuantity,
    removeItem,
    clearCart,
    clearError,
  } = useCartContext();

  const { requestPreview, status: previewStatus, modalOpen } = useOrderPreview();
  const [clearModalOpen, setClearModalOpen] = useState(false);

  async function handleReviewOrder() {
    if (!cart || cart.items.length === 0 || mutating) return;
    onNavigate?.();
    await requestPreview({ openModal: true });
  }

  async function handleConfirmClear() {
    await clearCart();
    setClearModalOpen(false);
  }

  return (
    <div className="flex h-full flex-col bg-surface text-ink">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-4">
        <div className="flex items-center gap-2">
          <ShoppingBagIcon size={16} className="text-ink-muted" />
          <h2 className="text-sm font-semibold text-ink">Your Cart</h2>
        </div>
        <CartBadge count={itemCount} />
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {error ? (
          <ErrorState
            title="Cart notice"
            message={error}
            onRetry={() => {
              clearError();
              void refreshCart();
            }}
            retryLabel="Refresh cart"
          />
        ) : null}

        {loading && !cart ? <LoadingState compact label="Loading cart…" /> : null}

        {!loading && !error && (!cart || cart.items.length === 0) ? (
          <EmptyState
            icon={<ShoppingBagIcon size={18} />}
            title="Your cart is empty"
            description="Add a dish from any recommendation card or ask Twiggy Genie to update your cart."
          />
        ) : null}

        {cart && cart.items.length > 0 ? (
          <Card>
            <CardHeader className="pb-2">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <CardTitle className="truncate text-sm">
                    {cart.restaurant && isValidRestaurantId(cart.restaurant.restaurant_id) ? (
                      <Link
                        href={`/restaurants/${encodeURIComponent(cart.restaurant.restaurant_id)}`}
                        onClick={onNavigate}
                        className="hover:text-accent hover:underline"
                      >
                        {cart.restaurant.name}
                      </Link>
                    ) : (
                      (cart.restaurant?.name ?? "Active cart")
                    )}
                  </CardTitle>
                  <CardDescription className="truncate text-xs">
                    {[cart.restaurant?.cuisine, cart.restaurant?.city]
                      .filter(Boolean)
                      .join(" · ") || null}
                  </CardDescription>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {cart.restaurant ? (
                    <Badge tone={cart.restaurant.is_open ? "success" : "danger"}>
                      {cart.restaurant.is_open ? "Open" : "Closed"}
                    </Badge>
                  ) : null}
                  <Badge tone="neutral" className="font-mono text-[10px]">
                    v{cart.version}
                  </Badge>
                </div>
              </div>
            </CardHeader>

            <CardContent className="space-y-3 pt-1">
              <ul className="divide-y divide-border">
                {cart.items.map((item) => {
                  const busy = isCartItemBusy(mutating, mutatingDishId, item.dish_id);
                  return (
                    <CartItem
                      key={item.dish_id}
                      item={item}
                      busy={busy}
                      onIncrease={() =>
                        void setItemQuantity(item.dish_id, item.quantity + 1)
                      }
                      onDecrease={() =>
                        void setItemQuantity(item.dish_id, Math.max(0, item.quantity - 1))
                      }
                      onRemove={() => void removeItem(item.dish_id)}
                    />
                  );
                })}
              </ul>

              {cart.warnings.length > 0 ? (
                <div
                  role="status"
                  className="rounded-lg border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning"
                >
                  {cart.warnings.join(" ")}
                </div>
              ) : null}

              <CartSummary cart={cart} itemCount={itemCount} />

              <div className="space-y-2 border-t border-border pt-3">
                <Button
                  type="button"
                  variant="primary"
                  size="md"
                  className="w-full"
                  loading={isPreviewButtonLoading(previewStatus, modalOpen)}
                  disabled={mutating || cart.items.length === 0}
                  onClick={() => void handleReviewOrder()}
                >
                  Review &amp; Checkout
                </Button>
                <div className="flex items-center justify-end">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={mutating}
                    onClick={() => setClearModalOpen(true)}
                    className="text-danger hover:bg-danger-soft hover:text-danger"
                  >
                    Clear cart
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        ) : null}

        <Card className="bg-paper">
          <CardHeader className="pb-2">
            <CardTitle className="text-xs font-semibold uppercase tracking-wider text-ink-subtle">
              Server-priced cart
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs leading-relaxed text-ink-muted">
            <p>
              Totals, ETAs, and dietary checks are calculated server-side. Click
              Review &amp; Checkout to preview your order and proceed to explicit
              confirmation.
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

      <Modal
        open={clearModalOpen}
        onClose={() => setClearModalOpen(false)}
        title="Clear cart?"
        description="This removes all items and session restrictions from your active cart."
      >
        <div className="flex items-center justify-end gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setClearModalOpen(false)}
          >
            Keep items
          </Button>
          <Button
            variant="danger"
            size="sm"
            loading={mutating}
            onClick={() => void handleConfirmClear()}
          >
            Clear cart
          </Button>
        </div>
      </Modal>
    </div>
  );
}
