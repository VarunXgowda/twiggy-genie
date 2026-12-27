"use client";

import { useEffect, useRef, type FormEvent, type KeyboardEvent } from "react";
import { Button } from "@/components/ui/Button";
import { SendIcon } from "@/components/ui/Icons";

export const MAX_CHAT_MESSAGE_LENGTH = 2000;

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  disabled?: boolean;
  submitting?: boolean;
  placeholder?: string;
}

export function Composer({
  value,
  onChange,
  onSubmit,
  disabled = false,
  submitting = false,
  placeholder = "Ask for dishes, menus, or dietary-safe recommendations…",
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 168)}px`;
  }, [value]);

  const trimmedLength = value.trim().length;
  const overLimit = value.length > MAX_CHAT_MESSAGE_LENGTH;
  const canSubmit = !disabled && !submitting && trimmedLength > 0 && !overLimit;

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (canSubmit) {
        onSubmit();
      }
    }
  }

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSubmit) {
      onSubmit();
    }
  }

  return (
    <form
      onSubmit={handleFormSubmit}
      className="rounded-xl border border-border-strong bg-surface p-2 shadow-[0_1px_3px_rgba(28,25,23,0.05)] focus-within:border-accent"
    >
      <label htmlFor="chat-composer" className="sr-only">
        Message Twiggy Genie
      </label>
      <textarea
        ref={textareaRef}
        id="chat-composer"
        rows={1}
        value={value}
        disabled={disabled || submitting}
        maxLength={MAX_CHAT_MESSAGE_LENGTH}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={placeholder}
        className="max-h-[168px] min-h-[40px] w-full resize-none bg-transparent px-2 py-2 text-sm text-ink placeholder:text-ink-subtle focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
      />
      <div className="flex items-center justify-between gap-2 border-t border-border/70 px-1 pt-2">
        <p className="text-[11px] text-ink-subtle">
          <span className="hidden sm:inline">Enter to send · Shift+Enter for newline</span>
          {value.length > 1600 ? (
            <span className="ml-2 font-mono">
              {value.length}/{MAX_CHAT_MESSAGE_LENGTH}
            </span>
          ) : null}
        </p>
        <Button
          type="submit"
          size="sm"
          loading={submitting}
          disabled={!canSubmit}
          aria-label="Send message"
          className="disabled:border-border-strong disabled:bg-surface-subtle disabled:text-ink-subtle disabled:opacity-100"
        >
          <SendIcon size={14} />
          Send
        </Button>
      </div>
    </form>
  );
}
