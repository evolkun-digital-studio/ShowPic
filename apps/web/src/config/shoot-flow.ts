// Choices for the guided shoot flow (/shoot). A library photo's tile shows the photograph the customer is actually
// choosing, fetched for the signed-in session from /v1/style-library/{id}/preview (downscaled; the full-resolution
// reference stays admin-only and is never copied into /public). `image` below is the fallback artwork used before
// that preview arrives, for the demo flow, and if the preview cannot be read; null renders a plain tone tile.

import { pickerTile } from "./picker-tiles";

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
];

/** What the guided flow offers. The server still accepts up to settings.max_images_per_shoot, so older
 *  4- and 8-image shoots stay valid, replayable and redoable. */
export const PHOTO_COUNTS = [1, 2] as const;

/** Example uploads shown on the first screen. */
export const UPLOAD_EXAMPLES = [
  { label: "On the floor", image: `${H}/product/denim-flat.webp` },
  { label: "Flat on a bed", image: `${H}/product/sweatshirt-flat.webp` },
  { label: "On a table", image: `${H}/product/workwear-flat.webp` },
];
