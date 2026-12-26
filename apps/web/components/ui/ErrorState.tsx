"use client";

import { Button } from "./Button";
import { cn } from "./cn";

export interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  className?: string;
}

export function ErrorState({
  title = "Something went wrong",
  message,
  onRetry,
  retryLabel = "Try again",
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn(
        "rounded-xl border border-danger-border bg-danger-soft px-4 py-4 text-sm text-danger",
        className,
      )}
    >
      <p className="font-semibold">{title}</p>
      <p className="mt-1 text-red-800">{message}</p>
      {onRetry ? (
        <div className="mt-3">
          <Button variant="secondary" size="sm" onClick={onRetry}>
            {retryLabel}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
