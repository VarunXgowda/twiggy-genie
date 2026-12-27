"use client";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";

export interface CancelOrderModalProps {
  open: boolean;
  orderId: string;
  restaurantLabel: string;
  cancelling: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

export function CancelOrderModal({
  open,
  orderId,
  restaurantLabel,
  cancelling,
  onConfirm,
  onClose,
}: CancelOrderModalProps) {
  return (
    <Modal
      open={open}
      onClose={() => {
        if (!cancelling) onClose();
      }}
      title="Cancel this order?"
      description="Cancellation succeeds only while the order is still PLACED or ACCEPTED."
    >
      <div className="space-y-4 text-sm text-ink-muted">
        <p>
          You are requesting to cancel{" "}
          <span className="font-mono text-xs text-ink">{orderId}</span> from{" "}
          <span className="font-medium text-ink">{restaurantLabel}</span>. The
          backend remains the authority and will confirm whether cancellation
          succeeded.
        </p>

        <div className="flex items-center justify-end gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={cancelling}
            onClick={onClose}
          >
            Keep order
          </Button>
          <Button
            type="button"
            variant="danger"
            size="sm"
            loading={cancelling}
            disabled={cancelling}
            onClick={onConfirm}
          >
            Confirm cancel
          </Button>
        </div>
      </div>
    </Modal>
  );
}
