"use client";

import { MessageSquareIcon } from "@/components/ui/Icons";

const SUGGESTED_PROMPTS = [
  "Find spicy vegetarian food under ₹300 in Bengaluru.",
  "Show South Indian restaurants open right now.",
  "What is currently in my cart?",
] as const;

export interface ChatEmptyStateProps {
  onSelectPrompt?: (prompt: string) => void;
  disabled?: boolean;
}

export function ChatEmptyState({
  onSelectPrompt,
  disabled = false,
}: ChatEmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border-strong bg-surface/70 px-6 py-10 text-center">
      <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-border bg-accent-soft text-accent">
        <MessageSquareIcon size={18} />
      </div>
      <h2 className="text-base font-semibold tracking-tight text-ink">
        What would you like to eat?
      </h2>
      <p className="mt-1 max-w-md text-sm text-ink-muted">
        Ask Twiggy Genie to search safe dishes, inspect restaurant menus, or check your
        saved constraints. Every result is grounded in real backend MCP tool calls.
      </p>

      {onSelectPrompt ? (
        <div className="mt-5 flex max-w-lg flex-wrap justify-center gap-2">
          {SUGGESTED_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={disabled}
              onClick={() => onSelectPrompt(prompt)}
              className="rounded-lg border border-border-strong bg-surface px-3 py-1.5 text-left text-xs font-medium text-ink-muted transition-colors hover:border-accent hover:bg-accent-soft hover:text-accent disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
            >
              {prompt}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
