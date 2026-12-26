"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { ChatEmptyState } from "@/components/chat/ChatEmptyState";
import { ChatErrorState } from "@/components/chat/ChatErrorState";
import { Composer } from "@/components/chat/Composer";
import { Badge } from "@/components/ui/Badge";
import { apiClient, ApiError } from "@/lib/api-client";
import {
  notifySessionsChanged,
  stashInitialSessionMessage,
} from "@/lib/pending-message";

export default function ChatIndexPage() {
  const router = useRouter();
  const { profile } = useAuth();
  const [draft, setDraft] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleStartConversation() {
    const cleaned = draft.trim();
    if (!cleaned || creating) return;
    setCreating(true);
    setError(null);
    try {
      const title = cleaned.slice(0, 60);
      const created = await apiClient.createChatSession({ title });
      stashInitialSessionMessage(created.id, cleaned);
      notifySessionsChanged();
      setDraft("");
      router.push(`/chat/${created.id}`);
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Could not start a new conversation. Please try again.",
      );
      setCreating(false);
    }
  }

  return (
    <div className="flex min-h-[calc(100vh-11rem)] flex-col justify-between gap-6 lg:h-[calc(100vh-3.5rem)] lg:min-h-0">
      <div className="space-y-6">
        <div>
          <Badge tone="neutral" className="mb-2 font-mono text-[11px] uppercase tracking-wider">
            Twiggy Genie Assistant
          </Badge>
          <h1 className="text-2xl font-semibold tracking-tight text-ink">
            Start a conversation
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            {profile
              ? `Active constraints: ${profile.city} · ${profile.diet}${
                  profile.allergens.length > 0
                    ? ` · excluding ${profile.allergens.join(", ")}`
                    : ""
                }${profile.default_budget ? ` · budget ₹${profile.default_budget}` : ""}.`
              : "Ask for meals, menus, or dietary-safe options."}
          </p>
        </div>

        <ChatEmptyState
          onSelectPrompt={(prompt) => setDraft(prompt)}
          disabled={creating}
        />

        {error ? (
          <ChatErrorState message={error} onDismiss={() => setError(null)} />
        ) : null}
      </div>

      <div className="shrink-0">
        <Composer
          value={draft}
          onChange={setDraft}
          onSubmit={() => void handleStartConversation()}
          disabled={creating}
          submitting={creating}
          placeholder="Example: Find spicy vegetarian food under ₹300 in Bengaluru."
        />
      </div>
    </div>
  );
}
