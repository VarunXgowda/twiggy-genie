/**
 * Pure deterministic mapping from verified backend cuisines to locally bundled
 * SVG artwork inside `apps/web/public/images/` (CSP `img-src 'self'` compliant).
 */

const CUISINE_IMAGE_MAP: Record<string, string> = {
  biryani: "/images/cuisine-biryani.svg",
  "south indian": "/images/cuisine-south-indian.svg",
  "north indian": "/images/cuisine-north-indian.svg",
  chinese: "/images/cuisine-chinese.svg",
  desserts: "/images/cuisine-desserts.svg",
  healthy: "/images/cuisine-healthy.svg",
  seafood: "/images/cuisine-seafood.svg",
  "street food": "/images/cuisine-street-food.svg",
};

export const HERO_SPREAD_IMAGE = "/images/hero-spread.svg";
export const DEFAULT_CUISINE_IMAGE = "/images/hero-spread.svg";

export function getCuisineImage(cuisine?: string | null): string {
  if (!cuisine) return DEFAULT_CUISINE_IMAGE;
  const key = cuisine.trim().toLowerCase();
  return CUISINE_IMAGE_MAP[key] ?? DEFAULT_CUISINE_IMAGE;
}

export function formatPriceBand(band?: number | null): string {
  if (typeof band !== "number" || !Number.isFinite(band) || band <= 0) return "";
  return "₹".repeat(Math.min(4, Math.max(1, Math.round(band))));
}
