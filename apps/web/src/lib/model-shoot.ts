// Shoot Option 2: the customer's garment on a chosen model, placed in a library photo. Request body, picker filters
// and what may be continued with. The backend decides everything again (backend app/identity).
// No imports on purpose: tests/model-shoot.test.ts runs this file directly with node --test.

export type ModelCollection = "female" | "male";
export type ModelIdentity = { id: string; name: string; collection: ModelCollection; thumbnail_url: string };

export type ReferenceFilter =
  | "full_body" | "half_body" | "sitting" | "standing" | "side_profile" | "outdoor" | "studio" | "streetwear" | "lifestyle";

/** GET /v1/model-identities/{id}/references row: can this model wear this garment in this library photo? */
export type ModelReference = {
  style_id: string; name: string; compatible: boolean; reason: string | null; message: string | null;
  filters: ReferenceFilter[];
};

const FILTERS: { id: ReferenceFilter; label: string }[] = [
  { id: "full_body", label: "Full body" },
  { id: "half_body", label: "Half body" },
  { id: "standing", label: "Standing" },
  { id: "sitting", label: "Sitting" },
  { id: "side_profile", label: "Side profile" },
  { id: "studio", label: "Studio" },
  { id: "outdoor", label: "Outdoor" },
  { id: "streetwear", label: "Streetwear" },
  { id: "lifestyle", label: "Lifestyle" },
];

export type ModelShootInput = { apparelId: string; modelId: string; styleId: string; presetId: string; shots: number };

export type ModelShootBody = {
  Apparel_id: string;
  preset_id: string;
  num_images: number;
  prompt_mode: "realistic";
  style_id: string;
  generation_mode: "MODEL_IDENTITY_REFERENCE";
  model_identity_id: string;
};

export function modelShootBody(i: ModelShootInput): ModelShootBody {
  if (!i.modelId) throw new Error("Choose a model first.");
  if (!i.styleId || i.styleId === "none") throw new Error("Choose a reference photo first.");
  return {
    Apparel_id: i.apparelId,
    preset_id: i.presetId,
    num_images: i.shots,
    prompt_mode: "realistic",
    style_id: i.styleId,
    generation_mode: "MODEL_IDENTITY_REFERENCE",
    model_identity_id: i.modelId,
  };
}

/** Photos that can be used with this model and garment. */
export const usable = (rows: ModelReference[] | undefined): ModelReference[] => (rows ?? []).filter((r) => r.compatible);

/** Only filters that would show something. */
export function offeredFilters(rows: ModelReference[]): { id: ReferenceFilter | "all"; label: string }[] {
  const has = new Set(rows.flatMap((r) => r.filters));
  return [{ id: "all", label: "All" }, ...FILTERS.filter((f) => has.has(f.id))];
}

export const filterReferences = (rows: ModelReference[], filter: ReferenceFilter | "all"): ModelReference[] =>
  filter === "all" ? rows : rows.filter((r) => r.filters.includes(filter));
