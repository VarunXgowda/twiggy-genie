import { cn } from "./cn";

export interface LoadingStateProps {
  label?: string;
  compact?: boolean;
  className?: string;
}

export function LoadingState({
  label = "Loading…",
  compact = false,
  className,
}: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "flex flex-col items-center justify-center gap-3 text-center text-ink-muted",
        compact ? "py-6" : "min-h-[200px] py-12",
        className,
      )}
    >
      <span
        aria-hidden="true"
        className="h-5 w-5 animate-spin rounded-full border-2 border-border-strong border-t-accent"
      />
      <p className="text-sm">{label}</p>
    </div>
  );
}
