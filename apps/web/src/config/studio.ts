// Content for the ShowPic studio screens. Swap image paths for real assets (local /public paths or full URLs).
import { Eraser, Gem, Mountain, Palette, PersonStanding, RotateCw, Shirt, Sparkles, User, UserRoundPlus, type LucideIcon } from "lucide-react";
import type { SiteImageId } from "@/config/site-images";
import type { AiModel, Angle, ApparelCategory, Pose, Scene, ToolId } from "@/lib/types";

const P = "/images/homepage";

export const CATEGORIES: ApparelCategory[] = ["Dress", "Top", "Bottom", "Set", "Outerwear"];
export const SCENES: Scene[] = ["Studio", "Street", "Beach", "Café", "Runway"];
export const POSES: Pose[] = ["Standing", "Walking", "Hand on hip", "Seated"];
export const ANGLES: Angle[] = ["Front", "45°", "Side", "Back"];
export const SHOT_COUNTS = [2, 4, 8] as const;
export const CREDITS_PER_SHOT = 1;
export const MAX_UPLOAD_MB = Number(process.env.NEXT_PUBLIC_MAX_UPLOAD_MB || 20);
export const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];

/** The upload step's photos. Nothing is uploaded until the user presses Continue, so a back photo can be added
 *  after the front without the flow jumping ahead. */
export type UploadPhotos<F> = { front: F | null; back: F | null };

/** A photo put in one slot (added or replaced). A back with no front becomes the front: never a back alone. */
export function placeUploadPhoto<F>(photos: UploadPhotos<F>, side: "front" | "back", file: F): UploadPhotos<F> {
  if (side === "back" && photos.front === null) return { front: file, back: null };
  return { ...photos, [side]: file };
}

/** Several photos dropped on one slot: the first goes there, the next fills the back. Extra photos are ignored. */
export function placeUploadPhotos<F>(photos: UploadPhotos<F>, side: "front" | "back", files: F[]): UploadPhotos<F> {
  let next = files[0] === undefined ? photos : placeUploadPhoto(photos, side, files[0]);
  if (files[1] !== undefined) next = placeUploadPhoto(next, side === "front" ? "back" : "front", files[1]);
  return next;
}

/** Front and back exchanged (the user put them in the other order). Needs both. */
export function swapUploadPhotos<F>(photos: UploadPhotos<F>): UploadPhotos<F> {
  return photos.front !== null && photos.back !== null ? { front: photos.back, back: photos.front } : photos;
}

/** One photo removed; removing the front promotes the back, so there is never a back without a front. */
export function removeUploadPhoto<F>(photos: UploadPhotos<F>, side: "front" | "back"): UploadPhotos<F> {
  return side === "back" ? { ...photos, back: null } : { front: photos.back, back: null };
}

export const canContinueUpload = (category: ApparelCategory | null, photos: UploadPhotos<unknown>): boolean =>
  category !== null && photos.front !== null;

/** Maps UI categories to the back end's garment categories. */
export const BACKEND_CATEGORY: Record<ApparelCategory, string> = {
  Dress: "dress", Top: "top", Bottom: "trousers", Set: "other", Outerwear: "jacket",
};

export const CATEGORY_REQUIRED = "Choose what kind of garment this is before uploading.";

/** The back end's category for the user's choice. There is no default: a garment sent as the wrong type is
 *  dressed as that type (audit 2026-12-28: jeans uploaded as the old "Top" default came back as a jacket), so a
 *  missing choice is refused here, before any file is uploaded. */
export function toBackendCategory(category: ApparelCategory | null | undefined): string {
  if (!category || !(category in BACKEND_CATEGORY)) throw new Error(CATEGORY_REQUIRED);
  return BACKEND_CATEGORY[category];
}

export const TOOLS: { id: ToolId; label: string; icon: LucideIcon }[] = [
  { id: "try-on", label: "AI model try-on", icon: User },
  { id: "dress-try-on", label: "Dress & gown try-on", icon: Gem },
  { id: "change-pose", label: "Change pose", icon: PersonStanding },
  { id: "model-changer", label: "Model changer", icon: UserRoundPlus },
  { id: "photo-angle", label: "Photo angle", icon: RotateCw },
  { id: "change-scene", label: "Change scene", icon: Mountain },
  { id: "colour-changer", label: "Colour changer", icon: Palette },
  { id: "remove-background", label: "Remove background", icon: Eraser },
  { id: "enhance-image", label: "Enhance image", icon: Sparkles },
  { id: "flat-lay", label: "Flat-lay", icon: Shirt },
];

/** Recommended tools on the home dashboard: image cards first, then icon action tiles. */
export const RECOMMENDED_TOOLS: { label: string; href: string; image?: SiteImageId; icon?: LucideIcon }[] = [
  { label: "AI model try-on", href: "/shoot?tool=try-on", image: "tool-try-on" },
  { label: "Dress & gown try-on", href: "/shoot?tool=dress-try-on", image: "tool-dress-try-on" },
  { label: "Change pose", href: "/shoot?tool=change-pose", image: "tool-change-pose" },
  { label: "Change scene", href: "/shoot?tool=change-scene", image: "tool-change-scene" },
  { label: "Model changer", href: "/shoot?tool=model-changer", icon: UserRoundPlus },
  { label: "Photo angle", href: "/shoot?tool=photo-angle", icon: RotateCw },
  { label: "Colour changer", href: "/shoot?tool=colour-changer", icon: Palette },
  { label: "Remove background", href: "/shoot?tool=remove-background", icon: Eraser },
  { label: "Enhance image", href: "/shoot?tool=enhance-image", icon: Sparkles },
  { label: "Flat-lay", href: "/shoot?tool=flat-lay", icon: Shirt },
];

export const HOME_IMAGES = {
  steps: ["home-step-1", "home-step-2", "home-step-3"] as SiteImageId[],
};

export const MOCK_MODELS: AiModel[] = [
  "denim", "track", "jersey", "leather", "workwear", "graphic-tee", "heritage-denim", "y2k",
].map((m, i) => ({
  id: `mock-model-${i + 1}`,
  name: ["Ava", "Kai", "Mira", "Leo", "Noor", "Sol", "Jun", "Isla"][i],
  thumbnailUrl: `${P}/models/${m}.webp`,
}));

/** Results the mock back end hands out, in order. */
export const MOCK_RESULTS = [
  `${P}/product/denim-model.webp`, `${P}/product/denim-pose.webp`, `${P}/models/denim.webp`,
  `${P}/models/heritage-denim.webp`, `${P}/product/workwear-model.webp`, `${P}/product/workwear-pose.webp`,
  `${P}/models/jersey.webp`, `${P}/models/sweatshirt.webp`,
];


export type ExampleImage = { slot: SiteImageId; label: string; inset?: SiteImageId };
export type ExamplePanel = { title: string; text: string; kind: "apparel" | "shoot"; images: ExampleImage[] };

export const EXAMPLES: ExamplePanel[] = [
  {
    title: "Apparel → on model",
    text: "One packshot in, a finished on-model photo out.",
    kind: "apparel",
    images: [
      { slot: "ex-apparel-1", label: "Denim jacket", inset: "ex-apparel-1-garment" },
      { slot: "ex-apparel-2", label: "Chore coat", inset: "ex-apparel-2-garment" },
      { slot: "ex-apparel-3", label: "Sweatshirt", inset: "ex-apparel-3-garment" },
      { slot: "ex-apparel-4", label: "Denim jacket, walking", inset: "ex-apparel-4-garment" },
      { slot: "ex-apparel-5", label: "Chore coat, side", inset: "ex-apparel-5-garment" },
    ],
  },
  {
    title: "Model shoot",
    text: "The same outfit in Studio, Street, Beach and Editorial scenes.",
    kind: "shoot",
    images: [
      { slot: "ex-shoot-1", label: "Studio" },
      { slot: "ex-shoot-2", label: "Street" },
      { slot: "ex-shoot-3", label: "Beach" },
      { slot: "ex-shoot-4", label: "Editorial" },
    ],
  },
];

export const toolSlug = (id: ToolId) => {
  if (id === "try-on") return "ai-model-tryon";
  if (id === "dress-try-on") return "dress-tryon";
  if (id === "flat-lay") return "flatlay";
  return id;
};
export const toolPath = (id: ToolId) => "/model-shoot/" + toolSlug(id);
