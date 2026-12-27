"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { CartBadge } from "@/components/cart/CartBadge";
import { CartDrawer } from "@/components/cart/CartDrawer";
import { CartPanel } from "@/components/cart/CartPanel";
import { RestaurantConflictModal } from "@/components/cart/RestaurantConflictModal";
import { PreviewModal } from "@/components/preview/PreviewModal";
import { Button } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { Drawer } from "@/components/ui/Drawer";
import {
  CompassIcon,
  LogOutIcon,
  MapPinIcon,
  MenuIcon,
  MessageSquareIcon,
  PackageIcon,
  ShoppingBagIcon,
  UserIcon,
  UtensilsIcon,
} from "@/components/ui/Icons";
import { Modal } from "@/components/ui/Modal";
import { useCart } from "@/hooks/useCart";
import { MainWorkspace } from "./MainWorkspace";
import { SessionSidebar } from "./SessionSidebar";

export interface AppShellProps {
  children: ReactNode;
}

const PRIMARY_NAV = [
  {
    href: "/discover",
    label: "Discover",
    icon: CompassIcon,
    match: (p: string) => p.startsWith("/discover") || p.startsWith("/restaurants"),
  },
  {
    href: "/chat",
    label: "Genie",
    icon: MessageSquareIcon,
    match: (p: string) => p.startsWith("/chat"),
  },
  {
    href: "/orders",
    label: "Orders",
    icon: PackageIcon,
    match: (p: string) => p.startsWith("/orders"),
  },
  {
    href: "/profile",
    label: "Profile",
    icon: UserIcon,
    match: (p: string) => p.startsWith("/profile"),
  },
] as const;

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const { status: authStatus, profile, logout } = useAuth();
  const { cart, itemCount } = useCart();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [cartOpen, setCartOpen] = useState(false);
  const [logoutModalOpen, setLogoutModalOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const cartUnavailable = authStatus === "loading";
  const isChatRoute = pathname.startsWith("/chat");
  const showCartRail =
    pathname.startsWith("/discover") ||
    pathname.startsWith("/restaurants") ||
    pathname.startsWith("/chat");
  const useWideWorkspace =
    pathname.startsWith("/discover") || pathname.startsWith("/restaurants");
  const showFloatingCartBar = itemCount > 0 && showCartRail;

  async function handleConfirmLogout() {
    setLoggingOut(true);
    await logout();
  }

  return (
    <div className="flex min-h-screen w-full max-w-full flex-col overflow-x-hidden bg-paper lg:h-screen lg:overflow-hidden">
      {/* Desktop Top Navigation Bar (64px) */}
      <header className="sticky top-0 z-30 hidden h-16 shrink-0 border-b border-border bg-surface lg:block">
        <div className="mx-auto flex h-full w-full items-center justify-between gap-4 px-5 xl:px-6">
          {/* Left: Brand + City/Diet Pill */}
          <div className="flex min-w-0 items-center gap-3">
            <Link
              href="/discover"
              className="flex shrink-0 items-center gap-2.5 font-semibold tracking-tight text-ink"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-accent text-white shadow-[0_1px_2px_rgba(200,75,17,0.28)]">
                <UtensilsIcon size={16} />
              </span>
              <span className="text-[15px]">Twiggy Genie</span>
            </Link>

            {profile ? (
              <Link
                href="/profile"
                aria-label="Edit city and dietary preferences"
                className="inline-flex min-w-0 items-center gap-1.5 rounded-full border border-border bg-paper px-3 py-1 text-xs font-medium text-ink-muted transition-colors hover:border-border-strong hover:text-ink"
              >
                <MapPinIcon size={13} className="shrink-0 text-accent" />
                <span className="truncate">
                  {profile.city} · {profile.diet}
                </span>
              </Link>
            ) : null}
          </div>

          {/* Center: Primary Navigation */}
          <nav aria-label="Primary" className="flex items-center gap-1">
            {PRIMARY_NAV.map((item) => {
              const active = item.match(pathname);
              const IconComponent = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "inline-flex items-center gap-2 rounded-[10px] px-3.5 py-2 text-sm font-medium transition-colors whitespace-nowrap",
                    active
                      ? "border border-orange-200 bg-accent-soft text-accent"
                      : "border border-transparent text-ink-muted hover:bg-surface-subtle hover:text-ink",
                  )}
                >
                  <IconComponent size={16} />
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </nav>

          {/* Right: Cart Status + Sign out */}
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              disabled={cartUnavailable}
              onClick={() => {
                if (!cartUnavailable) setCartOpen(true);
              }}
              aria-label={`Open cart (${itemCount} ${itemCount === 1 ? "item" : "items"})`}
              className={cn(
                "inline-flex h-9 items-center gap-2 rounded-[10px] border px-3 text-sm font-medium transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-60",
                itemCount > 0
                  ? "border-accent bg-accent-soft text-accent hover:bg-orange-100/80"
                  : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle hover:text-ink",
              )}
            >
              <ShoppingBagIcon size={15} />
              <span className="tabular-nums">
                {itemCount > 0
                  ? `${itemCount} · ₹${cart?.total ?? 0}`
                  : "Cart"}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setLogoutModalOpen(true)}
              aria-label="Sign out"
              className="inline-flex h-9 items-center gap-1.5 rounded-[10px] border border-transparent px-2.5 text-sm font-medium text-ink-muted transition-colors hover:bg-surface-subtle hover:text-ink cursor-pointer"
            >
              <LogOutIcon size={15} />
              <span className="hidden xl:inline">Sign out</span>
            </button>
          </div>
        </div>
      </header>

      {/* Mobile Top Header */}
      <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-surface px-3 lg:hidden">
        <div className="flex min-w-0 items-center gap-2">
          {isChatRoute ? (
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              aria-label="Open conversation history"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] border border-border bg-surface text-ink hover:bg-surface-subtle cursor-pointer"
            >
              <MenuIcon size={18} />
            </button>
          ) : null}

          <Link
            href="/discover"
            className="flex min-w-0 items-center gap-2 font-semibold tracking-tight text-ink"
          >
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent text-white">
              <UtensilsIcon size={14} />
            </span>
            <span className="truncate text-sm">Twiggy Genie</span>
          </Link>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {profile ? (
            <Link
              href="/profile"
              className="hidden max-w-[130px] items-center gap-1 truncate rounded-full border border-border bg-paper px-2 py-1 text-[11px] font-medium text-ink-muted sm:inline-flex"
            >
              <MapPinIcon size={11} className="shrink-0 text-accent" />
              <span className="truncate">{profile.city}</span>
            </Link>
          ) : null}

          <button
            type="button"
            disabled={cartUnavailable}
            onClick={() => {
              if (!cartUnavailable) setCartOpen(true);
            }}
            aria-label="Open cart drawer"
            className="relative inline-flex h-9 w-9 items-center justify-center rounded-[10px] border border-border bg-surface text-ink hover:bg-surface-subtle disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
          >
            <ShoppingBagIcon size={17} />
            <CartBadge count={itemCount} variant="overlay" />
          </button>
        </div>
      </header>

      {/* Main Content Area */}
      <div className="flex min-h-0 flex-1">
        {/* Desktop Chat History Sidebar (Genie route only) */}
        {isChatRoute ? (
          <aside
            aria-label="Conversation history"
            className="hidden h-full w-60 shrink-0 border-r border-border lg:block xl:w-64"
          >
            <SessionSidebar />
          </aside>
        ) : null}

        {/* Center Workspace */}
        <MainWorkspace
          wide={useWideWorkspace}
          hasFloatingCartBar={showFloatingCartBar}
        >
          {children}
        </MainWorkspace>

        {/* Desktop Route-Aware Right Cart Rail */}
        {showCartRail ? (
          <aside
            aria-label="Active cart"
            className="hidden h-full w-80 shrink-0 border-l border-border lg:block xl:w-[340px]"
          >
            <CartPanel />
          </aside>
        ) : null}
      </div>

      {/* Mobile Floating View Cart Bar (above 4-tab bar when cart has items) */}
      {showFloatingCartBar ? (
        <div className="fixed inset-x-3 bottom-[68px] z-30 lg:hidden">
          <button
            type="button"
            disabled={cartUnavailable}
            onClick={() => {
              if (!cartUnavailable) setCartOpen(true);
            }}
            className="flex w-full items-center justify-between rounded-[12px] bg-accent px-4 py-2.5 text-sm font-semibold text-white shadow-[0_6px_18px_rgba(31,26,23,0.18)] hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
          >
            <span className="flex items-center gap-2">
              <ShoppingBagIcon size={16} />
              <span>
                {itemCount} {itemCount === 1 ? "item" : "items"} in cart
              </span>
            </span>
            <span className="tabular-nums">
              {cart && cart.total > 0 ? `₹${cart.total} · View` : "View cart"}
            </span>
          </button>
        </div>
      ) : null}

      {/* Mobile 4-Tab Bottom Navigation Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 grid h-[60px] grid-cols-4 border-t border-border bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        {PRIMARY_NAV.map((item) => {
          const active = item.match(pathname);
          const IconComponent = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex flex-col items-center justify-center gap-0.5 text-[11px] font-medium transition-colors",
                active ? "text-accent" : "text-ink-subtle hover:text-ink",
              )}
            >
              <span
                className={cn(
                  "flex h-7 w-11 items-center justify-center rounded-full transition-colors",
                  active ? "bg-accent-soft" : "bg-transparent",
                )}
              >
                <IconComponent size={17} />
              </span>
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      {/* Cart Drawer (mobile + topbar cart button) */}
      <CartDrawer open={cartOpen} onClose={() => setCartOpen(false)} />

      {/* Explicit confirmation modal for cross-restaurant cart conflict (HTTP 409) */}
      <RestaurantConflictModal />

      {/* Order preview modal */}
      <PreviewModal />

      {/* Mobile Conversation History Drawer (on /chat*) */}
      {historyOpen ? (
        <Drawer open onClose={() => setHistoryOpen(false)} title="Conversations" side="left">
          <SessionSidebar onNavigate={() => setHistoryOpen(false)} />
        </Drawer>
      ) : null}

      {/* Desktop Topbar Sign-Out Confirmation Modal */}
      <Modal
        open={logoutModalOpen}
        onClose={() => setLogoutModalOpen(false)}
        title="Sign out?"
        description="Your active session will be signed out of this browser tab."
      >
        <div className="flex items-center justify-end gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setLogoutModalOpen(false)}
          >
            Cancel
          </Button>
          <Button
            variant="danger"
            size="sm"
            loading={loggingOut}
            onClick={() => void handleConfirmLogout()}
          >
            Sign out
          </Button>
        </div>
      </Modal>
    </div>
  );
}
