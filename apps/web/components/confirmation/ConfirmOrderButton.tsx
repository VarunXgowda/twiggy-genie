"use client";

import { Button } from "@/components/ui/Button";

export interface ConfirmOrderButtonProps {
  disabled: boolean;
  loading: boolean;
  label?: string;
  onConfirm: () => void;
}

export function ConfirmOrderButton({
  disabled,
  loading,
  label = "Confirm Order",
  onConfirm,
}: ConfirmOrderButtonProps) {
  return (
    <div className="space-y-1.5">
      <Button
        type="button"
        variant="primary"
        size="lg"
        className="w-full"
        disabled={disabled}
        loading={loading}
        onClick={onConfirm}
      >
        {label}
      </Button>
      <p className="text-[11px] leading-snug text-ink-subtle">
        Clicking {label} authorizes placing this order using the server-validated
        preview above.
      </p>
    </div>
  );
}
