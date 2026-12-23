// Choices for the guided shoot flow (/shoot). Every option is shown as a photo from the ShowPic library.
// Swap any `image` for a better match: local /public paths or full URLs. `image: null` renders a plain tone tile
// until a real photo is added.

const L = "/images/style-library";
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

/** Library photo per gender and skin tone. null, or a gender without photos, renders the plain swatch tile. */
export const TONE_IMAGES: Partial<Record<Gender, Record<SkinTone, string | null>>> = {
  woman: {
    fair: `${H}/models/graphic-tee.webp`,
    light_medium: `${H}/models/leather.webp`,
    medium: `${L}/ledge_seated.webp`,
    tan: `${L}/street_walk.webp`,
    brown: `${L}/sofa_flash.webp`,
    deep: null,
  },
  man: {
    fair: `${H}/models/denim.webp`,
    light_medium: `${H}/product/workwear-model.webp`,
    medium: `${H}/hero/model.webp`,
    tan: null,
    brown: `${L}/red_studio.webp`,
    deep: `${L}/fence.webp`,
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
  image: string;
};

export const SITUATIONS: Situation[] = [
  { id: "studio-white", label: "White studio", group: "studio", preset: "studio-white", styleId: "none", credits: 1, image: `${H}/hero/result.webp` },
  { id: "studio-grey", label: "Grey studio", group: "studio", preset: "studio-grey", styleId: "none", credits: 1, image: `${H}/models/track.webp` },
  { id: "red-studio", label: "Red studio", group: "studio", preset: "studio-grey", styleId: "red_studio", credits: 1, image: `${L}/red_studio.webp` },
  { id: "city-street", label: "City street", group: "street", preset: "street-lifestyle", styleId: "street_walk", credits: 2, image: `${L}/street_walk.webp` },
  { id: "street-above", label: "Street from above", group: "street", preset: "street-lifestyle", styleId: "street_overhead", credits: 2, image: `${L}/street_overhead.webp` },
  { id: "fence-sky", label: "Fence & open sky", group: "street", preset: "street-lifestyle", styleId: "fence", credits: 2, image: `${L}/fence.webp` },
  { id: "golden-lot", label: "Golden hour", group: "street", preset: "rooftop-golden", styleId: "car_golden", credits: 2, image: `${L}/car_golden.webp` },
  { id: "courtyard", label: "Sunny courtyard", group: "street", preset: "street-lifestyle", styleId: "car_windscreen", credits: 2, image: `${L}/car_windscreen.webp` },
  { id: "court", label: "Basketball court", group: "street", preset: "skatepark", styleId: "court_fisheye", credits: 2, image: `${L}/court_fisheye.webp` },
  { id: "ledge", label: "Stone ledge", group: "street", preset: "street-lifestyle", styleId: "ledge_seated", credits: 2, image: `${L}/ledge_seated.webp` },
  { id: "bar-night", label: "Bar at night", group: "indoor", preset: "urban-night", styleId: "bar_flash", credits: 2, image: `${L}/bar_flash.webp` },
  { id: "living-room", label: "Retro living room", group: "indoor", preset: "studio-grey", styleId: "sofa_flash", credits: 1, image: `${L}/sofa_flash.webp` },
  { id: "garage", label: "Garage", group: "indoor", preset: "concrete-studio", styleId: "garage", credits: 1, image: `${L}/garage.webp` },
];

export type Light = "auto" | "studio_soft" | "daylight" | "golden_hour" | "hard_sun" | "flash" | "night";
/** image null = "match the scene": the tile shows the chosen situation's photo. */
export const LIGHTS: { id: Light; label: string; image: string | null }[] = [
  { id: "auto", label: "Match scene", image: null },
  { id: "studio_soft", label: "Soft studio", image: `${H}/hero/result.webp` },
  { id: "daylight", label: "Daylight", image: `${L}/street_walk.webp` },
  { id: "golden_hour", label: "Golden hour", image: `${L}/car_golden.webp` },
  { id: "hard_sun", label: "Hard sun", image: `${L}/fence.webp` },
  { id: "flash", label: "Direct flash", image: `${L}/sofa_flash.webp` },
  { id: "night", label: "Night", image: `${L}/bar_flash.webp` },
];

export type CameraAngle =
  | "auto" | "front" | "three_quarter" | "side" | "back" | "low_angle" | "high_angle" | "wide_fisheye" | "close_up";
export const CAMERA_ANGLES: { id: CameraAngle; label: string; image: string | null }[] = [
  { id: "auto", label: "Match scene", image: null },
  { id: "front", label: "Front", image: `${H}/hero/model.webp` },
  { id: "three_quarter", label: "Three-quarter", image: `${H}/product/denim-model.webp` },
  { id: "side", label: "Side profile", image: `${L}/car_windscreen.webp` },
  { id: "back", label: "Back", image: `${L}/garage.webp` },
  { id: "low_angle", label: "Low angle", image: `${L}/ledge_seated.webp` },
  { id: "high_angle", label: "High angle", image: `${L}/red_studio.webp` },
  { id: "wide_fisheye", label: "Fisheye", image: `${L}/court_fisheye.webp` },
  { id: "close_up", label: "Close-up", image: `${H}/product/sweatshirt-detail.webp` },
];

export const PHOTO_COUNTS = [1, 2, 4] as const;

/** Example uploads shown on the first screen. */
export const UPLOAD_EXAMPLES = [
  { label: "On the floor", image: `${H}/product/denim-flat.webp` },
  { label: "Flat on a bed", image: `${H}/product/sweatshirt-flat.webp` },
  { label: "On a table", image: `${H}/product/workwear-flat.webp` },
];
