// Choices for the guided shoot flow (/shoot). Every option is shown as a picker tile: artwork of its own, never
// a style-library reference photo (those stay on the backend, admin-only - see config/picker-tiles.ts). Tiles come
// from pickerTile(); one whose artwork does not exist yet is null and renders a plain tone tile with its label.

import { pickerTile } from "./picker-tiles";

const H = "/images/homepage";

/** Same ids as the server (GET /v1/look-options "gender"). "any" lets the prompt leave it open. */
export type Gender = "woman" | "man" | "androgynous" | "any";
export type SkinTone = "fair" | "light_medium" | "medium" | "tan" | "brown" | "deep";

/** image null: no library photo fits, so the tile shows an icon instead (never a photo of someone else). */
export const GENDERS: { id: Gender; label: string; image: string | null; sub?: string }[] = [
  { id: "woman", label: "Woman", image: `${H}/models/graphic-tee.webp` },
  { id: "man", label: "Man", image: `${H}/models/denim.webp` },
  { id: "androgynous", label: "Androgynous", image: null },
  { id: "any", label: "Let ShowPic choose", image: null, sub: "Any gender" },
];

export const TONES: { id: SkinTone; label: string; swatch: string }[] = [
  { id: "fair", label: "Fair", swatch: "#F1D9C6" },
  { id: "light_medium", label: "Light", swatch: "#E3BE9E" },
  { id: "medium", label: "Medium", swatch: "#C99A72" },
  { id: "tan", label: "Tan", swatch: "#A87650" },
  { id: "brown", label: "Brown", swatch: "#7A4E31" },
  { id: "deep", label: "Deep", swatch: "#4A2E1F" },
];

/** Picker tile per gender and skin tone. null, or a gender without photos, renders the plain swatch tile. */
export const TONE_IMAGES: Partial<Record<Gender, Record<SkinTone, string | null>>> = {
  woman: {
    fair: `${H}/models/graphic-tee.webp`,
    light_medium: `${H}/models/leather.webp`,
    medium: pickerTile("tone-woman-medium"),
    tan: pickerTile("tone-woman-tan"),
    brown: pickerTile("tone-woman-brown"),
    deep: pickerTile("tone-woman-deep"),
  },
  man: {
    fair: `${H}/models/denim.webp`,
    light_medium: `${H}/product/workwear-model.webp`,
    medium: `${H}/hero/model.webp`,
    tan: pickerTile("tone-man-tan"),
    brown: pickerTile("tone-man-brown"),
    deep: pickerTile("tone-man-deep"),
  },
};

export type SceneGroup = "studio" | "street" | "indoor";
export const SCENE_GROUPS: { id: SceneGroup | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "studio", label: "Studio" },
  { id: "street", label: "Street & outdoor" },
  { id: "indoor", label: "Indoor & night" },
];

/** A situation = a server preset (price, scene type) + a library photo that sets pose, framing and mood.
 *  styleId "none" keeps the preset's own clean scene with no library photo. */
export type Situation = {
  id: string;
  label: string;
  group: SceneGroup;
  preset: string;
  styleId: string;
  credits: number;
  /** null until this tile's artwork exists: the picker renders a plain tone tile with the label. */
  image: string | null;
};

export const SITUATIONS: Situation[] = [
  { id: "studio-white", label: "White studio", group: "studio", preset: "studio-white", styleId: "none", credits: 1, image: `${H}/hero/result.webp` },
  { id: "studio-grey", label: "Grey studio", group: "studio", preset: "studio-grey", styleId: "none", credits: 1, image: `${H}/models/track.webp` },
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
];

export type Light = "auto" | "studio_soft" | "daylight" | "golden_hour" | "hard_sun" | "flash" | "night";
/** image null = "match the scene": the tile shows the chosen situation's photo. */
export const LIGHTS: { id: Light; label: string; image: string | null }[] = [
  { id: "auto", label: "Match scene", image: null },
  { id: "studio_soft", label: "Soft studio", image: `${H}/hero/result.webp` },
  { id: "daylight", label: "Daylight", image: pickerTile("light-daylight") },
  { id: "golden_hour", label: "Golden hour", image: pickerTile("light-golden-hour") },
  { id: "hard_sun", label: "Hard sun", image: pickerTile("light-hard-sun") },
  { id: "flash", label: "Direct flash", image: pickerTile("light-flash") },
  { id: "night", label: "Night", image: pickerTile("light-night") },
];

export type CameraAngle =
  | "auto" | "front" | "three_quarter" | "side" | "back" | "low_angle" | "high_angle" | "wide_fisheye" | "close_up";
export const CAMERA_ANGLES: { id: CameraAngle; label: string; image: string | null }[] = [
  { id: "auto", label: "Match scene", image: null },
  { id: "front", label: "Front", image: `${H}/hero/model.webp` },
  { id: "three_quarter", label: "Three-quarter", image: `${H}/product/denim-model.webp` },
  { id: "side", label: "Side profile", image: pickerTile("angle-side") },
  { id: "back", label: "Back", image: pickerTile("angle-back") },
  { id: "low_angle", label: "Low angle", image: pickerTile("angle-low-angle") },
  { id: "high_angle", label: "High angle", image: pickerTile("angle-high-angle") },
  { id: "wide_fisheye", label: "Fisheye", image: pickerTile("angle-wide-fisheye") },
  { id: "close_up", label: "Close-up", image: `${H}/product/sweatshirt-detail.webp` },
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
