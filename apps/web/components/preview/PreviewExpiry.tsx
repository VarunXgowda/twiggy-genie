"use client";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import type { PreviewStatus } from "@/lib/types";

export interface PreviewExpiryProps {
  status: PreviewStatus;
  remainingSeconds: number | null;
  invalidReason: string | null;
  refreshing: boolean;
  onRefresh: () => void;
}

function formatCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, totalSeconds);
  const minutes = Math.floor(clamped / 60);
  const seconds = clamped % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function PreviewExpiry({
  status,
  remainingSeconds,
  invalidReason,
  refreshing,
  onRefresh,
}: PreviewExpiryProps) {
  if (status === "expired" || status === "invalidated") {
    return (
      <div
        role="alert"
        className="space-y-2.5 rounded-lg border border-danger-border bg-danger-soft px-3 py-2.5 text-xs text-danger"
      >
        <div className="flex items-center justify-between gap-2">
          <Badge tone="danger">
            {status === "expired" ? "Expired" : "Out of date"}
          </Badge>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            loading={refreshing}
            onClick={onRefresh}
          >
            Refresh preview
          </Button>
        </div>
        <p className="text-red-800">
          {invalidReason ??
            "This preview is no longer valid. Refresh to review current server-calculated totals."}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-paper px-3 py-2 text-xs">
      <div className="flex items-center gap-2">
        <Badge tone={remainingSeconds !== null && remainingSeconds <= 60 ? "warning" : "success"}>
          Preview valid
        </Badge>
        {remainingSeconds !== null ? (
          <span className="font-mono text-ink-muted" aria-live="polite">
            Expires in {formatCountdown(remainingSeconds)}
          </span>
        ) : null}
      </div>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        loading={refreshing}
        onClick={onRefresh}
      >
        Refresh
      </Button>
    </div>
  );
}
