"use client";

import Link from "next/link";
import { useAuth } from "@/components/auth/AuthContext";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import {
  ArrowRightIcon,
  MapPinIcon,
  MessageSquareIcon,
  ShieldCheckIcon,
  UtensilsIcon,
} from "@/components/ui/Icons";
import { HERO_SPREAD_IMAGE } from "@/lib/food-assets";
import { CITY_VALUES } from "@/lib/types";

export default function LandingPage() {
  const { status } = useAuth();
  const isAuthenticated = status === "authenticated";

  return (
    <div className="min-h-screen bg-paper text-ink">
      <header className="sticky top-0 z-20 border-b border-border bg-surface/95 backdrop-blur-sm">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2.5 font-semibold tracking-tight">
            <span className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-accent text-white shadow-[0_1px_2px_rgba(200,75,17,0.28)]">
              <UtensilsIcon size={16} />
            </span>
            <span className="text-[15px]">Twiggy Genie</span>
          </Link>

          <nav aria-label="Account" className="flex items-center gap-2">
            {isAuthenticated ? (
              <Link href="/discover">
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

      <main className="mx-auto max-w-6xl px-4 py-10 sm:px-6 sm:py-16 lg:py-20">
        <section className="grid items-center gap-10 lg:grid-cols-12 lg:gap-12">
          <div className="lg:col-span-6">
            <Badge tone="accent" className="mb-4 text-[11px] font-semibold tracking-wide">
              Safe dining across 6 Indian cities
            </Badge>
            <h1 className="text-3xl font-bold tracking-tight text-ink sm:text-5xl sm:leading-[1.08]">
              Indian food delivery built around your plate, not guesswork.
            </h1>
            <p className="mt-5 max-w-xl text-base leading-relaxed text-ink-muted sm:text-lg">
              Browse curated local menus or ask Genie for ideas. Every dish is
              screened for your dietary preferences, allergens, and budget before
              it reaches your cart—and nothing is ordered until you approve it.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              {isAuthenticated ? (
                <>
                  <Link href="/discover">
                    <Button size="lg">
                      Browse restaurants
                      <ArrowRightIcon size={16} />
                    </Button>
                  </Link>
                  <Link href="/chat">
                    <Button variant="secondary" size="lg">
                      <MessageSquareIcon size={16} />
                      Ask Genie
                    </Button>
                  </Link>
                </>
              ) : (
                <>
                  <Link href="/signup">
                    <Button size="lg">
                      Order with confidence
                      <ArrowRightIcon size={16} />
                    </Button>
                  </Link>
                  <Link href="/login">
                    <Button variant="secondary" size="lg">
                      Sign in
                    </Button>
                  </Link>
                </>
              )}
            </div>

            <div className="mt-8 flex flex-wrap items-center gap-2 border-t border-border pt-6">
              <span className="mr-1 inline-flex items-center gap-1 text-xs font-medium text-ink-subtle">
                <MapPinIcon size={13} className="text-accent" />
                Serving:
              </span>
              {CITY_VALUES.map((city) => (
                <span
                  key={city}
                  className="rounded-full border border-border bg-surface px-3 py-1 text-xs font-medium text-ink-muted"
                >
                  {city}
                </span>
              ))}
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className="overflow-hidden rounded-[18px] border border-border bg-accent-soft p-3 shadow-[0_8px_28px_rgba(31,26,23,0.07)] sm:p-4">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={HERO_SPREAD_IMAGE}
                alt="Editorial illustration of an Indian dining spread with biryani, dosas, curries, and chutneys"
                className="aspect-[16/10] w-full rounded-[12px] object-cover"
              />
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-ink-muted">
                <span className="font-medium text-ink">
                  120 restaurants · 3,000+ curated dishes
                </span>
                <span className="font-medium text-success">
                  Allergen-checked before checkout
                </span>
              </div>
            </div>
          </div>
        </section>

        <section
          aria-label="Why diners choose Twiggy Genie"
          className="mt-14 grid gap-4 sm:mt-16 sm:grid-cols-3"
        >
          <Card className="bg-surface">
            <CardHeader>
              <span className="mb-2 flex h-10 w-10 items-center justify-center rounded-[10px] border border-success-border bg-success-soft text-success">
                <ShieldCheckIcon size={19} />
              </span>
              <CardTitle>Diet &amp; allergen protection</CardTitle>
              <CardDescription className="leading-relaxed">
                Veg, Jain, and allergen rules are checked automatically on every
                restaurant menu so unsafe dishes stay out of your cart.
              </CardDescription>
            </CardHeader>
          </Card>

          <Card className="bg-surface">
            <CardHeader>
              <span className="mb-2 flex h-10 w-10 items-center justify-center rounded-[10px] border border-orange-200 bg-accent-soft text-accent">
                <MessageSquareIcon size={19} />
              </span>
              <CardTitle>Browse or ask Genie</CardTitle>
              <CardDescription className="leading-relaxed">
                Explore menus directly in Discover, or describe your craving in
                chat and add matching dishes in one tap.
              </CardDescription>
            </CardHeader>
          </Card>

          <Card className="bg-surface">
            <CardHeader>
              <span className="mb-2 flex h-10 w-10 items-center justify-center rounded-[10px] border border-warning-border bg-saffron-soft text-saffron">
                <UtensilsIcon size={19} />
              </span>
              <CardTitle>No surprise orders</CardTitle>
              <CardDescription className="leading-relaxed">
                Review a clear price breakdown and ETA before confirming every
                order, then follow live delivery updates step by step.
              </CardDescription>
            </CardHeader>
          </Card>
        </section>
      </main>
    </div>
  );
}
