"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import {
  LogOutIcon,
  MessageSquareIcon,
  PackageIcon,
  PlusIcon,
  UserIcon,
  UtensilsIcon,
} from "@/components/ui/Icons";
import { apiClient, ApiError } from "@/lib/api-client";
import type { ChatSessionSummaryResponse } from "@/lib/types";

export interface SessionSidebarProps {
  onNavigate?: () => void;
}

export function SessionSidebar({ onNavigate }: SessionSidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { status, user, profile, logout } = useAuth();

  const [sessions, setSessions] = useState<ChatSessionSummaryResponse[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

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

  async function handleNewSession() {
    setCreating(true);
    setError(null);
    try {
      const created = await apiClient.createChatSession({ title: "" });
      setSessions((prev) => [created, ...prev]);
      onNavigate?.();
      router.push(`/chat/${created.id}`);
    } catch (err: unknown) {
      setError(
        err instanceof ApiError ? err.message : "Could not start a new conversation.",
      );
    } finally {
      setCreating(false);
    }
  }

  async function handleLogout() {
    setLoggingOut(true);
    await logout();
  }

  const navItems = [
    { href: "/chat", label: "Assistant", icon: MessageSquareIcon, match: (p: string) => p.startsWith("/chat") },
    { href: "/orders", label: "Orders", icon: PackageIcon, match: (p: string) => p.startsWith("/orders") },
    { href: "/profile", label: "Profile", icon: UserIcon, match: (p: string) => p.startsWith("/profile") },
  ];

  const displayName = profile?.name?.trim() || user?.email || "Account";

  return (
    <div className="flex h-full flex-col bg-surface text-ink">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-border px-4">
        <Link
          href="/chat"
          onClick={onNavigate}
          className="flex items-center gap-2 font-semibold tracking-tight text-ink"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent text-white">
            <UtensilsIcon size={15} />
          </span>
          <span className="text-sm">Twiggy Genie</span>
        </Link>
        <Badge tone="accent" className="font-mono text-[10px] uppercase tracking-wide">
          Genie
        </Badge>
      </div>

      <div className="p-3">
        <Button
          variant="primary"
          size="md"
          className="w-full justify-start"
          loading={creating}
          onClick={handleNewSession}
        >
          <PlusIcon size={16} />
          New session
        </Button>
      </div>

      <nav aria-label="Primary" className="space-y-0.5 px-3">
        {navItems.map((item) => {
          const active = item.match(pathname);
          const IconComponent = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                active
                  ? "bg-accent-soft text-accent"
                  : "text-ink-muted hover:bg-surface-subtle hover:text-ink",
              )}
            >
              <IconComponent size={16} />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      <div className="mt-5 flex min-h-0 flex-1 flex-col border-t border-border px-3 pt-4">
        <div className="mb-2 flex items-center justify-between px-2">
          <span className="text-xs font-medium uppercase tracking-wider text-ink-subtle">
            Conversations
          </span>
          <span className="font-mono text-[11px] text-ink-subtle">{sessions.length}</span>
        </div>

        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pb-3">
          {loading && sessions.length === 0 ? (
            <p className="px-2 py-3 text-xs text-ink-subtle">Loading sessions…</p>
          ) : null}

          {error ? (
            <div className="rounded-lg border border-danger-border bg-danger-soft px-2.5 py-2 text-xs text-danger">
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
            <p className="px-2 py-3 text-xs text-ink-subtle">
              No saved sessions yet. Start one above to inspect conversation routing.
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
                className={cn(
                  "block rounded-lg border px-2.5 py-2 transition-colors",
                  active
                    ? "border-orange-200 bg-accent-soft"
                    : "border-transparent hover:border-border hover:bg-surface-subtle",
                )}
              >
                <p className="truncate text-sm font-medium text-ink">{title}</p>
                <p className="mt-0.5 flex items-center gap-1.5 font-mono text-[11px] text-ink-subtle">
                  <span>turn {session.turn}</span>
                  <span>·</span>
                  <span className="truncate">{session.consent_state}</span>
                </p>
              </Link>
            );
          })}
        </div>
      </div>

      <div className="shrink-0 border-t border-border p-3">
        <div className="mb-2 flex items-center gap-2.5 rounded-lg bg-paper px-2.5 py-2">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-border bg-surface text-ink-muted">
            <UserIcon size={15} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-ink">{displayName}</p>
            <p className="truncate text-xs text-ink-subtle">
              {profile ? `${profile.city} · ${profile.diet}` : "Profile ready"}
            </p>
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="w-full justify-start text-ink-muted"
          loading={loggingOut}
          onClick={handleLogout}
        >
          <LogOutIcon size={15} />
          Sign out
        </Button>
      </div>
    </div>
  );
}
