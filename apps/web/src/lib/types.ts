// Shared types for the ShowPic studio screens (/, /shoot, /looks/[id]).

export type ApparelCategory = "Dress" | "Top" | "Bottom" | "Set" | "Outerwear";
export type Scene = "Studio" | "Street" | "Beach" | "Café" | "Runway";
export type Pose = "Standing" | "Walking" | "Hand on hip" | "Seated";
export type Angle = "Front" | "45°" | "Side" | "Back";
export type ToolId =
  | "try-on" | "dress-try-on" | "change-pose" | "model-changer" | "photo-angle" | "change-scene"
  | "colour-changer" | "remove-background" | "enhance-image" | "flat-lay";

export type UploadedApparel = { id: string; url: string; category: ApparelCategory; name: string };
export type AiModel = { id: string; name: string; thumbnailUrl: string };

export type ShootRequest = {
  apparelId: string;
  apparelUrl: string;
  apparelName: string;
  category: ApparelCategory;
  /** Display label only (demo shoots); the library photo is the model. */
  modelName: string;
  scene: Scene;
  pose?: Pose;
  shots: number;
  tool: ToolId;
  /** Reference-locked flow (/shoot): the server preset (price) and the selected library photo. The photo is the
   *  person, pose, background, camera and light: there is nothing else to choose (lib/locked-shoot.ts). */
  presetSlug?: string;
  styleId: string;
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
  /** Real shoots: false when a mandatory quality check failed or could not be verified (keep / download refused). */
  accepted?: boolean;
  blockedReason?: string | null;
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

/** sleeveLength / legLength: read from the garment photo by the server; null = it could not tell (we ask). */
export type ApparelCheck = {
  status: "ready" | "rejected"; issues: string[]; warnings: string[];
  sleeveLength?: string | null; legLength?: string | null;
};

