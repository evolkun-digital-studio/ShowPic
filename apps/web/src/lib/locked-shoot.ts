// Request body of the reference-locked shoot (POST /v1/shoots with reference_locked). The selected library
// photograph sets the person, pose, background, camera and light, so the body carries only the garment, the photo,
// the scene preset (price) and how many images. No look, camera, light, brand model or custom text is ever sent;
// the server also resets them if an old client does (backend app/ai/tools/base.py TryParams).
// No imports on purpose: tests/locked-shoot.test.ts runs this file directly with node --test.

export type LockedShootInput = {
  apparelId: string; presetId: string; styleId: string; shots: number;
  /** Optional bottom worn with a top, hoodie, sweatshirt or jacket (lib/outfit.ts): both garments change. */
  bottomApparelId?: string | null;
};

export type LockedShootBody = {
  Apparel_id: string;
  preset_id: string;
  num_images: number;
  prompt_mode: "realistic";
  style_id: string;
  reference_locked: true;
  bottom_apparel_id?: string;
};

export function lockedShootBody(i: LockedShootInput): LockedShootBody {
  if (!i.styleId || i.styleId === "none") throw new Error("Choose a library photo first.");
  return {
    Apparel_id: i.apparelId,
    preset_id: i.presetId,
    num_images: i.shots,
    prompt_mode: "realistic",
    style_id: i.styleId,
    reference_locked: true,
    ...(i.bottomApparelId ? { bottom_apparel_id: i.bottomApparelId } : {}),
  };
}

/** GET /v1/reference-compatibility row: can this garment be generated on this library photo? */
export type ReferenceCompatibility = {
  style_id: string;
  name: string;
  compatible: boolean;
  reason: string | null;
  message: string | null;
};

/** Library photos the customer may pick, in the given order: a photo the server did not list, or listed as
 *  incompatible, is not selectable. Without an answer yet (undefined) nothing is selectable. */
export function selectableStyles(styleIds: string[], verdicts: ReferenceCompatibility[] | undefined): Set<string> {
  const ok = new Set((verdicts ?? []).filter((v) => v.compatible).map((v) => v.style_id));
  return new Set(styleIds.filter((id) => ok.has(id)));
}
