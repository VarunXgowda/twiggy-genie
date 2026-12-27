import assert from "node:assert/strict";
import test from "node:test";

import {
  formatExcludedCounts,
  getEffectiveSessionStatus,
  isValidRestaurantId,
} from "../lib/catalog-utils.ts";
import {
  clearStoredToken,
  getStoredEmail,
  setStoredEmail,
  setStoredToken,
} from "../lib/token-store.ts";

test("isValidRestaurantId accepts exact R### catalog IDs and rejects invalid values", () => {
  assert.equal(isValidRestaurantId("R001"), true);
  assert.equal(isValidRestaurantId("R120"), true);
  assert.equal(isValidRestaurantId("R12"), false);
  assert.equal(isValidRestaurantId("R0001"), false);
  assert.equal(isValidRestaurantId("D0011"), false);
  assert.equal(isValidRestaurantId(""), false);
  assert.equal(isValidRestaurantId(null), false);
});

test("formatExcludedCounts summarizes positive counts cleanly and ignores zeros", () => {
  assert.equal(formatExcludedCounts(null), "");
  assert.equal(formatExcludedCounts({ diet: 0, allergen: 0 }), "");
  assert.equal(
    formatExcludedCounts({ diet: 92, allergen: 5, price: 0, query: 3 }),
    "92 diet · 5 allergen · 3 search",
  );
});

test("getEffectiveSessionStatus synchronizes chat header with live order state", () => {
  assert.equal(getEffectiveSessionStatus("IDLE", null), "IDLE");
  assert.equal(getEffectiveSessionStatus("PLACED", undefined), "PLACED");
  assert.equal(getEffectiveSessionStatus("PLACED", "DELIVERED"), "DELIVERED");
  assert.equal(getEffectiveSessionStatus("PLACED", "CANCELLED"), "CANCELLED");
});

test("token-store persists non-secret email hint in sessionStorage and clears on logout", () => {
  const store = new Map();
  const prevWindow = globalThis.window;
  globalThis.window = {
    sessionStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => {
        store.set(k, String(v));
      },
      removeItem: (k) => {
        store.delete(k);
      },
    },
  };
  try {
    setStoredToken("tok_test_placeholder", "2099-01-01T00:00:00Z");
    setStoredEmail("  diner@example.com  ");
    assert.equal(getStoredEmail(), "diner@example.com");
    clearStoredToken();
    assert.equal(getStoredEmail(), null);
    assert.equal(store.size, 0);
  } finally {
    globalThis.window = prevWindow;
  }
});
