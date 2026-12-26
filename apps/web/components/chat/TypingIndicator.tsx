export interface TypingIndicatorProps {
  label?: string;
}

export function TypingIndicator({ label = "Thinking…" }: TypingIndicatorProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="inline-flex items-center gap-2 text-xs text-ink-subtle"
    >
      <span
        aria-hidden="true"
        className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-border-strong border-t-accent"
      />
      <span>{label}</span>
    </div>
  );
}
