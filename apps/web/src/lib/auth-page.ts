// The picture beside the login and sign-up forms and the words above them: shared by those pages and by Appearance -> Authentication page.
// No imports on purpose: tests/auth-page.test.ts runs this file directly with node --test.

/** `image`: "default" (bundled), "none", or the id of an upload. The focal point is in percent, zoom is 1-3. */
export type Picture = { image: string; focus_x: number; focus_y: number; zoom: number };
export type Device = "desktop" | "tablet" | "mobile";
export type DeviceOverrides = { tablet?: Picture | null; mobile?: Picture | null };
export type AuthPictures = Picture & DeviceOverrides;
/** Above the login and sign-up forms. An empty highlight or description is left out. */
export type AuthText = { heading: string; highlight: string; description: string };
/** What the admin edits, saves and publishes as one. */
export type AuthContent = AuthPictures & { text: AuthText };
export type AuthPageConfig = DeviceOverrides & { picture: Picture; text: AuthText; google: boolean; password_reset: boolean };

export function devicePicture(pictures: AuthPictures, device: Device): Picture {
  const { image, focus_x, focus_y, zoom } = pictures;
  const desktop = { image, focus_x, focus_y, zoom };
  return device === "desktop" ? desktop : pictures[device] ?? desktop;
}

export const DEFAULT_IMAGE_SRC = "/images/auth/default.webp";
// Keep in step with DEFAULT in backend/app/modules/admin/appearance.py
export const DEFAULT_PICTURE: Picture = { image: "default", focus_x: 50, focus_y: 30, zoom: 1 };
export const MAX_ZOOM = 3;
// Keep both in step with Words in backend/app/modules/admin/appearance.py
export const DEFAULT_TEXT: AuthText = {
  heading: "Your Clothes.",
  highlight: "Endless Possibilities.",
  description: "Create stunning fashion visuals without the traditional photoshoot.",
};
export const TEXT_LIMITS: Record<keyof AuthText, number> = { heading: 60, highlight: 60, description: 200 };

const FALLBACK: AuthPageConfig = { picture: DEFAULT_PICTURE, text: DEFAULT_TEXT, google: false, password_reset: false };

/** Server side, on every request, so a published picture shows without a deploy. Signing in never waits long for it. */
export async function loadAuthPage(): Promise<AuthPageConfig> {
  try {
    const response = await fetch(`${process.env.API_INTERNAL_URL || "http://localhost:8000"}/v1/auth/page`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2500),
    });
    return response.ok ? { ...FALLBACK, ...((await response.json()) as AuthPageConfig) } : FALLBACK;
  } catch {
    return FALLBACK;
  }
}

/** Where the picture is loaded from, or null for "none". `base` serves the uploads. */
export function pictureSrc(image: string, base = "/api/v1/auth/page/image"): string | null {
  if (image === "none") return null;
  return image === "default" ? DEFAULT_IMAGE_SRC : `${base}/${image}`;
}

/** Cover the frame, keep the focal point in view, zoom towards it. The same rule fits every screen shape. */
export function cropStyle({ focus_x, focus_y, zoom }: Omit<Picture, "image">) {
  const point = `${focus_x}% ${focus_y}%`;
  return { objectFit: "cover", objectPosition: point, transform: zoom === 1 ? undefined : `scale(${zoom})`, transformOrigin: point } as const;
}

type Size = { width: number; height: number };
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** The picture after dragging it by dx, dy pixels inside `frame`: it follows the pointer and never leaves a gap. */
export function dragPicture(start: Picture, dx: number, dy: number, frame: Size, natural: Size): Picture {
  const cover = Math.max(frame.width / natural.width, frame.height / natural.height) * start.zoom;
  // With cropStyle the picture's left edge sits at focus * (frame - picture), and likewise for the top
  const move = (focus: number, delta: number, side: number, size: number) => {
    const spare = side - size * cover;
    return spare > -1 ? focus : Math.round(clamp(focus + (delta / spare) * 100, 0, 100) * 10) / 10;
  };
  return {
    ...start,
    focus_x: move(start.focus_x, dx, frame.width, natural.width),
    focus_y: move(start.focus_y, dy, frame.height, natural.height),
  };
}

export const samePicture = (a: Picture, b: Picture) =>
  a.image === b.image && a.focus_x === b.focus_x && a.focus_y === b.focus_y && a.zoom === b.zoom;

export const sameAuthPictures = (a: AuthPictures, b: AuthPictures) =>
  samePicture(a, b) && (["tablet", "mobile"] as const).every((device) => {
    const left = a[device];
    const right = b[device];
    return left && right ? samePicture(left, right) : !left && !right;
  });

/** The server trims the words, so spaces at either end are not a change. */
export const sameAuthContent = (a: AuthContent, b: AuthContent) =>
  sameAuthPictures(a, b) && (["heading", "highlight", "description"] as const).every((key) => a.text[key].trim() === b.text[key].trim());
