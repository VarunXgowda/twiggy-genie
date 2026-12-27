import Link from "next/link";
import type { ReactNode } from "react";
import { ShieldCheckIcon, UtensilsIcon } from "@/components/ui/Icons";
import { HERO_SPREAD_IMAGE } from "@/lib/food-assets";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-paper text-ink">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent text-white">
              <UtensilsIcon size={15} />
            </span>
            <span className="text-sm">Twiggy Genie</span>
          </Link>
          <Link href="/" className="text-xs font-medium text-ink-muted hover:text-ink">
            Back to home
          </Link>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 items-center justify-center px-4 py-6 sm:px-6 lg:py-8">
        <div className="grid w-full items-center gap-8 lg:grid-cols-12 lg:gap-12">
          {/* Desktop Culinary Showcase */}
          <aside className="hidden lg:col-span-5 lg:block">
            <div className="overflow-hidden rounded-[18px] border border-border bg-accent-soft p-5 shadow-[0_6px_22px_rgba(31,26,23,0.06)]">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={HERO_SPREAD_IMAGE}
                alt="Warm illustrated Indian food spread"
                className="aspect-[16/10] w-full rounded-[12px] object-cover"
              />
              <h2 className="mt-5 text-xl font-bold tracking-tight text-ink">
                Every dish checked before it hits your plate.
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-ink-muted">
                Set your diet and allergens once. Browse local kitchens or ask
                Genie for recommendations across Bengaluru, Mumbai, Delhi,
                Hyderabad, Chennai, and Pune.
              </p>
              <div className="mt-4 flex items-center gap-2 text-xs font-medium text-success">
                <ShieldCheckIcon size={15} className="shrink-0" />
                <span>Explicit preview &amp; approval before every order</span>
              </div>
            </div>
          </aside>

          {/* Form Slot */}
          <div className="mx-auto w-full max-w-lg lg:col-span-7">{children}</div>
        </div>
      </main>
    </div>
  );
}
