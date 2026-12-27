"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CheckCircleIcon, ClockIcon, FlameIcon, PlusIcon, StarIcon } from "@/components/ui/Icons";
import { VegMark } from "@/components/ui/VegMark";
import { useCart } from "@/hooks/useCart";
import type { SseDish } from "@/lib/sse-types";

const DISH_ID_RE = /^D\d{4}$/;

export interface DishCardProps {
  dish: SseDish;
  restaurantId?: string;
  restaurantName?: string;
}

export function DishCard({ dish, restaurantId, restaurantName }: DishCardProps) {
  const { addItem, mutating, mutatingDishId } = useCart();
  const [justAdded, setJustAdded] = useState(false);
  const [inlineError, setInlineError] = useState<string | null>(null);

  useEffect(() => {
    if (!justAdded) return;
    const timer = window.setTimeout(() => setJustAdded(false), 1800);
    return () => window.clearTimeout(timer);
  }, [justAdded]);

  const spice =
    typeof dish.spice_level === "number" && dish.spice_level >= 0
      ? Math.min(5, Math.round(dish.spice_level))
      : null;

  const canAdd = Boolean(dish.dish_id && DISH_ID_RE.test(dish.dish_id));
  const isAddingThis = mutating && mutatingDishId === dish.dish_id;

  async function handleAdd() {
    if (!dish.dish_id || !canAdd || mutating) return;
    setInlineError(null);
    const result = await addItem({
      dishId: dish.dish_id,
      dishName: dish.name,
      restaurantId: dish.restaurant_id ?? restaurantId,
      restaurantName,
      quantity: 1,
    });
    if (result.ok) {
      setJustAdded(true);
    } else if (!result.conflict && result.errorMessage) {
      setInlineError(result.errorMessage);
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-[12px] border border-border bg-paper/75 px-3.5 py-2.5 transition-colors hover:border-border-strong hover:bg-surface">
      <div className="flex items-start justify-between gap-2.5">
        <div className="flex min-w-0 items-start gap-2">
          {dish.veg_type ? (
            <VegMark type={dish.veg_type} className="mt-1 shrink-0" />
          ) : null}
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-ink">
              {dish.name ?? dish.dish_id ?? "Dish"}
            </p>
            {typeof dish.price === "number" ? (
              <p className="mt-0.5 text-sm font-bold tabular-nums text-ink">
                ₹{dish.price}
              </p>
            ) : null}
          </div>
        </div>

        {canAdd ? (
          <Button
            type="button"
            size="sm"
            variant={justAdded ? "secondary" : "primary"}
            loading={isAddingThis}
            disabled={mutating}
            onClick={() => void handleAdd()}
            aria-label={`Add ${dish.name ?? dish.dish_id} to cart`}
            className="shrink-0"
          >
            {justAdded ? (
              <>
                <CheckCircleIcon size={13} className="text-success" />
                Added
              </>
            ) : (
              <>
                <PlusIcon size={13} />
                Add
              </>
            )}
          </Button>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {dish.jain_friendly ? <Badge tone="success">Jain</Badge> : null}
        {spice !== null && spice >= 2 ? (
          <Badge tone={spice >= 4 ? "accent" : "neutral"} className="gap-1 tabular-nums">
            <FlameIcon size={11} />
            Spice {spice}/5
          </Badge>
        ) : null}
        {typeof dish.rating === "number" ? (
          <span className="inline-flex items-center gap-0.5 text-[11px] font-medium tabular-nums text-ink-subtle">
            <StarIcon size={11} className="fill-saffron text-saffron" />
            {dish.rating.toFixed(1)}
          </span>
        ) : null}
        {typeof dish.eta_minutes === "number" ? (
          <span className="inline-flex items-center gap-0.5 text-[11px] tabular-nums text-ink-subtle">
            <ClockIcon size={11} />
            {dish.eta_minutes} min
          </span>
        ) : null}
      </div>

      {dish.allergens && dish.allergens.length > 0 ? (
        <p className="text-[11px] text-ink-subtle">
          Allergens: {dish.allergens.map((a) => a.replace(/_/g, " ")).join(", ")}
        </p>
      ) : null}

      {inlineError ? (
        <p role="alert" className="text-[11px] font-medium text-danger">
          {inlineError}
        </p>
      ) : null}
    </div>
  );
}
