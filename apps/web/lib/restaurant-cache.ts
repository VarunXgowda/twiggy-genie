/**
 * Lightweight in-memory restaurant summary cache for resolving readable restaurant
 * names on `/orders` and `/orders/[id]` via the existing `GET /api/restaurants/{id}`.
 * Never throws on individual lookup failures — callers gracefully fall back to `restaurant_id`.
 */

import { apiClient } from "./api-client";
import { isValidRestaurantId } from "./catalog-utils";
import type { RestaurantSummaryResponse } from "./types";

const cache = new Map<string, RestaurantSummaryResponse>();
const inFlight = new Map<string, Promise<RestaurantSummaryResponse | null>>();

export function getCachedRestaurant(restaurantId: string): RestaurantSummaryResponse | null {
  return cache.get(restaurantId) ?? null;
}

export function seedRestaurantCache(restaurant: RestaurantSummaryResponse): void {
  if (restaurant.restaurant_id) {
    cache.set(restaurant.restaurant_id, restaurant);
  }
}

export async function fetchRestaurantSummary(
  restaurantId: string,
): Promise<RestaurantSummaryResponse | null> {
  if (!isValidRestaurantId(restaurantId)) return null;
  const cached = cache.get(restaurantId);
  if (cached) return cached;

  const existing = inFlight.get(restaurantId);
  if (existing) return existing;

  const promise = apiClient
    .getRestaurant(restaurantId)
    .then((summary) => {
      cache.set(restaurantId, summary);
      return summary;
    })
    .catch(() => null)
    .finally(() => {
      inFlight.delete(restaurantId);
    });

  inFlight.set(restaurantId, promise);
  return promise;
}

export async function resolveRestaurantNameMap(
  restaurantIds: readonly string[],
): Promise<Record<string, string>> {
  const uniqueIds = Array.from(new Set(restaurantIds.filter(isValidRestaurantId)));
  const entries = await Promise.all(
    uniqueIds.map(async (id) => {
      const summary = await fetchRestaurantSummary(id);
      return [id, summary?.name ?? id] as const;
    }),
  );
  return Object.fromEntries(entries);
}
