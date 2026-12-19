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
  modelId: string;
  modelName: string;
  scene: Scene;
  pose?: Pose;
  shots: number;
  tool: ToolId;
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
};

export type LookEdit = { pose: Pose; angle: Angle; scene: Scene };
