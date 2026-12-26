import { Badge } from "@/components/ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import type { SseDish, SseRestaurant } from "@/lib/sse-types";
import { DishCard } from "./DishCard";

export interface RestaurantCardProps {
  restaurant: SseRestaurant;
  dishes?: SseDish[];
}

export function RestaurantCard({ restaurant, dishes = [] }: RestaurantCardProps) {
  return (
    <Card className="overflow-hidden">
      <CardHeader className="pb-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <CardTitle className="truncate text-sm">
              {restaurant.name ?? restaurant.restaurant_id ?? "Restaurant"}
            </CardTitle>
            <p className="mt-0.5 text-xs text-ink-muted">
              {[restaurant.cuisine, restaurant.city].filter(Boolean).join(" · ") || null}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {typeof restaurant.rating === "number" ? (
              <Badge tone="neutral" className="font-mono">
                ★ {restaurant.rating.toFixed(1)}
              </Badge>
            ) : null}
            {typeof restaurant.is_open === "boolean" ? (
              <Badge tone={restaurant.is_open ? "success" : "danger"}>
                {restaurant.is_open ? "Open" : "Closed"}
              </Badge>
            ) : null}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-ink-subtle">
          {restaurant.restaurant_id ? <span>{restaurant.restaurant_id}</span> : null}
          {typeof restaurant.eta_minutes === "number" ? (
            <span>ETA {restaurant.eta_minutes} min</span>
          ) : null}
          {typeof restaurant.price_band === "number" && restaurant.price_band > 0 ? (
            <span>{"₹".repeat(Math.min(4, restaurant.price_band))}</span>
          ) : null}
        </div>
      </CardHeader>

      {dishes.length > 0 ? (
        <CardContent className="space-y-2 pt-1">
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
