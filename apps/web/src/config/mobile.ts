// Mobile (<768px) app content: tool cards, hero slides, quick tools and per-tool copy.
import { Eraser, Palette, type LucideIcon } from "lucide-react";
import { toolPath } from "@/config/studio";
import type { ToolId } from "@/lib/types";

const P = "/images/homepage";

export type MobileTool = {
  id: ToolId;
  label: string;
  href: string;
  before: string;
  after: string;
  /** Short explanation for the ⓘ sheet on the tool page. */
  info: string;
  /** Label of the main upload tile. */
  input: string;
};

const tool = (id: ToolId, label: string, before: string, after: string, input: string, info: string): MobileTool => ({
  id, label, href: toolPath(id), before: `${P}/${before}.webp`, after: `${P}/${after}.webp`, input, info,
});

/** Home / Tools grid order (two columns). */
export const MOBILE_TOOLS: MobileTool[] = [
  tool("try-on", "AI model try-on", "product/denim-flat", "product/denim-model", "Clothing photo", "Upload a clothing photo and we dress an AI model in it, keeping every colour and detail."),
  tool("scenario-shoot", "Scenario shoot", "product/denim-flat", "product/denim-pose", "Clothing photo", "Pick a model and a scene from our photo library (studio, street, staircase, sunset, night…) and we shoot your garment there."),
  tool("change-pose", "Change pose", "product/denim-model", "product/denim-pose", "Model photo", "Same outfit, same model, a new pose. Pick a preset or upload a pose reference."),
  tool("model-changer", "Model changer", "models/denim", "models/heritage-denim", "Model photo", "Swap the person in a photo for a different AI model while the clothes stay the same."),
  tool("change-scene", "Change scene", "product/sweatshirt-studio", "models/sweatshirt", "Photo", "Move the shot to a new background: studio, street, beach or your own description."),
  tool("photo-angle", "Photo angle", "product/workwear-model", "product/workwear-pose", "Model photo", "Re-shoot the same look from another angle: front, 45°, side or back."),
  tool("colour-changer", "Colour changer", "models/track", "models/jersey", "Target clothing", "Recolour a garment to any colour you sell, keeping its fabric and folds."),
  tool("dress-try-on", "Dress & gown try-on", "product/sweatshirt-flat", "models/leather", "Clothing photo", "Try-on tuned for dresses, gowns, sarees and lehengas, with length and occasion controls."),
  tool("flat-lay", "Flat-lay", "product/workwear-model", "product/workwear-flat", "Clothing photo", "Turn a garment into a clean flat-lay product shot on the surface you choose."),
  tool("remove-background", "Remove background", "product/sweatshirt-studio", "product/sweatshirt-flat", "Photo", "Cut out the product or model and place it on transparent, white or a solid colour."),
  tool("enhance-image", "Enhance image", "product/sweatshirt-detail", "product/sweatshirt-studio", "Photo", "Upscale, denoise, sharpen and fix the lighting of any photo."),
];

export const mobileTool = (id: ToolId) => MOBILE_TOOLS.find((t) => t.id === id)!;
export const mobileToolBySlug = (slug: string) => MOBILE_TOOLS.find((t) => t.href.endsWith("/" + slug));

/** Utility tools for the Tools tab. */
export const UTILITY_TOOLS: ToolId[] = ["remove-background", "enhance-image", "flat-lay", "colour-changer"];

export const QUICK_TOOLS: { id: ToolId; label: string; icon: LucideIcon; badge?: string }[] = [
  { id: "colour-changer", label: "Colour changer", icon: Palette },
  { id: "remove-background", label: "Remove BG", icon: Eraser },
];

export const HERO_SLIDES: { title: [string, string]; cta: string; href: string; image: string; before?: string }[] = [
  { title: ["Your apparel.", "On any AI model."], cta: "AI Model Try-On", href: toolPath("try-on"), image: `${P}/hero/result.webp`, before: `${P}/hero/garment.webp` },
  { title: ["Same outfit.", "New pose."], cta: "Change Pose", href: toolPath("change-pose"), image: `${P}/product/denim-pose.webp`, before: `${P}/product/denim-model.webp` },
  { title: ["Pick a model.", "Pick a scene."], cta: "Scenario Shoot", href: toolPath("scenario-shoot"), image: `${P}/models/track.webp` },
];


/** Tiny neutral mint placeholder for next/image blur. */
export const BLUR =
  "data:image/svg+xml;charset=utf-8," +
  encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"><rect width="4" height="4" fill="#d6efee"/></svg>');
