// Top + bottom in one shoot (backend app/locked/outfit.py). With a top, hoodie, sweatshirt or jacket the customer
// may add the bottom it is worn with; both garments are then changed on the library photo.
// No imports on purpose: tests/outfit.test.ts runs this file directly with node --test.

/** UI garment types a bottom can be added to (ApparelCategory values). */
export const TOP_CATEGORIES = ["Top", "Outerwear"] as const;

/** The bottom's own type: each maps to a back-end garment category (preflight.CATEGORY_RULES "lower" slot). */
export const BOTTOM_TYPES = [
  { id: "Trousers", backend: "trousers" },
  { id: "Jeans", backend: "jeans" },
  { id: "Skirt", backend: "skirt" },
] as const;
export type BottomType = (typeof BOTTOM_TYPES)[number]["id"];

export const BOTTOM_TYPE_REQUIRED = "Choose what kind of bottom this is before adding its photo.";

export function canAddBottom(category: string | null | undefined): boolean {
  return !!category && (TOP_CATEGORIES as readonly string[]).includes(category);
}

/** Back-end garment categories by slot (backend app/locked/preflight.py CATEGORY_RULES, app/locked/outfit.py):
 *  an upper or outer garment may be paired with a lower one. */
export const TOP_BACKEND_CATEGORIES = ["top", "shirt", "tshirt", "knitwear", "jacket", "coat"] as const;
export const BOTTOM_BACKEND_CATEGORIES = ["trousers", "jeans", "skirt"] as const;

/** A saved garment (its back-end category) that a bottom can be added to. */
export const isTopGarment = (category: string | null | undefined): boolean =>
  !!category && (TOP_BACKEND_CATEGORIES as readonly string[]).includes(category.toLowerCase());

/** A saved garment (its back-end category) that can be worn as the bottom. */
export const isBottomGarment = (category: string | null | undefined): boolean =>
  !!category && (BOTTOM_BACKEND_CATEGORIES as readonly string[]).includes(category.toLowerCase());

export function bottomBackendCategory(type: BottomType | null | undefined): string {
  const t = BOTTOM_TYPES.find((b) => b.id === type);
  if (!t) throw new Error(BOTTOM_TYPE_REQUIRED);
  return t.backend;
}

/** Scan state of the bottom, as the rest of the flow needs it. */
export type BottomScan = "none" | "checking" | "ready" | "rejected";

/** Whether the flow may move on: no bottom, or a bottom that passed its check. A rejected or still-checking
 *  bottom blocks until it passes or is removed (never silently dropped from the shoot). */
export const bottomAllowsContinue = (scan: BottomScan): boolean => scan === "none" || scan === "ready";
