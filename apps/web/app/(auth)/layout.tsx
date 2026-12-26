import Link from "next/link";
import type { ReactNode } from "react";
import { UtensilsIcon } from "@/components/ui/Icons";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-paper text-ink">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-14 max-w-5xl items-center justify-between px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent text-white">
              <UtensilsIcon size={15} />
            </span>
            <span className="text-sm">Twiggy Genie</span>
          </Link>
          <Link href="/" className="text-xs font-medium text-ink-muted hover:text-ink">
            Back to home
          </Link>
        </div>
      </header>
      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-6">
        <div className="w-full max-w-md">{children}</div>
      </main>
    </div>
  );
}
