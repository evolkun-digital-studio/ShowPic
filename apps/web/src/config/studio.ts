// Content for the ShowPic studio screens. Swap image paths for real assets (local /public paths or full URLs).
import { Eraser, Palette, RotateCw, Shirt, Sparkles, UserRoundPlus, type LucideIcon } from "lucide-react";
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

/** Maps UI categories to the back end's garment categories. */
export const BACKEND_CATEGORY: Record<ApparelCategory, string> = {
  Dress: "dress", Top: "top", Bottom: "trousers", Set: "other", Outerwear: "jacket",
};

export const TOOLS: { id: ToolId; label: string }[] = [
  { id: "try-on", label: "AI model try-on" },
  { id: "dress-try-on", label: "Dress & gown try-on" },
  { id: "change-pose", label: "Change pose" },
  { id: "model-changer", label: "Model changer" },
  { id: "photo-angle", label: "Photo angle" },
  { id: "change-scene", label: "Change scene" },
  { id: "colour-changer", label: "Colour changer" },
  { id: "remove-background", label: "Remove background" },
  { id: "enhance-image", label: "Enhance image" },
  { id: "flat-lay", label: "Flat-lay" },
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
