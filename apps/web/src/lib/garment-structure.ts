// How the garment is built, as read by the server (backend app/quality/structure.py) or picked by the brand.
// No imports on purpose: tests/garment-structure.test.ts runs this file directly with node --test.

export const SLEEVE_LENGTHS = [
  { id: "sleeveless", label: "Sleeveless" },
  { id: "cap", label: "Cap sleeve" },
  { id: "short", label: "Short sleeve" },
  { id: "elbow", label: "Elbow length" },
  { id: "three_quarter", label: "Three-quarter" },
  { id: "full", label: "Full sleeve" },
] as const;

export const LEG_LENGTHS = [
  { id: "short", label: "Above the knee" },
  { id: "knee", label: "Knee length" },
  { id: "midi", label: "Below the knee" },
  { id: "full", label: "Full length" },
] as const;

/** Same bar as the server's MIN_CONFIDENCE: below it the value is not established and we ask. */
export const MIN_CONFIDENCE = 0.6;

type Garment = {
  confirmed?: { sleeve_length?: string; leg_length?: string };
  structure?: { attributes?: Record<string, { value: string | null; confidence: number }> };
};

export function establishedAttribute(garment: Garment | undefined, name: "sleeve_length" | "leg_length"): string | null {
  const picked = garment?.confirmed?.[name];
  if (picked) return picked;
  const a = garment?.structure?.attributes?.[name];
  return a && a.value && a.confidence >= MIN_CONFIDENCE ? a.value : null;
}

/** Which lengths matter for a garment type (UI categories, lib/types ApparelCategory). */
export function lengthFields(category: string): { sleeve: boolean; leg: boolean } {
  return { sleeve: category !== "Bottom", leg: category === "Bottom" || category === "Dress" };
}
