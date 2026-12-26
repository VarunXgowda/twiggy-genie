"use client";

import { useEffect, useRef } from "react";
import type { ChatUiMessage } from "@/lib/sse-types";
import { ChatEmptyState } from "./ChatEmptyState";
import { MessageBubble } from "./MessageBubble";

export interface MessageListProps {
  messages: ChatUiMessage[];
  onSelectPrompt?: (prompt: string) => void;
  composerDisabled?: boolean;
}

const NEAR_BOTTOM_THRESHOLD_PX = 96;

export function MessageList({
  messages,
  onSelectPrompt,
  composerDisabled = false,
}: MessageListProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const shouldAutoScrollRef = useRef(true);

  function handleScroll() {
    const el = containerRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    shouldAutoScrollRef.current = distanceFromBottom <= NEAR_BOTTOM_THRESHOLD_PX;
  }

  useEffect(() => {
    if (shouldAutoScrollRef.current && bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages]);

  return (
    <div
      ref={containerRef}
      onScroll={handleScroll}
      role="log"
      aria-live="polite"
      aria-label="Conversation messages"
      className="min-h-0 flex-1 space-y-5 overflow-y-auto px-0.5 py-2"
    >
      {messages.length === 0 ? (
        <ChatEmptyState
          onSelectPrompt={onSelectPrompt}
          disabled={composerDisabled}
        />
      ) : (
        messages.map((msg) => <MessageBubble key={msg.id} message={msg} />)
      )}
      <div ref={bottomRef} aria-hidden="true" />
    </div>
  );
}
