"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { Button } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { PlusIcon, UserIcon } from "@/components/ui/Icons";
import { apiClient, ApiError } from "@/lib/api-client";
import { formatConsentStateLabel } from "@/lib/chat-utils";
import type { ChatSessionSummaryResponse } from "@/lib/types";

export interface SessionSidebarProps {
  onNavigate?: () => void;
}

export function SessionSidebar({ onNavigate }: SessionSidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { status, user, email, profile } = useAuth();

  const [sessions, setSessions] = useState<ChatSessionSummaryResponse[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSessions = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiClient.listChatSessions({ limit: 25, signal });
      setSessions(response.sessions);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(
        err instanceof ApiError ? err.message : "Could not load conversation history.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (status !== "authenticated") return;
    const controller = new AbortController();
    void loadSessions(controller.signal);

    function handleSessionsChanged() {
      void loadSessions();
    }

    window.addEventListener("twiggy:sessions-changed", handleSessionsChanged);
    return () => {
      controller.abort();
      window.removeEventListener("twiggy:sessions-changed", handleSessionsChanged);
    };
  }, [status, pathname, loadSessions]);

  function handleNewSession() {
    onNavigate?.();
    router.push("/chat");
  }

  const displayName = profile?.name?.trim() || user?.email || email || "Account";

  return (
    <div className="flex h-full flex-col bg-surface text-ink">
      <div className="border-b border-border p-3">
        <Button
          variant="primary"
          size="md"
          className="w-full justify-start"
          onClick={handleNewSession}
        >
          <PlusIcon size={16} />
          New chat
        </Button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col px-3 pt-4">
        <div className="mb-2 flex items-center justify-between px-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
            Conversations
          </span>
          <span className="text-[11px] font-medium tabular-nums text-ink-subtle">
            {sessions.length}
          </span>
        </div>

        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pb-3">
          {loading && sessions.length === 0 ? (
            <p className="px-2 py-3 text-xs text-ink-subtle">Loading conversations…</p>
          ) : null}

          {error ? (
            <div className="rounded-[10px] border border-danger-border bg-danger-soft px-2.5 py-2 text-xs text-danger">
              <p>{error}</p>
              <button
                type="button"
                onClick={() => void loadSessions()}
                className="mt-1 font-medium underline cursor-pointer"
              >
                Retry
              </button>
            </div>
          ) : null}

          {!loading && !error && sessions.length === 0 ? (
            <p className="px-2 py-3 text-xs leading-relaxed text-ink-subtle">
              No saved chats yet. Ask Genie for a meal recommendation to start one.
            </p>
          ) : null}

          {sessions.map((session) => {
            const href = `/chat/${session.id}`;
            const active = pathname === href;
            const title = session.title.trim() || "Untitled conversation";
            return (
              <Link
                key={session.id}
                href={href}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "block rounded-[10px] border px-2.5 py-2 transition-colors",
                  active
                    ? "border-orange-200 bg-accent-soft"
                    : "border-transparent hover:border-border hover:bg-surface-subtle",
                )}
              >
                <p className="truncate text-sm font-medium text-ink">{title}</p>
                <p className="mt-0.5 flex items-center gap-1.5 text-[11px] tabular-nums text-ink-subtle">
                  <span>
                    {session.turn} {session.turn === 1 ? "turn" : "turns"}
                  </span>
                  <span>·</span>
                  <span className="truncate">
                    {formatConsentStateLabel(session.consent_state)}
                  </span>
                </p>
              </Link>
            );
          })}
        </div>
      </div>

      <div className="shrink-0 border-t border-border p-3">
        <Link
          href="/profile"
          onClick={onNavigate}
          className="flex items-center gap-2.5 rounded-[10px] bg-paper px-2.5 py-2 transition-colors hover:bg-surface-subtle"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-border bg-surface text-ink-muted">
            <UserIcon size={15} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-ink">{displayName}</p>
            <p className="truncate text-[11px] text-ink-subtle">
              {profile ? `${profile.city} · ${profile.diet}` : "Profile ready"}
            </p>
          </div>
        </Link>
      </div>
    </div>
  );
}
