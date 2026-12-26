import { cn } from "@/components/ui/cn";

export interface CartBadgeProps {
  count: number;
  variant?: "pill" | "overlay";
  className?: string;
}

export function CartBadge({
  count,
  variant = "pill",
  className,
}: CartBadgeProps) {
  if (variant === "overlay") {
    if (count <= 0) return null;
    return (
      <span
        aria-label={`${count} ${count === 1 ? "item" : "items"} in cart`}
        className={cn(
          "absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-accent px-1 font-mono text-[10px] font-semibold text-white",
          className,
        )}
      >
        {count}
      </span>
    );
  }

  return (
    <span
      aria-label={`${count} ${count === 1 ? "item" : "items"} in cart`}
      className={cn(
        "inline-flex items-center rounded-md border border-border bg-surface-subtle px-2 py-0.5 font-mono text-xs font-medium text-ink-muted",
        className,
      )}
    >
      {count} {count === 1 ? "item" : "items"}
    </span>
  );
}
