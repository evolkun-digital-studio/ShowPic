import { useWindowDimensions } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

/**
 * Three colours only: black, white and one red (#FF0049). Secondary text and lines are white at lower
 * opacity, never a new hue. No gradients.
 */
export const C = {
  black: "#000000",
  white: "#FFFFFF",
  red: "#FF0049",
  soft: "rgba(255,255,255,0.72)",
  mute: "rgba(255,255,255,0.48)",
  faint: "rgba(255,255,255,0.28)",
  line: "rgba(255,255,255,0.10)",
  lineStrong: "rgba(255,255,255,0.20)",
  surface: "#0D0D0D",
  surfaceHi: "#1A1A1A",
  fill: "rgba(255,255,255,0.04)",
  fillHi: "rgba(255,255,255,0.08)",
  redFill: "rgba(255,0,73,0.12)",
  redLine: "rgba(255,0,73,0.45)",
} as const;

/** One family: Montserrat (system sans-serif is the fallback until it loads). */
export const F = {
  body: "Montserrat_400Regular",
  medium: "Montserrat_500Medium",
  semibold: "Montserrat_600SemiBold",
  bold: "Montserrat_700Bold",
} as const;

export const R = { sm: 8, md: 12, lg: 16, xl: 22, pill: 999 } as const;

export type SizeClass = "compact" | "medium" | "expanded";

/**
 * One source of truth for responsive layout. Phones are "compact" (< 640 dp), small tablets and
 * landscape phones "medium", large tablets "expanded". Content is centred and capped at MAX_WIDTH.
 */
export const MAX_WIDTH = 1180;

export function useLayout() {
  const { width, height } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const size: SizeClass = width >= 1024 ? "expanded" : width >= 640 ? "medium" : "compact";
  const gutter = size === "compact" ? 20 : size === "medium" ? 32 : 44;
  const frame = Math.min(width, MAX_WIDTH);
  const content = frame - gutter * 2;
  /** Column count for items at least `min` wide. */
  const columns = (min: number, gap = 14, max = 6) => Math.max(1, Math.min(max, Math.floor((content + gap) / (min + gap))));
  /** Item width for `cols` columns. */
  const itemWidth = (cols: number, gap = 14) => Math.floor((content - gap * (cols - 1)) / cols);
  const scale = size === "compact" ? 1 : size === "medium" ? 1.1 : 1.2;
  return {
    width,
    height,
    insets,
    size,
    isCompact: size === "compact",
    isWide: size !== "compact",
    rail: size === "expanded",
    gutter,
    content,
    columns,
    itemWidth,
    /** Headings grow a little on bigger screens. */
    display: (base: number) => Math.round(base * scale),
  };
}

export type Tone = "neutral" | "good" | "warn" | "bad" | "busy" | "accent";

/** Status uses the same three colours: red means "needs you", white means fine, faded white means waiting. */
export const TONE: Record<Tone, { fg: string; bg: string; line: string }> = {
  neutral: { fg: C.soft, bg: "transparent", line: C.lineStrong },
  good: { fg: C.white, bg: "transparent", line: C.white },
  warn: { fg: C.red, bg: "transparent", line: C.redLine },
  bad: { fg: C.red, bg: C.redFill, line: C.red },
  busy: { fg: C.mute, bg: "transparent", line: C.line },
  accent: { fg: C.red, bg: "transparent", line: C.red },
};

export function statusTone(status: string): Tone {
  if (["ready", "done"].includes(status)) return "good";
  if (["needs_review", "analysing"].includes(status)) return "warn";
  if (["failed", "rejected"].includes(status)) return "bad";
  if (["queued", "processing", "generating", "pending", "uploaded"].includes(status)) return "busy";
  return "neutral";
}

export const formatDateTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const formatDate = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
