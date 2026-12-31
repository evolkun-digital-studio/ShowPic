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

const H = "/images/homepage";

export type SceneGroup = "studio" | "street" | "indoor";
export const SCENE_GROUPS: { id: SceneGroup | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "studio", label: "Studio" },
  { id: "street", label: "Street & outdoor" },
  { id: "indoor", label: "Indoor & night" },
];

/** A library photo the customer can choose (reference-locked flow): the server preset sets the price and scene
 *  type; styleId names the library photograph that is edited. The photo is the model, pose, background, camera and
 *  light; only the garment changes. Plain preset scenes without a library photo are not offered any more. */
export type LibraryPhoto = {
  id: string;
  label: string;
  group: SceneGroup;
  preset: string;
  styleId: string;
  credits: number;
  /** null until this tile's artwork exists: the picker renders a plain tone tile with the label. */
  image: string | null;
};

/** Example uploads shown on the first screen. */
export const UPLOAD_EXAMPLES = [
  { label: "On the floor", image: `${H}/product/denim-flat.webp` },
  { label: "Flat on a bed", image: `${H}/product/sweatshirt-flat.webp` },
  { label: "On a table", image: `${H}/product/workwear-flat.webp` },
];

/** Tiles whose artwork exists in public/images/pickers. Any other tile renders as a plain tone tile. */
const PICKER_TILES: readonly string[] = [];
const pickerTile = (id: string): string | null => PICKER_TILES.includes(id) ? `/images/pickers/${id}.webp` : null;

export const LIBRARY_PHOTOS: LibraryPhoto[] = [
  { id: "red-studio", label: "Red studio", group: "studio", preset: "studio-grey", styleId: "red_studio", credits: 1, image: pickerTile("scene-red-studio") },
  { id: "city-street", label: "City street", group: "street", preset: "street-lifestyle", styleId: "street_walk", credits: 2, image: pickerTile("scene-city-street") },
  { id: "street-above", label: "Street from above", group: "street", preset: "street-lifestyle", styleId: "street_overhead", credits: 2, image: pickerTile("scene-street-above") },
  { id: "fence-sky", label: "Fence & open sky", group: "street", preset: "street-lifestyle", styleId: "fence", credits: 2, image: pickerTile("scene-fence-sky") },
  { id: "golden-lot", label: "Golden hour", group: "street", preset: "rooftop-golden", styleId: "car_golden", credits: 2, image: pickerTile("scene-golden-lot") },
  { id: "courtyard", label: "Sunny courtyard", group: "street", preset: "street-lifestyle", styleId: "car_windscreen", credits: 2, image: pickerTile("scene-courtyard") },
  { id: "court", label: "Basketball court", group: "street", preset: "skatepark", styleId: "court_fisheye", credits: 2, image: pickerTile("scene-court") },
  { id: "ledge", label: "Stone ledge", group: "street", preset: "street-lifestyle", styleId: "ledge_seated", credits: 2, image: pickerTile("scene-ledge") },
  { id: "bar-night", label: "Bar at night", group: "indoor", preset: "urban-night", styleId: "bar_flash", credits: 2, image: pickerTile("scene-bar-night") },
  { id: "living-room", label: "Retro living room", group: "indoor", preset: "studio-grey", styleId: "sofa_flash", credits: 1, image: pickerTile("scene-living-room") },
  { id: "garage", label: "Garage", group: "indoor", preset: "concrete-studio", styleId: "garage", credits: 1, image: pickerTile("scene-garage") },
  { id: "cafe-doorway", label: "Cafe doorway", group: "street", preset: "street-lifestyle", styleId: "cafe_doorway", credits: 2, image: pickerTile("scene-cafe-doorway") },
  { id: "lift-mirror", label: "Lift mirror", group: "indoor", preset: "urban-night", styleId: "lift_mirror", credits: 2, image: pickerTile("scene-lift-mirror") },
  { id: "lift-mirror-full", label: "Lift mirror, full length", group: "indoor", preset: "urban-night", styleId: "lift_mirror_full", credits: 2, image: pickerTile("scene-lift-mirror-full") },
  { id: "green-seamless", label: "Green seamless studio", group: "studio", preset: "studio-grey", styleId: "green_seamless", credits: 1, image: pickerTile("scene-green-seamless") },
  { id: "white-studio", label: "White studio", group: "studio", preset: "studio-white", styleId: "white_studio", credits: 1, image: pickerTile("scene-white-studio") },
  { id: "fence-overhead", label: "Fence from above", group: "street", preset: "street-lifestyle", styleId: "fence_overhead", credits: 2, image: pickerTile("scene-fence-overhead") },
  { id: "crossing-selfie", label: "Crossing selfie", group: "street", preset: "street-lifestyle", styleId: "crosswalk_selfie", credits: 2, image: pickerTile("scene-crossing-selfie") },
  { id: "counter-seated", label: "Restaurant counter", group: "indoor", preset: "urban-night", styleId: "counter_seated", credits: 2, image: pickerTile("scene-counter-seated") },
  { id: "golden-cargo", label: "Golden hour, close", group: "street", preset: "rooftop-golden", styleId: "golden_cargo", credits: 2, image: pickerTile("scene-golden-cargo") },
  { id: "parking-selfie", label: "Car park selfie", group: "street", preset: "street-lifestyle", styleId: "parking_selfie", credits: 2, image: pickerTile("scene-parking-selfie") },
  { id: "nyc-low-angle", label: "City street, low angle", group: "street", preset: "street-lifestyle", styleId: "nyc_low_angle", credits: 2, image: pickerTile("scene-nyc-low-angle") },
  { id: "scaffold-street", label: "Scaffolding", group: "street", preset: "street-lifestyle", styleId: "scaffold_rugby", credits: 2, image: pickerTile("scene-scaffold-street") },
  { id: "pavement-above", label: "Pavement from above", group: "street", preset: "street-lifestyle", styleId: "overhead_navy", credits: 2, image: pickerTile("scene-pavement-above") },
  { id: "zebra-crossing", label: "Zebra crossing", group: "street", preset: "street-lifestyle", styleId: "crosswalk_quilted", credits: 2, image: pickerTile("scene-zebra-crossing") },
  { id: "pavement-close", label: "Pavement, close from above", group: "street", preset: "street-lifestyle", styleId: "sidewalk_overhead", credits: 2, image: pickerTile("scene-pavement-close") },
  { id: "cafe-outside", label: "Outside the cafe", group: "street", preset: "street-lifestyle", styleId: "cafe_crochet", credits: 2, image: pickerTile("scene-cafe-outside") },
  { id: "on-the-train", label: "On the train", group: "indoor", preset: "urban-night", styleId: "subway_seated", credits: 2, image: pickerTile("scene-on-the-train") },
  { id: "lamppost-evening", label: "Lamp post at dusk", group: "street", preset: "urban-night", styleId: "lamppost_evening", credits: 2, image: pickerTile("scene-lamppost-evening") },
  { id: "stone-wall-lean", label: "Stone wall lean", group: "street", preset: "street-lifestyle", styleId: "wall_lean_yellow", credits: 2, image: pickerTile("scene-stone-wall-lean") },
  { id: "cafe-bench", label: "Cafe bench", group: "street", preset: "street-lifestyle", styleId: "cafe_bench", credits: 2, image: pickerTile("scene-cafe-bench") },
  { id: "painted-wall", label: "Painted brick wall", group: "street", preset: "street-lifestyle", styleId: "graffiti_wall", credits: 2, image: pickerTile("scene-painted-wall") },
  { id: "park-bench", label: "Park bench", group: "street", preset: "street-lifestyle", styleId: "bench_legs", credits: 2, image: pickerTile("scene-park-bench") },
  { id: "lot-at-night", label: "Car park at night", group: "indoor", preset: "urban-night", styleId: "lot_night", credits: 2, image: pickerTile("scene-lot-at-night") },
  { id: "shopfront-close", label: "Shopfront, close up", group: "street", preset: "street-lifestyle", styleId: "shopfront_torso", credits: 2, image: pickerTile("scene-shopfront-close") },
  { id: "concrete-garage", label: "Concrete car park", group: "indoor", preset: "concrete-studio", styleId: "garage_leopard", credits: 1, image: pickerTile("scene-concrete-garage") },
];

/** What the guided flow offers. The server still accepts up to settings.max_images_per_shoot, so older
 *  4- and 8-image shoots stay valid, replayable and redoable. */
export const PHOTO_COUNTS = [1, 2] as const;

export function referencePreset(presets: Preset[], styleId: string) {
  const slug = Object.hasOwn(REFERENCE_PRESETS, styleId) ? REFERENCE_PRESETS[styleId] : "studio-grey";
  return presets.find((preset) => preset.slug === slug) ?? presets.find((preset) => preset.kind !== "flatlay");
}
