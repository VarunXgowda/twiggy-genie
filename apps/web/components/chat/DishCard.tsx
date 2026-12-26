"use client";

import { useEffect, useState } from "react";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CheckCircleIcon, PlusIcon } from "@/components/ui/Icons";
import { useCart } from "@/hooks/useCart";
import type { SseDish } from "@/lib/sse-types";

const DISH_ID_RE = /^D\d{4}$/;

export interface DishCardProps {
  dish: SseDish;
  restaurantId?: string;
  restaurantName?: string;
}

function vegBadge(vegType: SseDish["veg_type"]): { label: string; tone: BadgeTone } | null {
  switch (vegType) {
    case "veg":
      return { label: "Veg", tone: "success" };
    case "egg":
      return { label: "Egg", tone: "warning" };
    case "nonveg":
      return { label: "Non-veg", tone: "danger" };
    default:
      return null;
  }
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

  const diet = vegBadge(dish.veg_type);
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
    <div className="flex flex-col gap-1.5 rounded-lg border border-border bg-paper px-3 py-2.5">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-ink">
            {dish.name ?? dish.dish_id ?? "Dish"}
          </p>
          {dish.dish_id ? (
            <p className="font-mono text-[10px] text-ink-subtle">{dish.dish_id}</p>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {typeof dish.price === "number" ? (
            <span className="font-mono text-sm font-semibold text-ink">
              ₹{dish.price}
            </span>
          ) : null}
          {canAdd ? (
            <Button
              type="button"
              size="sm"
              variant={justAdded ? "secondary" : "primary"}
              loading={isAddingThis}
              disabled={mutating}
              onClick={() => void handleAdd()}
              aria-label={`Add ${dish.name ?? dish.dish_id} to cart`}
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
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {diet ? <Badge tone={diet.tone}>{diet.label}</Badge> : null}
        {dish.jain_friendly ? <Badge tone="success">Jain</Badge> : null}
        {spice !== null ? (
          <Badge tone={spice >= 4 ? "accent" : "neutral"} className="font-mono">
            Spice {spice}/5
          </Badge>
        ) : null}
        {typeof dish.rating === "number" ? (
          <span className="font-mono text-[11px] text-ink-subtle">
            ★ {dish.rating.toFixed(1)}
          </span>
        ) : null}
        {typeof dish.eta_minutes === "number" ? (
          <span className="font-mono text-[11px] text-ink-subtle">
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
