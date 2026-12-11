import type { CSSProperties } from "react";

export type ImageSlot = {
  id: string;
  /** Public URL or object key relative to NEXT_PUBLIC_ASSET_BASE_URL. */
  src: string;
  alt: string;
  fallback: string;
  aspectRatio: string;
  objectFit: CSSProperties["objectFit"];
  objectPosition: string;
  width?: number;
  height?: number;
};

// Each key is independent: replace its src with a public URL, local path, or R2 object key.
// The default object keys are requested only when an asset base URL is configured.
const models = ["denim", "track", "jersey", "leather", "workwear", "graphic-tee", "heritage-denim", "y2k", "sweatshirt"];

// Generated example photography is bundled locally; each slot can still be replaced independently in R2.
function localPhoto(id: string): string {
  const hero: Record<string, string> = { "hero-Apparel": "hero/Apparel", "hero-model": "hero/model", "hero-result": "hero/result" };
  if (hero[id]) return hero[id];
  if (id === "on-model-Apparel") return "product/denim-flat";
  if (id.startsWith("on-model-result-")) return Number(id.slice(-1)) === 2 ? "product/denim-pose" : "product/denim-model";
  if (id === "product-original") return "product/sweatshirt-flat";
  if (id === "product-result") return "product/sweatshirt-studio";
  if (id.startsWith("product-detail-")) return "product/sweatshirt-detail";
  if (id === "how-Apparel") return "product/workwear-flat";
  if (id.startsWith("how-result-")) return Number(id.slice(-1)) === 2 ? "product/workwear-pose" : "product/workwear-model";
  if (id === "editorial-main") return "models/leather";
  if (id.startsWith("benefit-1-")) return "product/denim-model";
  if (id.startsWith("benefit-3-")) return "product/workwear-model";
  const number = Number(id.match(/(\d+)$/)?.[1] || 1);
  return `models/${models[(number - 1) % models.length]}`;
}
function slot(id: string, alt: string, _fallback: string, aspectRatio = "3 / 4"): ImageSlot {
  return { id, src: `homepage/${id}.webp`, alt, fallback: `/images/homepage/${localPhoto(id)}.webp`, aspectRatio, objectFit: "cover", objectPosition: "center" };
}
const flat = (id: string, Apparel: number, alt: string, ratio = "1 / 1") => slot(id, alt, `flat-${Apparel}`, ratio);
const look = (id: string, Apparel: number, model: number, pose: number, alt: string, ratio = "3 / 4") => slot(id, alt, `look-${Apparel}-${model % 6}-${pose % 3}`, ratio);

export const homepageImages = {
  hero: {
    Apparel: { ...flat("hero-Apparel", 3, "Original Apparel photograph", "3 / 4"), src: "/api/v1/homepage/hero/apparel" },
    model: { ...look("hero-model", 6, 4, 0, "Selected AI fashion model"), src: "/api/v1/homepage/hero/model" },
    result: { ...look("hero-result", 3, 4, 2, "Finished on-model fashion photograph"), src: "/api/v1/homepage/hero/result" },
  },
  onModelApparel: flat("on-model-Apparel", 0, "Apparel photograph"),
  modelSelection: Array.from({ length: 6 }, (_, i) => look(`model-selection-${i + 1}`, (i + 3) % 8, i, 0, `AI model option ${i + 1}`)),
  onModelResults: Array.from({ length: 3 }, (_, i) => look(`on-model-result-${i + 1}`, 0, 2, i, `On-model result ${i + 1}`)),
  collection: Array.from({ length: 6 }, (_, i) => look(`collection-${i + 1}`, i, i + 1, 0, `Collection preview ${i + 1}`)),
  editorial: look("editorial-main", 4, 3, 1, "Editorial fashion photograph", "4 / 5"),
  scenes: [3, 2, 4, 1].map((g, i) => look(`editorial-scene-${i + 1}`, g, i + 2, 0, `${["Studio", "Interior", "Street", "Coast"][i]} scene preview`, "1 / 1")),
  productOriginal: flat("product-original", 2, "Original Apparel photograph"),
  productResult: flat("product-result", 2, "Studio product photograph", "4 / 3"),
  productDetails: Array.from({ length: 4 }, (_, i) => flat(`product-detail-${i + 1}`, 2, `Product detail ${i + 1}`)),
  gallery: Array.from({ length: 18 }, (_, i) => look(`gallery-model-${i + 1}`, (i * 3) % 8, i, i % 3, `Fashion model ${i + 1}`)),
  benefits: [[1, 1, 1], [7, 5, 6], [6, 6, 6]].map((group, k) => group.map((g, j) => look(`benefit-${k + 1}-${j + 1}`, g, k === 1 ? 5 : j + k * 2, j, `Fashion campaign preview ${k + 1}, image ${j + 1}`))),
  campaign: [0, 1, 4, 2].map((g, i) => look(`campaign-${i + 1}`, g, i * 2 + 1, i, `Collection campaign preview ${i + 1}`, "3 / 5")),
  howApparel: flat("how-Apparel", 5, "Uploaded Apparel photograph", "3 / 5"),
  howResults: Array.from({ length: 3 }, (_, i) => look(`how-result-${i + 1}`, 5, i + 3, i, `Apparel result ${i + 1}`, "3 / 5")),
};
