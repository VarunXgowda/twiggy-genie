import { Badge } from "@/components/ui/Badge";
import type { SafeOrderPreview } from "@/lib/types";

export interface PreviewSummaryProps {
  preview: SafeOrderPreview;
}

export function PreviewSummary({ preview }: PreviewSummaryProps) {
  return (
    <div className="space-y-2 border-t border-border pt-3 text-sm">
      <div className="flex items-center justify-between text-ink-muted">
        <span>Item subtotal</span>
        <span className="font-mono">₹{preview.subtotal}</span>
      </div>

      <div className="flex items-center justify-between text-ink-muted">
        <span>Delivery &amp; taxes</span>
        <span className="font-mono text-success">Included (₹0)</span>
      </div>

      {preview.etaMinutes !== null ? (
        <div className="flex items-center justify-between text-ink-muted">
          <span>Estimated delivery time</span>
          <span className="font-mono">{preview.etaMinutes} min</span>
        </div>
      ) : null}

      <div className="flex items-center justify-between border-t border-border pt-2.5 text-base font-semibold text-ink">
        <span>Total</span>
        <span className="font-mono">₹{preview.total}</span>
      </div>

      {preview.requiresHighValueConfirmation ? (
        <div
          role="status"
          className="rounded-lg border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning"
        >
          <div className="flex items-center gap-2 font-semibold">
            <Badge tone="warning">High-value order</Badge>
            <span>Above ₹2,000 threshold</span>
          </div>
          <p className="mt-1">
            Orders above ₹2,000 require a second explicit confirmation before placement.
          </p>
        </div>
      ) : null}
    </div>
  );
}
