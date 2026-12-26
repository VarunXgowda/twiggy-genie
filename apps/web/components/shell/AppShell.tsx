"use client";

import { useState, type ReactNode } from "react";
import { CartBadge } from "@/components/cart/CartBadge";
import { CartDrawer } from "@/components/cart/CartDrawer";
import { CartPanel } from "@/components/cart/CartPanel";
import { RestaurantConflictModal } from "@/components/cart/RestaurantConflictModal";
import { PreviewModal } from "@/components/preview/PreviewModal";
import { Drawer } from "@/components/ui/Drawer";
import { MenuIcon, ShoppingBagIcon, UtensilsIcon } from "@/components/ui/Icons";
import { useCart } from "@/hooks/useCart";
import { MainWorkspace } from "./MainWorkspace";
import { SessionSidebar } from "./SessionSidebar";

export interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const { cart, itemCount } = useCart();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [cartOpen, setCartOpen] = useState(false);

  return (
    <div className="flex min-h-screen w-full max-w-full flex-col overflow-x-hidden bg-paper lg:h-screen lg:flex-row lg:overflow-hidden">
      {/* Desktop Left Sidebar */}
      <aside
        aria-label="Navigation and conversation history"
        className="hidden h-full w-64 shrink-0 border-r border-border lg:block xl:w-72"
      >
        <SessionSidebar />
      </aside>

      {/* Mobile Top Header */}
      <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between border-b border-border bg-surface px-3 lg:hidden">
        <button
          type="button"
          onClick={() => setHistoryOpen(true)}
          aria-label="Open navigation and history drawer"
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-surface text-ink hover:bg-surface-subtle cursor-pointer"
        >
          <MenuIcon size={18} />
        </button>

        <div className="flex items-center gap-2 font-semibold tracking-tight text-ink">
          <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent text-white">
            <UtensilsIcon size={15} />
          </span>
          <span className="text-sm">Twiggy Genie</span>
        </div>

        <button
          type="button"
          onClick={() => setCartOpen(true)}
          aria-label="Open cart drawer"
          className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-surface text-ink hover:bg-surface-subtle cursor-pointer"
        >
          <ShoppingBagIcon size={18} />
          <CartBadge count={itemCount} variant="overlay" />
        </button>
      </header>

      {/* Center Workspace */}
      <MainWorkspace>{children}</MainWorkspace>

      {/* Desktop Right Cart Panel */}
      <aside
        aria-label="Cart and contextual details"
        className="hidden h-full w-72 shrink-0 border-l border-border lg:block xl:w-80"
      >
        <CartPanel />
      </aside>

      {/* Mobile Sticky Cart Summary Bar */}
      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface px-4 py-2.5 shadow-[0_-2px_8px_rgba(28,25,23,0.05)] lg:hidden">
        <button
          type="button"
          onClick={() => setCartOpen(true)}
          className="flex w-full items-center justify-between rounded-lg bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-hover cursor-pointer"
        >
          <span className="flex items-center gap-2">
            <ShoppingBagIcon size={16} />
            <span>
              {itemCount > 0
                ? `${itemCount} ${itemCount === 1 ? "item" : "items"} in cart`
                : "View cart summary"}
            </span>
          </span>
          <span className="font-mono text-sm">
            {cart && cart.total > 0 ? `₹${cart.total}` : "Open"}
          </span>
        </button>
      </div>

      {/* Mobile History Drawer */}
      <CartDrawer open={cartOpen} onClose={() => setCartOpen(false)} />

      {/* Explicit confirmation modal for cross-restaurant cart conflict (HTTP 409) */}
      <RestaurantConflictModal />

      {/* Preview-only modal (zero order placement in Step 6A) */}
      <PreviewModal />

      {/* Mobile Left Navigation Drawer */}
      {historyOpen ? (
        <MobileHistoryDrawer onClose={() => setHistoryOpen(false)} />
      ) : null}
    </div>
  );
}

function MobileHistoryDrawer({ onClose }: { onClose: () => void }) {
  return (
    <Drawer open onClose={onClose} title="History & Menu" side="left">
      <SessionSidebar onNavigate={onClose} />
    </Drawer>
  );
}
