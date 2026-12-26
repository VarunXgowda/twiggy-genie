"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { cn } from "@/components/ui/cn";
import {
  AlertCircleIcon,
  CheckCircleIcon,
  ChevronDownIcon,
} from "@/components/ui/Icons";
import type { LiveToolTraceEntry } from "@/lib/sse-types";

export interface ToolTraceProps {
  traces: LiveToolTraceEntry[];
}

function ToolTraceRow({ entry }: { entry: LiveToolTraceEntry }) {
  const [expanded, setExpanded] = useState(false);
  const hasDetails =
    Boolean(entry.errorCode) ||
    (entry.safeArgs && Object.keys(entry.safeArgs).length > 0) ||
    (entry.safeResultMeta && Object.keys(entry.safeResultMeta).length > 0);

  return (
    <div className="rounded-lg border border-border bg-surface text-xs">
      <button
        type="button"
        aria-expanded={hasDetails ? expanded : undefined}
        onClick={() => {
          if (hasDetails) setExpanded((prev) => !prev);
        }}
        className={cn(
          "flex w-full items-center justify-between gap-2 px-3 py-2 text-left",
          hasDetails ? "cursor-pointer hover:bg-surface-subtle/60" : "cursor-default",
        )}
      >
        <span className="flex min-w-0 items-center gap-2">
          {entry.status === "running" ? (
            <span
              aria-hidden="true"
              className="h-3.5 w-3.5 shrink-0 animate-spin rounded-full border-2 border-border-strong border-t-accent"
            />
          ) : entry.status === "completed" ? (
            <CheckCircleIcon size={14} className="shrink-0 text-success" />
          ) : (
            <AlertCircleIcon size={14} className="shrink-0 text-danger" />
          )}
          <span className="truncate font-medium text-ink">{entry.summary}</span>
        </span>

        <span className="flex shrink-0 items-center gap-1.5">
          {entry.errorCode ? (
            <Badge tone="danger" className="font-mono text-[10px]">
              {entry.errorCode}
            </Badge>
          ) : null}
          {hasDetails ? (
            <ChevronDownIcon
              size={14}
              className={cn(
                "text-ink-subtle transition-transform",
                expanded && "rotate-180",
              )}
            />
          ) : null}
        </span>
      </button>

      {expanded && hasDetails ? (
        <div className="space-y-2 border-t border-border bg-paper px-3 py-2 font-mono text-[11px] text-ink-muted">
          <div>
            <span className="text-ink-subtle">tool: </span>
            <span className="text-ink">{entry.name}</span>
          </div>
          {entry.safeArgs && Object.keys(entry.safeArgs).length > 0 ? (
            <div>
              <span className="text-ink-subtle">filters: </span>
              <span className="break-all text-ink">{JSON.stringify(entry.safeArgs)}</span>
            </div>
          ) : null}
          {entry.safeResultMeta && Object.keys(entry.safeResultMeta).length > 0 ? (
            <div>
              <span className="text-ink-subtle">summary: </span>
              <span className="break-all text-ink">
                {JSON.stringify(entry.safeResultMeta)}
              </span>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function ToolTrace({ traces }: ToolTraceProps) {
  if (traces.length === 0) return null;
  return (
    <div className="space-y-1.5" aria-label="Tool execution trace">
      {traces.map((entry) => (
        <ToolTraceRow key={entry.id} entry={entry} />
      ))}
    </div>
  );
}
