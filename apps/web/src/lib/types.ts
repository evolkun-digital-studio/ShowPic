// Shared types for the ShowPic studio screens (/, /shoot, /looks/[id]).

export type ApparelCategory = "Dress" | "Top" | "Bottom" | "Set" | "Outerwear";
export type Scene = "Studio" | "Street" | "Beach" | "Café" | "Runway";
export type Pose = "Standing" | "Walking" | "Hand on hip" | "Seated";
export type Angle = "Front" | "45°" | "Side" | "Back";
export type ToolId =
  | "try-on" | "dress-try-on" | "change-pose" | "model-changer" | "photo-angle" | "change-scene"
  | "colour-changer" | "remove-background" | "enhance-image" | "flat-lay" | "scenario-shoot";

export type UploadedApparel = { id: string; url: string; category: ApparelCategory; name: string };
export type AiModel = { id: string; name: string; thumbnailUrl: string };

export type ShootRequest = {
  apparelId: string;
  apparelUrl: string;
  apparelName: string;
  category: ApparelCategory;
  modelId: string;
  modelName: string;
  scene: Scene;
  pose?: Pose;
  shots: number;
  tool: ToolId;
  /** Guided flow (/shoot): server preset slug, library photo id ("none" = plain preset scene), camera, light and
   *  the model's look. All optional so older callers keep working. */
  presetSlug?: string;
  styleId?: string;
  camera?: string;
  light?: string;
  /** How closely the library photo is followed: match = copy its photography (camera / light are ignored),
   *  loose = the photo is mood only and camera / light win. */
  styleStrength?: "match" | "light_only" | "loose";
  gender?: string;
  skinTone?: string;
  /** More of the look (values from GET /v1/look-options); "any" leaves it open. */
  age?: string;
  bodyType?: string;
  hair?: string;
  /** A different model in each photo of the shoot. */
  varyModel?: boolean;
  sceneLabel?: string;
};

export type ShotImage = {
  id: string;
  url: string;
  pose: Pose;
  angle: Angle;
  scene: Scene;
  /** Real (signed-in) shoots only: position in the shoot, and the metadata-free download URL once the image is kept. */
  position?: number;
  downloadUrl?: string | null;
  /** A watermarked preview of an unkept image (real shoots); demo images are plain files. */
  preview?: boolean;
  /** Real shoots only (undefined for demo images, which count as allowed): free regenerations left / used, kept. */
  redosLeft?: number;
  redoCount?: number;
  kept?: boolean;
  /** Real shoots only: the output's own status. pending / generating = a regeneration is running (the old image is
   *  still shown); failed = the last regeneration failed (the previous image is still shown). */
  status?: "pending" | "generating" | "ready" | "needs_review" | "failed";
};

export type ShootStatus = "queued" | "processing" | "done" | "failed";

export type ShootResult = {
  id: string;
  status: ShootStatus;
  shots: number;
  images: ShotImage[];
  apparel: { name: string; url: string | null; category: string; sku: string };
  modelName: string;
  scene: Scene;
  error?: string | null;
  /** Real shoots: finalised (images can no longer be regenerated). */
  finalised?: boolean;
};

/** ready / rejected (photo problems) / analysis_failed (could not finish; retryable) / timed_out (still running). */
export type ApparelCheck = { status: "ready" | "rejected" | "analysis_failed" | "timed_out"; issues: string[]; warnings: string[] };

