"use client";

import Link from "next/link";
import { useAuth } from "@/components/auth/AuthContext";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import {
  ArrowRightIcon,
  MessageSquareIcon,
  ShieldCheckIcon,
  UtensilsIcon,
} from "@/components/ui/Icons";

export default function LandingPage() {
  const { status } = useAuth();
  const isAuthenticated = status === "authenticated";

  return (
    <div className="min-h-screen bg-paper text-ink">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-16 max-w-5xl items-center justify-between px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2.5 font-semibold tracking-tight">
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-accent text-white">
              <UtensilsIcon size={16} />
            </span>
            <span className="text-base">Twiggy Genie</span>
          </Link>

          <nav aria-label="Account" className="flex items-center gap-2">
            {isAuthenticated ? (
              <Link href="/chat">
                <Button size="sm">
                  Open app
                  <ArrowRightIcon size={15} />
                </Button>
              </Link>
            ) : (
              <>
                <Link href="/login">
                  <Button variant="ghost" size="sm">
                    Sign in
                  </Button>
                </Link>
                <Link href="/signup">
                  <Button size="sm">Create account</Button>
                </Link>
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-14 sm:px-6 sm:py-20">
        <div className="max-w-2xl">
          <Badge tone="accent" className="mb-4 font-mono text-[11px] uppercase tracking-wider">
            Editorial food ordering · MCP powered
          </Badge>
          <h1 className="text-3xl font-semibold tracking-tight text-ink sm:text-5xl sm:leading-[1.1]">
            Thoughtful meals, verified for your diet before they reach your cart.
          </h1>
          <p className="mt-5 text-base leading-relaxed text-ink-muted sm:text-lg">
            Twiggy Genie pairs a conversational assistant with deterministic backend
            commerce rules—so allergen checks, pricing, and explicit order
            confirmations are enforced on the server, never guessed in a prompt.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            {isAuthenticated ? (
              <Link href="/chat">
                <Button size="lg">
                  Continue to workspace
                  <ArrowRightIcon size={16} />
                </Button>
              </Link>
            ) : (
              <>
                <Link href="/signup">
                  <Button size="lg">
                    Get started
                    <ArrowRightIcon size={16} />
                  </Button>
                </Link>
                <Link href="/login">
                  <Button variant="secondary" size="lg">
                    Sign in to existing account
                  </Button>
                </Link>
              </>
            )}
          </div>
        </div>

        <section
          aria-label="Core guarantees"
          className="mt-14 grid gap-4 sm:grid-cols-3"
        >
          <Card>
            <CardHeader>
              <span className="mb-2 flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-paper text-accent">
                <ShieldCheckIcon size={18} />
              </span>
              <CardTitle>Backend policy gates</CardTitle>
              <CardDescription>
                Dietary restrictions, unknown allergens, and budgets are enforced by
                PostgreSQL-backed services on every action.
              </CardDescription>
            </CardHeader>
          </Card>

          <Card>
            <CardHeader>
              <span className="mb-2 flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-paper text-accent">
                <MessageSquareIcon size={18} />
              </span>
              <CardTitle>Explicit confirmation</CardTitle>
              <CardDescription>
                Orders require a frozen preview and separate user consent before
                placement—never silent same-turn ordering.
              </CardDescription>
            </CardHeader>
          </Card>

          <Card>
            <CardHeader>
              <span className="mb-2 flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-paper text-accent">
                <UtensilsIcon size={18} />
              </span>
              <CardTitle>Server-priced carts</CardTitle>
              <CardDescription>
                Totals, ETAs, and restaurant hours are calculated server-side across
                120 restaurants and 3,000 curated dishes.
              </CardDescription>
            </CardHeader>
            <CardContent className="pt-0">
              <p className="font-mono text-[11px] text-ink-subtle">
                Phase 8 · Foundation shell
              </p>
            </CardContent>
          </Card>
        </section>
      </main>
    </div>
  );
}
