import type {
  CartResponse,
  DishSummaryResponse,
  OrderItemResponse,
  RestaurantMenuResponse,
} from "./types";

export interface OrderAgainEligibleItem {
  dish: DishSummaryResponse;
  quantity: number;
  oldUnitPrice: number;
  newUnitPrice: number;
  priceChanged: boolean;
}

export interface OrderAgainSkippedItem {
  dishId: string;
  name: string;
  quantity: number;
  reason: string;
}

export interface OrderAgainEvaluation {
  restaurantClosed: boolean;
  restaurantName: string;
  eligible: OrderAgainEligibleItem[];
  skipped: OrderAgainSkippedItem[];
}

export interface OrderAgainAddedItem {
  dishId: string;
  name: string;
  quantity: number;
  oldUnitPrice: number;
  newUnitPrice: number;
  priceChanged: boolean;
  warnings: string[];
}

export interface OrderAgainResult {
  restaurantId: string;
  restaurantName: string;
  added: OrderAgainAddedItem[];
  skipped: OrderAgainSkippedItem[];
  warnings: string[];
  conflictRestaurantName?: string;
}

export function needsCartReplacement(
  currentCart: CartResponse | null,
  targetRestaurantId: string,
): boolean {
  if (!currentCart || currentCart.items.length === 0) return false;
  const activeRestId = currentCart.restaurant?.restaurant_id;
  if (!activeRestId) return false;
  return activeRestId !== targetRestaurantId;
}

export function canOrderAgain(status: string): boolean {
  return status === "DELIVERED" || status === "CANCELLED";
}

export function evaluateOrderAgainMenu(
  orderItems: readonly OrderItemResponse[],
  menu: RestaurantMenuResponse,
): OrderAgainEvaluation {
  const restaurantName = menu.restaurant.name || menu.restaurant.restaurant_id;
  if (!menu.restaurant.is_open) {
    return {
      restaurantClosed: true,
      restaurantName,
      eligible: [],
      skipped: orderItems.map((item) => ({
        dishId: item.dish_id,
        name: item.name,
        quantity: item.quantity,
        reason: `${restaurantName} is currently closed.`,
      })),
    };
  }

  const safeDishById = new Map<string, DishSummaryResponse>();
  for (const dish of menu.dishes) {
    safeDishById.set(dish.dish_id, dish);
  }

  const eligible: OrderAgainEligibleItem[] = [];
  const skipped: OrderAgainSkippedItem[] = [];

  for (const item of orderItems) {
    const safeDish = safeDishById.get(item.dish_id);
    if (!safeDish) {
      skipped.push({
        dishId: item.dish_id,
        name: item.name,
        quantity: item.quantity,
        reason:
          menu.hidden_unsafe_count > 0
            ? "Unavailable or excluded by your current diet/allergen settings."
            : "No longer available on this menu.",
      });
      continue;
    }

    eligible.push({
      dish: safeDish,
      quantity: item.quantity,
      oldUnitPrice: item.unit_price,
      newUnitPrice: safeDish.price,
      priceChanged: safeDish.price !== item.unit_price,
    });
  }

  return {
    restaurantClosed: false,
    restaurantName,
    eligible,
    skipped,
  };
}
