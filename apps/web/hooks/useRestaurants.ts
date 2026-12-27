"use client";

import { useCallback, useEffect, useState } from "react";
import { apiClient, ApiError } from "@/lib/api-client";
import { seedRestaurantCache } from "@/lib/restaurant-cache";
import type { RestaurantDiscoveryResponse, RestaurantListParams } from "@/lib/types";

export function useRestaurants(params: RestaurantListParams) {
  const [data, setData] = useState<RestaurantDiscoveryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const city = params.city;
  const query = params.query;
  const cuisine = params.cuisine;
  const vegOnly = params.veg_only;
  const maxPrice = params.max_price;
  const minRating = params.min_rating;
  const maxEtaMinutes = params.max_eta_minutes;
  const minSpice = params.min_spice;
  const includeClosed = params.include_closed;
  const limit = params.limit;

  const reload = useCallback(() => {
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    apiClient
      .listRestaurants(
        {
          city,
          query,
          cuisine,
          veg_only: vegOnly,
          max_price: maxPrice,
          min_rating: minRating,
          max_eta_minutes: maxEtaMinutes,
          min_spice: minSpice,
          include_closed: includeClosed,
          limit: limit ?? 20,
        },
        controller.signal,
      )
      .then((response) => {
        for (const item of response.results) {
          seedRestaurantCache(item.restaurant);
        }
        setData(response);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(
          err instanceof ApiError
            ? err.message
            : "Could not load restaurants right now. Please try again.",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [
    city,
    query,
    cuisine,
    vegOnly,
    maxPrice,
    minRating,
    maxEtaMinutes,
    minSpice,
    includeClosed,
    limit,
    reloadTick,
  ]);

  return { data, loading, error, reload };
}
