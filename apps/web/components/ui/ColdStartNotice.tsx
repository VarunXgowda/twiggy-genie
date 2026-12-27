"use client";

import { useEffect, useState } from "react";

export interface ColdStartNoticeProps {
  active: boolean;
  delayMs?: number;
  message?: string;
}

/**
 * Displays a helpful notice only if an auth/startup request stays pending past
 * `delayMs` (default 3s), matching Render Free cold-start expectations.
 */
export function ColdStartNotice({
  active,
  delayMs = 3000,
  message = "Starting the server — this can take up to a minute after idle time. Thanks for waiting.",
}: ColdStartNoticeProps) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (!active) {
      setVisible(false);
      return;
    }
    const timer = window.setTimeout(() => {
      setVisible(true);
    }, delayMs);
    return () => window.clearTimeout(timer);
  }, [active, delayMs]);

  if (!visible) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-center gap-2.5 rounded-lg border border-warning-border bg-warning-soft px-3 py-2.5 text-xs text-warning"
    >
      <span
        aria-hidden="true"
        className="h-3.5 w-3.5 shrink-0 animate-spin rounded-full border-2 border-warning/40 border-t-warning"
      />
      <span>{message}</span>
    </div>
  );
}
