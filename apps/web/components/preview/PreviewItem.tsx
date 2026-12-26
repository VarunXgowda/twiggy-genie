import type { SafeOrderPreviewItem } from "@/lib/types";

export interface PreviewItemProps {
  item: SafeOrderPreviewItem;
}

export function PreviewItem({ item }: PreviewItemProps) {
  return (
    <li className="flex items-start justify-between gap-3 py-2.5 text-sm">
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium text-ink">{item.name}</p>
        <p className="mt-0.5 font-mono text-xs text-ink-subtle">
          {item.quantity} × ₹{item.unit_price}
        </p>
      </div>
      <span className="shrink-0 font-mono text-sm font-semibold text-ink">
        ₹{item.line_total}
      </span>
    </li>
  );
}
