"use client";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { AlertCircleIcon } from "@/components/ui/Icons";

export interface PreviewErrorProps {
  message: string;
  code?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
}

export function PreviewError({
  message,
  code,
  onRetry,
  retryLabel = "Try again",
}: PreviewErrorProps) {
  return (
    <div
      role="alert"
      className="space-y-2.5 rounded-xl border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger"
    >
      <div className="flex items-start gap-2.5">
        <AlertCircleIcon size={16} className="mt-0.5 shrink-0" />
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-semibold">Unable to preview order</p>
            {code ? (
              <Badge tone="danger" className="font-mono text-[10px]">
                {code}
              </Badge>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-red-800">{message}</p>
        </div>
      </div>
      {onRetry ? (
        <div>
          <Button type="button" variant="secondary" size="sm" onClick={onRetry}>
            {retryLabel}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
