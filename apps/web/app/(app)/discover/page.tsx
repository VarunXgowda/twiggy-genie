"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth/AuthContext";
import { RestaurantCard } from "@/components/chat/RestaurantCard";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import {
  FlameIcon,
  MessageSquareIcon,
  SearchIcon,
  ShieldCheckIcon,
  UtensilsIcon,
} from "@/components/ui/Icons";
import { RestaurantCardSkeleton } from "@/components/ui/Skeleton";
import { useRestaurants } from "@/hooks/useRestaurants";
import { formatExcludedCounts } from "@/lib/catalog-utils";
import { getCuisineImage } from "@/lib/food-assets";
import { CANONICAL_CUISINES } from "@/lib/types";

export default function DiscoverPage() {
  const { profile } = useAuth();

  const [queryDraft, setQueryDraft] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [cuisine, setCuisine] = useState<string>("");
  const [vegOnly, setVegOnly] = useState(false);
  const [maxPrice, setMaxPrice] = useState<string>("");
  const [maxEta, setMaxEta] = useState<string>("");
  const [minSpice, setMinSpice] = useState<number | undefined>(undefined);
  const [includeClosed, setIncludeClosed] = useState(false);

  const parsedMaxPrice =
    maxPrice.trim() && Number(maxPrice) > 0 ? Math.floor(Number(maxPrice)) : undefined;
  const parsedMaxEta =
    maxEta.trim() && Number(maxEta) > 0 ? Math.floor(Number(maxEta)) : undefined;

  const { data, loading, error, reload } = useRestaurants({
    city: profile?.city,
    query: appliedQuery || undefined,
    cuisine: cuisine || undefined,
    veg_only: vegOnly,
    max_price: parsedMaxPrice,
    max_eta_minutes: parsedMaxEta,
    min_spice: minSpice,
    include_closed: includeClosed,
    limit: 20,
  });

  const hasFilters = Boolean(
    appliedQuery ||
      cuisine ||
      vegOnly ||
      parsedMaxPrice ||
      parsedMaxEta ||
      minSpice !== undefined ||
      includeClosed,
  );

  function handleSearchSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAppliedQuery(queryDraft.trim());
  }

  function handleClearFilters() {
    setQueryDraft("");
    setAppliedQuery("");
    setCuisine("");
    setVegOnly(false);
    setMaxPrice("");
    setMaxEta("");
    setMinSpice(undefined);
    setIncludeClosed(false);
  }

  const excludedSummary = formatExcludedCounts(data?.excluded_counts);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Discover restaurants
            {profile?.city ? ` in ${profile.city}` : ""}
          </h1>
          <p className="mt-1.5 text-sm text-ink-muted">
            {profile
              ? `Filtered automatically for your ${profile.diet} preference${
                  profile.allergens.length > 0
                    ? ` and ${profile.allergens.length} excluded allergen(s)`
                    : ""
                }${profile.default_budget ? ` (budget ₹${profile.default_budget})` : ""}.`
              : "Browse restaurants and safe dishes matched to your saved preferences."}
          </p>
        </div>
        <Link href="/chat">
          <Button variant="secondary" size="sm">
            <MessageSquareIcon size={15} className="text-accent" />
            Ask Genie
          </Button>
        </Link>
      </div>

      <form
        onSubmit={handleSearchSubmit}
        className="flex flex-wrap items-center gap-2 rounded-[14px] border border-border-strong bg-surface p-2 shadow-[0_2px_8px_rgba(31,26,23,0.04)]"
      >
        <div className="relative min-w-[200px] flex-1">
          <SearchIcon
            size={16}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-subtle"
          />
          <label htmlFor="discover-search" className="sr-only">
            Search restaurants or dishes
          </label>
          <input
            id="discover-search"
            type="search"
            value={queryDraft}
            onChange={(e) => setQueryDraft(e.target.value)}
            placeholder="Search biryani, dosa, paneer, or restaurant…"
            className="h-10 w-full rounded-lg bg-transparent pl-9 pr-3 text-sm text-ink placeholder:text-ink-subtle focus:outline-none"
          />
        </div>
        <Button type="submit" size="md">
          Search
        </Button>
        {hasFilters ? (
          <Button type="button" variant="ghost" size="md" onClick={handleClearFilters}>
            Clear filters
          </Button>
        ) : null}
      </form>

      <div className="space-y-3">
        <div
          role="group"
          aria-label="Filter by cuisine"
          className="flex gap-2 overflow-x-auto pb-1"
        >
          <button
            type="button"
            aria-pressed={cuisine === ""}
            onClick={() => setCuisine("")}
            className={`inline-flex shrink-0 items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
              cuisine === ""
                ? "border-accent bg-accent text-white shadow-[0_1px_2px_rgba(200,75,17,0.2)]"
                : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle hover:text-ink"
            }`}
          >
            All cuisines
          </button>
          {CANONICAL_CUISINES.map((item) => {
            const active = cuisine === item;
            return (
              <button
                key={item}
                type="button"
                aria-pressed={active}
                onClick={() => setCuisine(active ? "" : item)}
                className={`inline-flex shrink-0 items-center gap-2 rounded-full border py-1 pl-1 pr-3 text-xs font-medium transition-colors cursor-pointer ${
                  active
                    ? "border-accent bg-accent text-white shadow-[0_1px_2px_rgba(200,75,17,0.2)]"
                    : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle hover:text-ink"
                }`}
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={getCuisineImage(item)}
                  alt=""
                  aria-hidden="true"
                  className="h-5 w-5 rounded-full object-cover ring-1 ring-black/5"
                />
                <span>{item}</span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            aria-pressed={vegOnly}
            onClick={() => setVegOnly((v) => !v)}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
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
            className={`inline-flex items-center gap-1 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
              minSpice === 3
                ? "border-accent bg-accent-soft text-accent"
                : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle"
            }`}
          >
            <FlameIcon size={12} />
            Spicy (3+)
          </button>

          <button
            type="button"
            aria-pressed={includeClosed}
            onClick={() => setIncludeClosed((v) => !v)}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
              includeClosed
                ? "border-border-strong bg-surface-subtle text-ink"
                : "border-border-strong bg-surface text-ink-muted hover:bg-surface-subtle"
            }`}
          >
            Include closed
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
              aria-label="Maximum dish price in rupees"
              className="w-16 bg-transparent text-xs text-ink focus:outline-none"
            />
          </label>

          <label className="inline-flex items-center gap-1.5 rounded-lg border border-border-strong bg-surface px-2.5 py-1 text-xs text-ink-muted">
            <span>Max min</span>
            <input
              type="number"
              min={1}
              step={5}
              value={maxEta}
              onChange={(e) => setMaxEta(e.target.value)}
              placeholder="Any"
              aria-label="Maximum delivery time in minutes"
              className="w-14 bg-transparent text-xs text-ink focus:outline-none"
            />
          </label>
        </div>
      </div>

      {data && excludedSummary ? (
        <div className="flex flex-wrap items-center gap-2 rounded-[12px] border border-success-border bg-success-soft px-3.5 py-2.5 text-xs text-success">
          <ShieldCheckIcon size={15} className="shrink-0" />
          <span>
            <strong className="font-semibold">
              {data.total_matching_restaurants} matching restaurant
              {data.total_matching_restaurants === 1 ? "" : "s"}
            </strong>{" "}
            · Filtered out: {excludedSummary}
          </span>
        </div>
      ) : null}

      {loading ? <RestaurantCardSkeleton count={4} /> : null}

      {!loading && error ? (
        <ErrorState
          title="Could not load restaurants"
          message={error}
          onRetry={reload}
        />
      ) : null}

      {!loading && !error && data && data.results.length === 0 ? (
        <EmptyState
          icon={<UtensilsIcon size={20} />}
          title="No matching restaurants found"
          description={
            excludedSummary
              ? `No safe dishes matched your current filters (excluded: ${excludedSummary}). Try clearing a filter or adjusting your search.`
              : "Try a different dish or cuisine, or ask Genie for safe alternatives."
          }
          action={
            hasFilters ? (
              <Button variant="secondary" size="sm" onClick={handleClearFilters}>
                Clear filters
              </Button>
            ) : (
              <Link href="/chat">
                <Button variant="secondary" size="sm">
                  Ask Genie
                </Button>
              </Link>
            )
          }
        />
      ) : null}

      {!loading && !error && data && data.results.length > 0 ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-2 2xl:grid-cols-3">
          {data.results.map((item) => (
            <RestaurantCard
              key={item.restaurant.restaurant_id}
              restaurant={{
                restaurant_id: item.restaurant.restaurant_id,
                name: item.restaurant.name,
                city: item.restaurant.city,
                cuisine: item.restaurant.cuisine,
                rating: item.restaurant.rating,
                price_band: item.restaurant.price_band,
                is_open: item.restaurant.is_open,
                eta_minutes: item.restaurant.eta_minutes,
              }}
              dishes={item.dishes.map((dish) => ({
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
              }))}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}
