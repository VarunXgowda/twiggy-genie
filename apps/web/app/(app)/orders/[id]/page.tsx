"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { CancelOrderModal } from "@/components/orders/CancelOrderModal";
import { OrderStepper } from "@/components/orders/OrderStepper";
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
import { Modal } from "@/components/ui/Modal";
import { useCart } from "@/hooks/useCart";
import { useOrderPreview } from "@/hooks/useOrderPreview";
import { useOrderStatus } from "@/hooks/useOrderStatus";
import { apiClient, ApiError } from "@/lib/api-client";
import {
  canOrderAgain,
  evaluateOrderAgainMenu,
  needsCartReplacement,
  type OrderAgainAddedItem,
  type OrderAgainEvaluation,
  type OrderAgainResult,
  type OrderAgainSkippedItem,
} from "@/lib/order-again";
import { isCancellableStatus } from "@/lib/order-tracking";
import { fetchRestaurantSummary } from "@/lib/restaurant-cache";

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

  const { cart, refreshCart } = useCart();
  const { requestPreview, status: previewStatus, modalOpen: previewModalOpen } =
    useOrderPreview();

  const [restaurantName, setRestaurantName] = useState<string | null>(null);
  const [cancelModalOpen, setCancelModalOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);

  const [reordering, setReordering] = useState(false);
  const [reorderError, setReorderError] = useState<string | null>(null);
  const [reorderResult, setReorderResult] = useState<OrderAgainResult | null>(null);
  const [pendingReplaceEval, setPendingReplaceEval] =
    useState<OrderAgainEvaluation | null>(null);

  const restaurantId = order?.restaurant_id ?? "";
  useEffect(() => {
    if (!restaurantId) return;
    let active = true;
    void fetchRestaurantSummary(restaurantId).then((summary) => {
      if (active && summary?.name) {
        setRestaurantName(summary.name);
      }
    });
    return () => {
      active = false;
    };
  }, [restaurantId]);

  async function handleConfirmCancel() {
    if (!order || cancelling) return;
    setCancelling(true);
    setCancelError(null);
    try {
      // Never mark cancelled optimistically — wait for authoritative backend confirmation.
      await apiClient.cancelOrder(order.order_id);
      setCancelModalOpen(false);
      await reload();
    } catch (err: unknown) {
      setCancelModalOpen(false);
      if (err instanceof ApiError && err.isUnauthorized) {
        handleUnauthorized();
        return;
      }
      setCancelError(
        err instanceof ApiError
          ? err.message
          : "Could not cancel this order. Please refresh status.",
      );
      // Reconcile actual authoritative status (e.g., race past ACCEPTED).
      await reload();
    } finally {
      setCancelling(false);
    }
  }

  async function executeOrderAgainAdd(
    evaluation: OrderAgainEvaluation,
    replaceExistingCart: boolean,
  ) {
    if (!order) return;
    setReordering(true);
    setReorderError(null);
    setPendingReplaceEval(null);

    const added: OrderAgainAddedItem[] = [];
    const skipped: OrderAgainSkippedItem[] = [...evaluation.skipped];
    const warningsSet = new Set<string>();
    let conflictRestaurantName: string | undefined;

    try {
      for (let i = 0; i < evaluation.eligible.length; i += 1) {
        const entry = evaluation.eligible[i];
        try {
          const updatedCart = await apiClient.mutateCartItem({
            dish_id: entry.dish.dish_id,
            quantity: entry.quantity,
            mode: "add",
            replace_cart: replaceExistingCart && i === 0,
          });
          for (const w of updatedCart.warnings) {
            warningsSet.add(w);
          }
          const serverItem = updatedCart.items.find(
            (ci) => ci.dish_id === entry.dish.dish_id,
          );
          const effectiveUnitPrice = serverItem?.unit_price ?? entry.newUnitPrice;
          added.push({
            dishId: entry.dish.dish_id,
            name: entry.dish.name,
            quantity: entry.quantity,
            oldUnitPrice: entry.oldUnitPrice,
            newUnitPrice: effectiveUnitPrice,
            priceChanged: effectiveUnitPrice !== entry.oldUnitPrice,
            warnings: serverItem?.warnings ?? [],
          });
        } catch (err: unknown) {
          if (err instanceof ApiError && err.code === "CART_RESTAURANT_CONFLICT") {
            conflictRestaurantName =
              cart?.restaurant?.name ?? "another restaurant";
            for (let j = i; j < evaluation.eligible.length; j += 1) {
              const rem = evaluation.eligible[j];
              skipped.push({
                dishId: rem.dish.dish_id,
                name: rem.dish.name,
                quantity: rem.quantity,
                reason: `Your cart currently holds items from ${conflictRestaurantName}.`,
              });
            }
            break;
          }
          const reason =
            err instanceof ApiError
              ? err.message
              : "Could not add this item right now.";
          skipped.push({
            dishId: entry.dish.dish_id,
            name: entry.dish.name,
            quantity: entry.quantity,
            reason,
          });
          if (
            err instanceof ApiError &&
            err.code === "RESTAURANT_CLOSED"
          ) {
            for (let j = i + 1; j < evaluation.eligible.length; j += 1) {
              const rem = evaluation.eligible[j];
              skipped.push({
                dishId: rem.dish.dish_id,
                name: rem.dish.name,
                quantity: rem.quantity,
                reason: `${evaluation.restaurantName} is currently closed.`,
              });
            }
            break;
          }
        }
      }

      if (added.length > 0) {
        await refreshCart({ silent: false });
      }
      setReorderResult({
        restaurantId: order.restaurant_id,
        restaurantName: evaluation.restaurantName,
        added,
        skipped,
        warnings: Array.from(warningsSet),
        conflictRestaurantName,
      });
    } finally {
      setReordering(false);
    }
  }

  async function handleOrderAgainClick() {
    if (!order || reordering) return;
    setReordering(true);
    setReorderError(null);
    setReorderResult(null);
    try {
      const menu = await apiClient.getRestaurantMenu(order.restaurant_id, {
        limit: 100,
      });
      const evaluation = evaluateOrderAgainMenu(order.items, menu);

      if (evaluation.restaurantClosed) {
        setReorderResult({
          restaurantId: order.restaurant_id,
          restaurantName: evaluation.restaurantName,
          added: [],
          skipped: evaluation.skipped,
          warnings: [],
        });
        setReordering(false);
        return;
      }

      if (evaluation.eligible.length === 0) {
        setReorderResult({
          restaurantId: order.restaurant_id,
          restaurantName: evaluation.restaurantName,
          added: [],
          skipped: evaluation.skipped,
          warnings: [],
        });
        setReordering(false);
        return;
      }

      if (needsCartReplacement(cart, order.restaurant_id)) {
        setPendingReplaceEval(evaluation);
        setReordering(false);
        return;
      }

      await executeOrderAgainAdd(evaluation, false);
    } catch (err: unknown) {
      if (err instanceof ApiError && err.isUnauthorized) {
        handleUnauthorized();
        return;
      }
      setReorderError(
        err instanceof ApiError
          ? err.message
          : "Could not revalidate this menu right now. Please try again.",
      );
      setReordering(false);
    }
  }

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
  const restaurantLabel = restaurantName ?? `Restaurant ${order.restaurant_id}`;
  const canCancel = isCancellableStatus(order.status) && !cancelling;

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
          <h1 className="text-xl font-semibold tracking-tight text-ink">
            {restaurantLabel}
          </h1>
          <p className="mt-1 text-xs text-ink-subtle">
            <span className="break-all font-mono">{order.order_id}</span> · Placed{" "}
            {new Date(order.placed_at).toLocaleString()}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {canOrderAgain(order.status) ? (
            <Button
              type="button"
              variant="primary"
              size="sm"
              loading={reordering}
              disabled={reordering || cancelling}
              onClick={() => void handleOrderAgainClick()}
            >
              Order again
            </Button>
          ) : null}
          {isCancellableStatus(order.status) ? (
            <Button
              type="button"
              variant="danger"
              size="sm"
              disabled={!canCancel}
              onClick={() => {
                setCancelError(null);
                setCancelModalOpen(true);
              }}
            >
              Cancel order
            </Button>
          ) : null}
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

      {cancelError ? (
        <div
          role="alert"
          className="rounded-xl border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger"
        >
          {cancelError}
        </div>
      ) : null}

      {reorderError ? (
        <div
          role="alert"
          className="rounded-[12px] border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger"
        >
          {reorderError}
        </div>
      ) : null}

      {reorderResult ? (
        <Card
          role="status"
          className={
            reorderResult.added.length > 0
              ? "border-success-border bg-success-soft/40"
              : "border-warning-border bg-warning-soft/50"
          }
        >
          <CardHeader className="pb-2">
            <div className="flex items-start justify-between gap-2">
              <div>
                <CardTitle className="text-base">
                  {reorderResult.added.length > 0
                    ? `Added ${reorderResult.added.reduce((s, i) => s + i.quantity, 0)} item(s) to your cart`
                    : "No items were added"}
                </CardTitle>
                <CardDescription className="text-xs">
                  Checked live availability, prices, and your dietary settings at{" "}
                  {reorderResult.restaurantName}. Review and confirm before placing any order.
                </CardDescription>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setReorderResult(null)}
              >
                Dismiss
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-3 pt-1 text-xs">
            {reorderResult.added.length > 0 ? (
              <ul className="space-y-1.5">
                {reorderResult.added.map((item) => (
                  <li
                    key={item.dishId}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-success-border bg-surface px-3 py-2"
                  >
                    <span className="font-medium text-ink">
                      {item.quantity} × {item.name}
                    </span>
                    <span className="tabular-nums text-ink">
                      ₹{item.newUnitPrice} each
                      {item.priceChanged ? (
                        <span className="ml-1.5 rounded-full bg-saffron-soft px-2 py-0.5 text-[10px] font-semibold text-warning">
                          was ₹{item.oldUnitPrice}
                        </span>
                      ) : null}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}

            {reorderResult.skipped.length > 0 ? (
              <div className="space-y-1.5">
                <p className="font-semibold text-warning">
                  Skipped items ({reorderResult.skipped.length})
                </p>
                <ul className="space-y-1">
                  {reorderResult.skipped.map((item) => (
                    <li
                      key={`${item.dishId}-${item.reason}`}
                      className="rounded-[8px] border border-warning-border bg-surface px-3 py-2 text-ink-muted"
                    >
                      <span className="font-medium text-ink">{item.name}</span> —{" "}
                      {item.reason}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {reorderResult.warnings.length > 0 ? (
              <p className="rounded-[8px] border border-warning-border bg-warning-soft px-3 py-2 text-warning">
                {reorderResult.warnings.join(" ")}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              {reorderResult.added.length > 0 ? (
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  loading={previewStatus === "loading" && !previewModalOpen}
                  onClick={() => void requestPreview({ openModal: true })}
                >
                  Review &amp; Checkout
                </Button>
              ) : null}
              <Link href={`/restaurants/${encodeURIComponent(reorderResult.restaurantId)}`}>
                <Button type="button" variant="secondary" size="sm">
                  View restaurant menu
                </Button>
              </Link>
            </div>
          </CardContent>
        </Card>
      ) : null}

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
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Live progress</CardTitle>
          <CardDescription>
            Authoritative order lifecycle updates.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <OrderStepper status={order.status} history={order.history} />
        </CardContent>
      </Card>

      <CancelOrderModal
        open={cancelModalOpen}
        orderId={order.order_id}
        restaurantLabel={restaurantLabel}
        cancelling={cancelling}
        onConfirm={() => void handleConfirmCancel()}
        onClose={() => setCancelModalOpen(false)}
      />

      <Modal
        open={pendingReplaceEval !== null}
        onClose={() => setPendingReplaceEval(null)}
        title="Replace your current cart?"
        description={
          pendingReplaceEval
            ? `Your cart already has items from ${cart?.restaurant?.name ?? "another restaurant"}. Ordering again from ${pendingReplaceEval.restaurantName} will replace those items.`
            : undefined
        }
      >
        <div className="flex items-center justify-end gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => setPendingReplaceEval(null)}
          >
            Keep current cart
          </Button>
          <Button
            type="button"
            variant="primary"
            size="sm"
            loading={reordering}
            onClick={() => {
              if (pendingReplaceEval) {
                void executeOrderAgainAdd(pendingReplaceEval, true);
              }
            }}
          >
            Replace cart &amp; add items
          </Button>
        </div>
      </Modal>
    </div>
  );
}
