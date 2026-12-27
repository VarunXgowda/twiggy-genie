import Link from "next/link";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { ClockIcon, StarIcon } from "@/components/ui/Icons";
import { isValidRestaurantId } from "@/lib/catalog-utils";
import { formatPriceBand, getCuisineImage } from "@/lib/food-assets";
import type { SseDish, SseRestaurant } from "@/lib/sse-types";
import { DishCard } from "./DishCard";

export interface RestaurantCardProps {
  restaurant: SseRestaurant;
  dishes?: SseDish[];
}

export function RestaurantCard({ restaurant, dishes = [] }: RestaurantCardProps) {
  const hasMenuLink = isValidRestaurantId(restaurant.restaurant_id);
  const priceBandLabel = formatPriceBand(restaurant.price_band);
  const menuHref = hasMenuLink
    ? `/restaurants/${encodeURIComponent(restaurant.restaurant_id!)}`
    : null;

  return (
    <Card className="flex flex-col overflow-hidden transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-[0_8px_22px_rgba(31,26,23,0.08)]">
      {/* Cuisine Illustration Banner */}
      <div className="relative aspect-[16/9] w-full overflow-hidden bg-accent-soft">
        {menuHref ? (
          <Link href={menuHref} className="block h-full w-full">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={getCuisineImage(restaurant.cuisine)}
              alt={`${restaurant.cuisine ?? "Restaurant"} illustration`}
              className="h-full w-full object-cover transition-transform duration-300 hover:scale-[1.03]"
            />
          </Link>
        ) : (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={getCuisineImage(restaurant.cuisine)}
            alt={`${restaurant.cuisine ?? "Restaurant"} illustration`}
            className="h-full w-full object-cover"
          />
        )}

        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-ink/40 via-transparent to-transparent" />

        <div className="absolute left-3 top-3 flex items-center gap-1.5">
          {typeof restaurant.is_open === "boolean" ? (
            <Badge
              tone={restaurant.is_open ? "success" : "danger"}
              className="shadow-sm"
            >
              {restaurant.is_open ? "Open" : "Closed"}
            </Badge>
          ) : null}
        </div>

        {typeof restaurant.rating === "number" ? (
          <span className="absolute right-3 top-3 inline-flex items-center gap-1 rounded-full border border-white/50 bg-surface/95 px-2 py-0.5 text-xs font-semibold tabular-nums text-ink shadow-sm">
            <StarIcon size={11} className="fill-saffron text-saffron" />
            {restaurant.rating.toFixed(1)}
          </span>
        ) : null}
      </div>

      <CardHeader className="pb-2.5">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <CardTitle className="truncate text-[15px] font-bold">
              {menuHref ? (
                <Link href={menuHref} className="hover:text-accent hover:underline">
                  {restaurant.name ?? restaurant.restaurant_id ?? "Restaurant"}
                </Link>
              ) : (
                (restaurant.name ?? restaurant.restaurant_id ?? "Restaurant")
              )}
            </CardTitle>
            <p className="mt-0.5 truncate text-xs text-ink-muted">
              {[restaurant.cuisine, restaurant.city].filter(Boolean).join(" · ") || null}
            </p>
          </div>
          {priceBandLabel ? (
            <span className="shrink-0 rounded-full bg-surface-subtle px-2 py-0.5 text-[11px] font-semibold text-ink-muted">
              {priceBandLabel}
            </span>
          ) : null}
        </div>

        <div className="mt-1 flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2">
          <div className="flex items-center gap-2 text-xs text-ink-subtle tabular-nums">
            {typeof restaurant.eta_minutes === "number" ? (
              <span className="inline-flex items-center gap-1">
                <ClockIcon size={12} />
                {restaurant.eta_minutes} min
              </span>
            ) : null}
          </div>
          {menuHref ? (
            <Link href={menuHref}>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 px-2 text-xs font-semibold text-accent hover:bg-accent-soft hover:text-accent"
              >
                View menu →
              </Button>
            </Link>
          ) : null}
        </div>
      </CardHeader>

      {dishes.length > 0 ? (
        <CardContent className="space-y-2 pt-0">
          {dishes.map((dish, idx) => (
            <DishCard
              key={dish.dish_id ?? `${dish.name ?? "dish"}-${idx}`}
              dish={dish}
              restaurantId={restaurant.restaurant_id}
              restaurantName={restaurant.name}
            />
          ))}
        </CardContent>
      ) : null}
    </Card>
  );
}
