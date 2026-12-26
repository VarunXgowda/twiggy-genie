import { Badge } from "@/components/ui/Badge";
import { cn } from "@/components/ui/cn";
import type { ChatUiMessage, SseExcludedCounts } from "@/lib/sse-types";
import { RestaurantCard } from "./RestaurantCard";
import { ToolTrace } from "./ToolTrace";
import { TypingIndicator } from "./TypingIndicator";

export interface MessageBubbleProps {
  message: ChatUiMessage;
}

function formatExcludedSummary(counts: SseExcludedCounts): string {
  const parts: string[] = [];
  if (counts.diet) parts.push(`${counts.diet} diet`);
  if (counts.allergen) parts.push(`${counts.allergen} allergen`);
  if (counts.price) parts.push(`${counts.price} price`);
  if (counts.eta) parts.push(`${counts.eta} ETA`);
  if (counts.spice) parts.push(`${counts.spice} spice`);
  if (counts.veg_only) parts.push(`${counts.veg_only} veg-only`);
  return parts.join(" · ");
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const isUser = message.role === "user";

  if (isUser) {
    return (
      <article className="flex justify-end" aria-label="Your message">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm border border-orange-200 bg-accent-soft px-4 py-2.5 text-sm text-ink shadow-[0_1px_2px_rgba(28,25,23,0.03)] sm:max-w-[75%]">
          <p className="whitespace-pre-wrap break-words">{message.text}</p>
        </div>
      </article>
    );
  }

  return (
    <article className="flex justify-start" aria-label="Twiggy Genie message">
      <div className="w-full min-w-0 max-w-[95%] space-y-2.5 sm:max-w-[90%]">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-ink">Twiggy Genie</span>
          {message.status === "error" && message.errorCode ? (
            <Badge tone="danger" className="font-mono text-[10px]">
              {message.errorCode}
            </Badge>
          ) : null}
        </div>

        {message.toolTraces.length > 0 ? (
          <ToolTrace traces={message.toolTraces} />
        ) : null}

        {message.structuredCards.map((block, blockIdx) => (
          <div key={`${message.id}-cards-${blockIdx}`} className="space-y-2.5">
            {block.groups.length > 0 ? (
              <div className="grid gap-2.5 sm:grid-cols-1">
                {block.groups.map((group, groupIdx) => (
                  <RestaurantCard
                    key={
                      group.restaurant.restaurant_id ??
                      `${group.restaurant.name ?? "restaurant"}-${groupIdx}`
                    }
                    restaurant={group.restaurant}
                    dishes={group.dishes}
                  />
                ))}
              </div>
            ) : null}

            {block.excludedCounts ? (
              <p className="font-mono text-[11px] text-ink-subtle">
                Filtered out: {formatExcludedSummary(block.excludedCounts)}
              </p>
            ) : null}

            {typeof block.hiddenUnsafeCount === "number" &&
            block.hiddenUnsafeCount > 0 ? (
              <p className="font-mono text-[11px] text-ink-subtle">
                Hidden unsafe dishes: {block.hiddenUnsafeCount}
              </p>
            ) : null}
          </div>
        ))}

        <div
          className={cn(
            "rounded-2xl rounded-tl-sm border px-4 py-3 text-sm",
            message.status === "error"
              ? "border-danger-border bg-danger-soft text-danger"
              : "border-border bg-surface text-ink shadow-[0_1px_2px_rgba(28,25,23,0.03)]",
          )}
        >
          {message.text ? (
            <p className="whitespace-pre-wrap break-words leading-relaxed">
              {message.text}
            </p>
          ) : message.status === "streaming" ? (
            <TypingIndicator
              label={
                message.toolTraces.some((t) => t.status === "running")
                  ? "Checking backend commerce tools…"
                  : "Drafting response…"
              }
            />
          ) : null}

          {message.text && message.status === "streaming" ? (
            <div className="mt-2">
              <TypingIndicator label="Streaming…" />
            </div>
          ) : null}
        </div>
      </div>
    </article>
  );
}
