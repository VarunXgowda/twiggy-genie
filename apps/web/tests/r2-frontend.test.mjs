import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  DEFAULT_CUISINE_IMAGE,
  formatPriceBand,
  getCuisineImage,
  HERO_SPREAD_IMAGE,
} from "../lib/food-assets.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(webRoot, "..", "..");

function assetExistsOnDisk(publicPath) {
  assert.ok(
    publicPath.startsWith("/images/"),
    `Expected local /images/ asset path, got: ${publicPath}`,
  );
  const fullPath = path.join(webRoot, "public", publicPath.slice(1));
  return fs.existsSync(fullPath);
}

test("hero spread illustration exists locally under public/images", () => {
  assert.equal(assetExistsOnDisk(HERO_SPREAD_IMAGE), true);
  assert.equal(assetExistsOnDisk(DEFAULT_CUISINE_IMAGE), true);
});

test("every cuisine in restaurants.json maps to an existing distinct local SVG", () => {
  const restaurantsPath = path.join(repoRoot, "twiggy_genie_v1", "restaurants.json");
  const raw = fs.readFileSync(restaurantsPath, "utf8");
  const restaurants = JSON.parse(raw);
  const cuisines = [...new Set(restaurants.map((r) => r.cuisine))].sort();

  assert.equal(cuisines.length, 8, `Expected 8 canonical cuisines, found ${cuisines.length}`);

  const seenAssets = new Set();
  for (const cuisine of cuisines) {
    const asset = getCuisineImage(cuisine);
    assert.notEqual(
      asset,
      DEFAULT_CUISINE_IMAGE,
      `Cuisine "${cuisine}" should map to dedicated artwork, not default hero`,
    );
    assert.equal(assetExistsOnDisk(asset), true, `Missing asset for ${cuisine}: ${asset}`);
    seenAssets.add(asset);
  }
  assert.equal(seenAssets.size, cuisines.length, "Each cuisine should use a distinct illustration");
});

test("getCuisineImage handles case, whitespace, null, and unknown cuisines safely", () => {
  assert.equal(getCuisineImage("  SOUTH INDIAN "), "/images/cuisine-south-indian.svg");
  assert.equal(getCuisineImage(null), DEFAULT_CUISINE_IMAGE);
  assert.equal(getCuisineImage(undefined), DEFAULT_CUISINE_IMAGE);
  assert.equal(getCuisineImage("Unknown Cuisine"), DEFAULT_CUISINE_IMAGE);
});

test("formatPriceBand formats valid bands and ignores invalid values", () => {
  assert.equal(formatPriceBand(1), "₹");
  assert.equal(formatPriceBand(2), "₹₹");
  assert.equal(formatPriceBand(3), "₹₹₹");
  assert.equal(formatPriceBand(4), "₹₹₹₹");
  assert.equal(formatPriceBand(9), "₹₹₹₹");
  assert.equal(formatPriceBand(0), "");
  assert.equal(formatPriceBand(-1), "");
  assert.equal(formatPriceBand(null), "");
  assert.equal(formatPriceBand(undefined), "");
  assert.equal(formatPriceBand(Number.NaN), "");
});
