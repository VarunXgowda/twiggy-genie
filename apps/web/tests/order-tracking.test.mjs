import assert from "node:assert/strict";
import test from "node:test";
import {
  ORDER_LIFECYCLE_STEPS,
  getNextReconnectDelayMs,
  getOrderStatusLabel,
  getOrderStepIndex,
  isCancellableStatus,
  isTerminalStatus,
  mergeOrderHistory,
} from "../lib/order-tracking.ts";

test("lifecycle steps are in exact canonical 5-state order", () => {
  assert.deepEqual(ORDER_LIFECYCLE_STEPS, [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
  ]);
  assert.equal(getOrderStepIndex("PLACED"), 0);
  assert.equal(getOrderStepIndex("ACCEPTED"), 1);
  assert.equal(getOrderStepIndex("PREPARING"), 2);
  assert.equal(getOrderStepIndex("OUT_FOR_DELIVERY"), 3);
  assert.equal(getOrderStepIndex("DELIVERED"), 4);
  assert.equal(getOrderStepIndex("CANCELLED"), -1);
  assert.equal(getOrderStatusLabel("PLACED"), "Order placed");
  assert.equal(getOrderStatusLabel("ACCEPTED"), "Restaurant accepted the order");
  assert.equal(getOrderStatusLabel("PREPARING"), "Food is being prepared");
  assert.equal(getOrderStatusLabel("OUT_FOR_DELIVERY"), "Order is on its way");
  assert.equal(getOrderStatusLabel("DELIVERED"), "Order delivered");
});

test("cancellable and terminal state guards match backend rules", () => {
  assert.equal(isCancellableStatus("PLACED"), true);
  assert.equal(isCancellableStatus("ACCEPTED"), true);
  assert.equal(isCancellableStatus("PREPARING"), false);
  assert.equal(isCancellableStatus("OUT_FOR_DELIVERY"), false);
  assert.equal(isCancellableStatus("DELIVERED"), false);
  assert.equal(isCancellableStatus("CANCELLED"), false);

  assert.equal(isTerminalStatus("PLACED"), false);
  assert.equal(isTerminalStatus("ACCEPTED"), false);
  assert.equal(isTerminalStatus("PREPARING"), false);
  assert.equal(isTerminalStatus("OUT_FOR_DELIVERY"), false);
  assert.equal(isTerminalStatus("DELIVERED"), true);
  assert.equal(isTerminalStatus("CANCELLED"), true);
});

test("mergeOrderHistory deduplicates duplicate/replayed SSE events and preserves order", () => {
  const step1 = mergeOrderHistory([], [{ status: "PLACED", at: "2026-12-26T10:00:00Z" }], "PLACED");
  assert.equal(step1.status, "PLACED");
  assert.deepEqual(step1.history, [{ status: "PLACED", at: "2026-12-26T10:00:00Z" }]);

  // Replay of PLACED + new ACCEPTED + PREPARING out-of-order still emits canonical once each.
  const step2 = mergeOrderHistory(
    step1.history,
    [
      { status: "PLACED", at: "2026-12-26T10:99:99Z" },
      { status: "PREPARING", at: "2026-12-26T10:02:00Z" },
      { status: "ACCEPTED", at: "2026-12-26T10:01:00Z" },
      { status: "ACCEPTED", at: "2026-12-26T10:01:30Z" },
    ],
    "PREPARING",
  );
  assert.equal(step2.status, "PREPARING");
  assert.deepEqual(step2.history, [
    { status: "PLACED", at: "2026-12-26T10:00:00Z" },
    { status: "ACCEPTED", at: "2026-12-26T10:01:00Z" },
    { status: "PREPARING", at: "2026-12-26T10:02:00Z" },
  ]);

  const step3 = mergeOrderHistory(
    step2.history,
    [
      { status: "OUT_FOR_DELIVERY", at: "2026-12-26T10:03:00Z" },
      { status: "DELIVERED", at: "2026-12-26T10:04:00Z" },
      { status: "DELIVERED", at: "2026-12-26T10:04:30Z" },
    ],
    "DELIVERED",
  );
  assert.equal(step3.status, "DELIVERED");
  assert.deepEqual(
    step3.history.map((e) => e.status),
    ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"],
  );
});

test("mergeOrderHistory never displays DELIVERED after CANCELLED", () => {
  const cancelled = mergeOrderHistory(
    [
      { status: "PLACED", at: "2026-12-26T10:00:00Z" },
      { status: "ACCEPTED", at: "2026-12-26T10:01:00Z" },
    ],
    [
      { status: "CANCELLED", at: "2026-12-26T10:01:30Z" },
      { status: "DELIVERED", at: "2026-12-26T10:05:00Z" },
    ],
    "CANCELLED",
  );
  assert.equal(cancelled.status, "CANCELLED");
  assert.deepEqual(
    cancelled.history.map((e) => e.status),
    ["PLACED", "ACCEPTED", "CANCELLED"],
  );
});

test("bounded exponential backoff stops after maxAttempts", () => {
  assert.equal(getNextReconnectDelayMs(0, 3, 1000), 1000);
  assert.equal(getNextReconnectDelayMs(1, 3, 1000), 2000);
  assert.equal(getNextReconnectDelayMs(2, 3, 1000), 4000);
  assert.equal(getNextReconnectDelayMs(3, 3, 1000), null);
  assert.equal(getNextReconnectDelayMs(-1, 3, 1000), null);
});
