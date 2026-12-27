import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { formatConsentStateLabel } from "../lib/chat-utils.ts";
import {
  canOrderAgain,
  evaluateOrderAgainMenu,
  needsCartReplacement,
} from "../lib/order-again.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, "..");

function makeMenu(overrides = {}) {
  return {
    restaurant: {
      restaurant_id: "R001",
      name: "Chaat Hub 1",
      city: "Bengaluru",
      cuisine: "South Indian",
      rating: 4.3,
      opens: "08:00",
      closes: "22:00",
      is_open: true,
      price_band: 2,
      eta_minutes: 30,
      eta: null,
      ...(overrides.restaurant ?? {}),
    },
    dishes: overrides.dishes ?? [
      {
        dish_id: "D0011",
        restaurant_id: "R001",
        name: "Idli Sambar (Combo)",
        veg_type: "veg",
        jain_friendly: false,
        spice_level: 2,
        allergens: [],
        price: 360,
        prep_minutes: 15,
        rating: 4.4,
        eta_minutes: 30,
        eta: {
          distance_km: 3.1,
          travel_minutes: 15,
          prep_minutes: 15,
          eta_minutes: 30,
          eta_basis: "city_centroid",
        },
        warnings: [],
      },
    ],
    hidden_unsafe_count: overrides.hidden_unsafe_count ?? 0,
    excluded_counts: {
      diet: 0,
      allergen: 0,
      price: 0,
      eta: 0,
      spice: 0,
      veg_only: 0,
      query: 0,
    },
    total_safe_matching: (overrides.dishes ?? [1]).length,
  };
}

test("canOrderAgain allows only terminal DELIVERED and CANCELLED orders", () => {
  assert.equal(canOrderAgain("DELIVERED"), true);
  assert.equal(canOrderAgain("CANCELLED"), true);
  assert.equal(canOrderAgain("PLACED"), false);
  assert.equal(canOrderAgain("ACCEPTED"), false);
  assert.equal(canOrderAgain("PREPARING"), false);
  assert.equal(canOrderAgain("OUT_FOR_DELIVERY"), false);
});

test("evaluateOrderAgainMenu blocks all items when restaurant is closed", () => {
  const result = evaluateOrderAgainMenu(
    [{ dish_id: "D0011", name: "Idli Sambar (Combo)", quantity: 1, unit_price: 343, line_total: 343 }],
    makeMenu({ restaurant: { is_open: false } }),
  );
  assert.equal(result.restaurantClosed, true);
  assert.equal(result.eligible.length, 0);
  assert.equal(result.skipped.length, 1);
  assert.match(result.skipped[0].reason, /closed/i);
});

test("evaluateOrderAgainMenu flags price changes and skips unsafe or missing items", () => {
  const result = evaluateOrderAgainMenu(
    [
      { dish_id: "D0011", name: "Idli Sambar (Combo)", quantity: 2, unit_price: 343, line_total: 686 },
      { dish_id: "D0099", name: "Peanut Chutney Dosa", quantity: 1, unit_price: 180, line_total: 180 },
    ],
    makeMenu({ hidden_unsafe_count: 1 }),
  );
  assert.equal(result.restaurantClosed, false);
  assert.equal(result.eligible.length, 1);
  assert.equal(result.eligible[0].dish.dish_id, "D0011");
  assert.equal(result.eligible[0].oldUnitPrice, 343);
  assert.equal(result.eligible[0].newUnitPrice, 360);
  assert.equal(result.eligible[0].priceChanged, true);

  assert.equal(result.skipped.length, 1);
  assert.equal(result.skipped[0].dishId, "D0099");
  assert.match(result.skipped[0].reason, /diet\/allergen/i);
});

test("evaluateOrderAgainMenu reports unavailable when hidden_unsafe_count is zero", () => {
  const result = evaluateOrderAgainMenu(
    [{ dish_id: "D9999", name: "Seasonal Halwa", quantity: 1, unit_price: 120, line_total: 120 }],
    makeMenu({ hidden_unsafe_count: 0 }),
  );
  assert.equal(result.eligible.length, 0);
  assert.equal(result.skipped.length, 1);
  assert.match(result.skipped[0].reason, /no longer available/i);
});

test("needsCartReplacement triggers only for non-empty carts from a different restaurant", () => {
  assert.equal(needsCartReplacement(null, "R001"), false);
  assert.equal(
    needsCartReplacement({ items: [], restaurant: null }, "R001"),
    false,
  );
  assert.equal(
    needsCartReplacement(
      { items: [{ dish_id: "D0011" }], restaurant: { restaurant_id: "R001" } },
      "R001",
    ),
    false,
  );
  assert.equal(
    needsCartReplacement(
      { items: [{ dish_id: "D0020" }], restaurant: { restaurant_id: "R002" } },
      "R001",
    ),
    true,
  );
});

test("formatConsentStateLabel turns raw enums into readable labels", () => {
  assert.equal(formatConsentStateLabel("IDLE"), "Ready");
  assert.equal(formatConsentStateLabel("AWAITING_CONFIRMATION"), "Awaiting confirm");
  assert.equal(formatConsentStateLabel("AWAITING_HIGH_VALUE_CONFIRMATION"), "Confirm again");
  assert.equal(formatConsentStateLabel("DELIVERED"), "Delivered");
  assert.equal(formatConsentStateLabel("CUSTOM_STATE"), "Custom state");
});

test("legacy unused SidePanel.tsx component has been removed", () => {
  const sidePanelPath = path.join(webRoot, "components", "shell", "SidePanel.tsx");
  assert.equal(fs.existsSync(sidePanelPath), false);
});
