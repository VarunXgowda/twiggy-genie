"use client";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { useCartContext } from "./CartContext";

export function RestaurantConflictModal() {
  const { conflict, mutating, confirmReplaceCart, dismissConflict } = useCartContext();

  const currentLabel = conflict?.currentRestaurantName
    ? `${conflict.currentRestaurantName} (${conflict.currentRestaurantId})`
    : conflict?.currentRestaurantId || "another restaurant";
  const requestedLabel = conflict?.requestedRestaurantName
    ? `${conflict.requestedRestaurantName} (${conflict.requestedRestaurantId})`
    : conflict?.requestedRestaurantId || "this restaurant";

  return (
    <Modal
      open={Boolean(conflict)}
      onClose={dismissConflict}
      title="Replace your current cart?"
      description="Each cart can contain items from one restaurant at a time."
    >
      <div className="space-y-4 text-sm text-ink-muted">
        <p>
          Your cart currently has items from{" "}
          <span className="font-medium text-ink">{currentLabel}</span>. Adding{" "}
          <span className="font-medium text-ink">
            {conflict?.dishName ?? conflict?.dishId}
          </span>{" "}
          from <span className="font-medium text-ink">{requestedLabel}</span> will
          clear your existing items.
        </p>

        <div className="flex items-center justify-end gap-2">
          <Button
            variant="secondary"
            size="sm"
            disabled={mutating}
            onClick={dismissConflict}
          >
            Keep current cart
          </Button>
          <Button
            variant="primary"
            size="sm"
            loading={mutating}
            onClick={() => void confirmReplaceCart()}
          >
            Replace cart
          </Button>
        </div>
      </div>
    </Modal>
  );
}
