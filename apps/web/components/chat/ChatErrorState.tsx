"use client";

import { AlertCircleIcon } from "@/components/ui/Icons";
import { Button } from "@/components/ui/Button";

export interface ChatErrorStateProps {
  message: string;
  onSyncHistory?: () => void;
  onDismiss?: () => void;
}

export function ChatErrorState({
  message,
  onSyncHistory,
  onDismiss,
}: ChatErrorStateProps) {
  return (
    <div
      role="alert"
      className="flex items-start justify-between gap-3 rounded-xl border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger"
    >
      <div className="flex min-w-0 items-start gap-2.5">
        <AlertCircleIcon size={16} className="mt-0.5 shrink-0" />
        <div className="min-w-0">
          <p className="font-medium">Unable to complete response</p>
          <p className="mt-0.5 text-xs text-red-800">{message}</p>
          <p className="mt-1 text-xs text-red-700">
            Completed messages were kept. Requests are not replayed automatically —
            review the thread before sending another message.
          </p>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {onSyncHistory ? (
          <Button variant="secondary" size="sm" onClick={onSyncHistory}>
            Sync history
          </Button>
        ) : null}
        {onDismiss ? (
          <Button variant="ghost" size="sm" onClick={onDismiss}>
            Dismiss
          </Button>
        ) : null}
      </div>
    </div>
  );
}
