"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { DishCard } from "@/components/chat/DishCard";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { SearchIcon, ShieldCheckIcon, UtensilsIcon } from "@/components/ui/Icons";
import { MenuDishSkeleton } from "@/components/ui/Skeleton";
import { useRestaurantMenu } from "@/hooks/useRestaurantMenu";
import { formatExcludedCounts } from "@/lib/catalog-utils";
import { formatPriceBand, getCuisineImage } from "@/lib/food-assets";

export default function RestaurantMenuPage() {
  const params = useParams<{ id: string }>();
  const restaurantId = typeof params.id === "string" ? params.id : "";

  const [query, setQuery] = useState("");
  const [vegOnly, setVegOnly] = useState(false);
  const [minSpice, setMinSpice] = useState<number | undefined>(undefined);
  const [maxPrice, setMaxPrice] = useState<string>("");

  const parsedMaxPrice =
    maxPrice.trim() && Number(maxPrice) > 0 ? Math.floor(Number(maxPrice)) : undefined;

  const { data, loading, error, notFound, reload } = useRestaurantMenu(restaurantId, {
    query: query.trim() || undefined,
    veg_only: vegOnly,
    min_spice: minSpice,
    max_price: parsedMaxPrice,
  });

  const hasFilters = Boolean(query.trim() || vegOnly || minSpice !== undefined || parsedMaxPrice);

  if (loading && !data) {
    return (
      <div className="space-y-5">
        <div className="h-44 animate-pulse rounded-[16px] bg-surface-subtle" />
        <MenuDishSkeleton count={5} />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="space-y-4">
        <ErrorState
          title={notFound ? "Restaurant not found" : "Unable to load menu"}
          message={error ?? "Menu details are unavailable right now."}
          onRetry={notFound ? undefined : reload}
        />
        <Link href="/discover">
          <Button variant="secondary" size="sm">
            Back to discover
          </Button>
        </Link>
      </div>
    );
  }

  const { restaurant, dishes, hidden_unsafe_count, excluded_counts } = data;
  const excludedSummary = formatExcludedCounts(excluded_counts);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link href="/discover">
          <Button variant="ghost" size="sm">
            ← Back to discover
          </Button>
        </Link>
      </div>

      <Card className="overflow-hidden">
        <div className="relative h-40 w-full overflow-hidden bg-accent-soft sm:h-48">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={getCuisineImage(restaurant.cuisine)}
            alt={`${restaurant.cuisine} cuisine illustration`}
            className="h-full w-full object-cover"
          />
          <div className="absolute inset-0 bg-gradient-to-t from-ink/60 via-ink/10 to-transparent" />
          <div className="absolute right-3 top-3 flex items-center gap-1.5">
            <Badge tone="neutral" className="border-white/40 bg-surface/95 text-ink tabular-nums">
              ★ {restaurant.rating.toFixed(1)}
            </Badge>
            <Badge tone={restaurant.is_open ? "success" : "danger"}>
              {restaurant.is_open ? "Open" : "Closed"}
            </Badge>
          </div>
          <div className="absolute bottom-3 left-4 right-4 text-white">
            <h1 className="text-xl font-bold tracking-tight sm:text-2xl">
              {restaurant.name}
            </h1>
            <p className="mt-0.5 text-xs text-white/90 sm:text-sm">
              {restaurant.cuisine} · {restaurant.city}
              {restaurant.opens && restaurant.closes
                ? ` · ${restaurant.opens}–${restaurant.closes}`
                : ""}
            </p>
          </div>
        </div>
        <CardHeader className="py-3">
          <div className="flex flex-wrap items-center gap-3 text-xs font-medium text-ink-muted">
            {restaurant.eta_minutes !== null ? (
              <span className="tabular-nums">Estimated ETA: {restaurant.eta_minutes} min</span>
            ) : null}
            {restaurant.price_band > 0 ? (
              <span>{formatPriceBand(restaurant.price_band)}</span>
            ) : null}
          </div>
        </CardHeader>
        {!restaurant.is_open ? (
          <CardContent className="pt-0">
            <div
              role="status"
              className="rounded-[10px] border border-danger-border bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              This restaurant is currently closed and cannot accept new orders. You can
              browse its safe menu, or choose an open restaurant from Discover.
            </div>
          </CardContent>
        ) : null}
      </Card>

      {hidden_unsafe_count > 0 ? (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-xl border border-success-border bg-success-soft px-4 py-3 text-xs text-success"
        >
          <ShieldCheckIcon size={16} className="mt-0.5 shrink-0" />
          <p>
            <span className="font-semibold">
              {hidden_unsafe_count} unsafe dish{hidden_unsafe_count === 1 ? "" : "es"} hidden
            </span>{" "}
            to protect your saved dietary and allergen preferences.
          </p>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border-strong bg-surface p-2">
        <div className="relative min-w-[180px] flex-1">
          <SearchIcon
            size={15}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-subtle"
          />
          <label htmlFor="menu-search" className="sr-only">
            Search menu dishes
          </label>
          <input
            id="menu-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search this menu…"
            className="h-9 w-full rounded-lg bg-transparent pl-9 pr-3 text-sm text-ink placeholder:text-ink-subtle focus:outline-none"
          />
        </div>
        <button
          type="button"
          aria-pressed={vegOnly}
          onClick={() => setVegOnly((v) => !v)}
          className={`rounded-lg border px-3 py-1.5 text-xs font-medium cursor-pointer ${
            vegOnly
              ? "border-success-border bg-success-soft text-success"
              : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle"
          }`}
        >
          Veg only
        </button>
        <button
          type="button"
          aria-pressed={minSpice === 3}
          onClick={() => setMinSpice((prev) => (prev === 3 ? undefined : 3))}
          className={`rounded-lg border px-3 py-1.5 text-xs font-medium cursor-pointer ${
            minSpice === 3
              ? "border-accent bg-accent-soft text-accent"
              : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle"
          }`}
        >
          Spicy (3+)
        </button>
        <label className="inline-flex items-center gap-1.5 rounded-lg border border-border-strong bg-surface px-2.5 py-1 text-xs text-ink-muted">
          <span>Max ₹</span>
          <input
            type="number"
            min={1}
            step={10}
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
            placeholder="Any"
            aria-label="Maximum dish price"
            className="w-16 bg-transparent text-xs text-ink focus:outline-none"
          />
        </label>
        {hasFilters ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => {
              setQuery("");
              setVegOnly(false);
              setMinSpice(undefined);
              setMaxPrice("");
            }}
          >
            Reset
          </Button>
        ) : null}
      </div>

      {loading ? <MenuDishSkeleton count={4} /> : null}

      {!loading && dishes.length === 0 ? (
        <EmptyState
          icon={<UtensilsIcon size={18} />}
          title="No safe dishes match these filters"
          description={
            excludedSummary
              ? `Excluded dishes: ${excludedSummary}. Try clearing a filter.`
              : "Try another search term or browse other restaurants."
          }
          action={
            hasFilters ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setQuery("");
                  setVegOnly(false);
                  setMinSpice(undefined);
                  setMaxPrice("");
                }}
              >
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-2.5">
          <p className="text-xs text-ink-subtle">
            Showing {dishes.length} safe dish{dishes.length === 1 ? "" : "es"}
          </p>
          <div className="grid gap-2.5">
            {dishes.map((dish) => (
              <DishCard
                key={dish.dish_id}
                dish={{
                  dish_id: dish.dish_id,
                  name: dish.name,
                  restaurant_id: dish.restaurant_id,
                  price: dish.price,
                  veg_type: dish.veg_type,
                  jain_friendly: dish.jain_friendly,
                  spice_level: dish.spice_level,
                  allergens: dish.allergens,
                  rating: dish.rating,
                  eta_minutes: dish.eta_minutes,
                }}
                restaurantId={restaurant.restaurant_id}
                restaurantName={restaurant.name}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
