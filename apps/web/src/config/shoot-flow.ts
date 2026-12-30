import type { Preset } from "@/lib/api";

// Keep the existing preset association for billing. Library identity and imagery come from the API.
const REFERENCE_PRESETS: Readonly<Record<string, string>> = {
  red_studio: "studio-grey",
  street_walk: "street-lifestyle",
  street_overhead: "street-lifestyle",
  fence: "street-lifestyle",
  car_golden: "rooftop-golden",
  car_windscreen: "street-lifestyle",
  court_fisheye: "skatepark",
  ledge_seated: "street-lifestyle",
  bar_flash: "urban-night",
  sofa_flash: "studio-grey",
  garage: "concrete-studio",
  cafe_doorway: "street-lifestyle",
  lift_mirror: "urban-night",
  lift_mirror_full: "urban-night",
  green_seamless: "studio-grey",
  white_studio: "studio-white",
};

export const PHOTO_COUNTS = [1, 2] as const;

export function referencePreset(presets: Preset[], styleId: string) {
  const slug = Object.hasOwn(REFERENCE_PRESETS, styleId) ? REFERENCE_PRESETS[styleId] : "studio-grey";
  return presets.find((preset) => preset.slug === slug) ?? presets.find((preset) => preset.kind !== "flatlay");
}
