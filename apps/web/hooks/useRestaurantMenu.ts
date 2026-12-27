"use client";

import { useCallback, useEffect, useState } from "react";
import { apiClient, ApiError } from "@/lib/api-client";
import { isValidRestaurantId } from "@/lib/catalog-utils";
import { seedRestaurantCache } from "@/lib/restaurant-cache";
import type { RestaurantMenuParams, RestaurantMenuResponse } from "@/lib/types";

export function useRestaurantMenu(
  restaurantId: string,
  params: RestaurantMenuParams = {},
) {
  const [data, setData] = useState<RestaurantMenuResponse | null>(null);
  const [loading, setLoading] = useState(Boolean(restaurantId));
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);

  const query = params.query;
  const vegOnly = params.veg_only;
  const maxPrice = params.max_price;
  const minSpice = params.min_spice;
  const maxEtaMinutes = params.max_eta_minutes;
  const limit = params.limit;

  const reload = useCallback(() => {
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!restaurantId || !isValidRestaurantId(restaurantId)) {
      setLoading(false);
      setData(null);
      setNotFound(true);
      setError("The restaurant identifier in this link is not valid.");
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setNotFound(false);

    apiClient
      .getRestaurantMenu(
        restaurantId,
        {
          query,
          veg_only: vegOnly,
          max_price: maxPrice,
          min_spice: minSpice,
          max_eta_minutes: maxEtaMinutes,
          limit: limit ?? 100,
        },
        controller.signal,
      )
      .then((response) => {
        seedRestaurantCache(response.restaurant);
        setData(response);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (err instanceof ApiError && err.isNotFound) {
          setNotFound(true);
          setError("This restaurant could not be found.");
        } else {
          setError(
            err instanceof ApiError
              ? err.message
              : "Could not load this restaurant's menu right now.",
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [restaurantId, query, vegOnly, maxPrice, minSpice, maxEtaMinutes, limit, reloadTick]);

  return { data, loading, error, notFound, reload };
}
