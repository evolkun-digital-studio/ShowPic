import { adminFetch } from "@/lib/admin-client";
import type { Content, Device, Feature, Group, Images, Included, Look, Numbers, Plan, PopupState } from "@/lib/subscription-popup";

export const API = "/appearance/subscription-popups";
export const UPLOADS = `/internal/admin/backend${API}/image`; // drafts are only readable with the admin session

export type Trial = {
  enabled: boolean; credits: number; days: number; blocked_domains: string[]; block_after_expiry: boolean;
  photoshoots: boolean; uploads: boolean; downloads: boolean; tools: string[] | null; styles: string[] | null; models: string[] | null;
};
export type Display = Look & { enabled: boolean; frequency: "visit" | "session" | "first_login" | "daily" | "custom"; every_days: number; after_generation: boolean; groups: Group[] };
export type Promotion = { id: string; name: string; enabled: boolean; starts_at: string; ends_at: string; groups: Group[]; content: Content };
export type Config = { contents: Record<PopupState, Content>; images: Images; plan: Plan; trial: Trial; display: Display; promotions: Promotion[] };
export type Choice = { id: string; name: string };
export type Choices = { tools: Choice[]; styles: Choice[]; models: Choice[]; presets: (Choice & { credits_per_image: number })[] };
export type Settings = { revision: number; published: Config; draft: Config | null; defaults: Config; updated_at: string | null; published_at: string | null };
type Counts = { impression: number; pro: number; trial: number; dismiss: number };
export type Results = Counts & {
  days: number; users: number; conversions: number; conversion_rate: number | null; credits_exhausted: number; trials_expired: number;
  devices: Record<Device, Counts>; states: Record<PopupState, Counts>;
};

export const STATES: { id: PopupState; name: string; when: string }[] = [
  { id: "new", name: "New user", when: "The first popup after signing up, before any credit is used." },
  { id: "trial", name: "Active trial", when: "The trial is running and credits are left." },
  { id: "exhausted", name: "Credits used up", when: "No credits are left." },
  { id: "expired", name: "Trial ended", when: "The trial's last day has passed." },
  { id: "reminder", name: "After generating", when: "New images are ready and credits are left. Shown once per generation." },
];
export const GROUPS: { id: Group; name: string }[] = [...STATES.filter((s): s is typeof s & { id: Group } => s.id !== "reminder"), { id: "existing", name: "Free accounts older than trials" }];
export const DEVICES: { id: Device; name: string; width: number; height: number }[] = [
  { id: "desktop", name: "Desktop", width: 1440, height: 860 },
  { id: "tablet", name: "Tablet", width: 820, height: 1180 },
  { id: "mobile", name: "Phone", width: 390, height: 844 },
];

export async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await adminFetch(API + path, init);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(body?.error?.message || "Could not reach the admin API. Please try again.");
  return body;
}
export const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** Same rules as `included` in backend/app/modules/subscriptions/service.py */
export function includedIn(t: Trial): Included {
  const some = (list: string[] | null) => list === null || list.length > 0;
  return { photoshoots: t.photoshoots, uploads: t.uploads, downloads: t.downloads, gallery: true, tools: some(t.tools), styles: t.photoshoots && some(t.styles), models: t.photoshoots && some(t.models) };
}

/** Example numbers for the preview, made from the trial being edited. */
export function exampleNumbers(state: PopupState, { credits, days }: Trial): Numbers {
  const left = { new: credits, trial: Math.ceil(credits * 0.6), exhausted: 0, expired: Math.ceil(credits * 0.2), reminder: Math.ceil(credits * 0.6) }[state];
  return { credits: left, credits_total: credits, trial_credits: credits, trial_days: days, days_left: state === "expired" ? 0 : state === "new" ? days : Math.ceil(days / 2) };
}

export const FEATURES: { id: Feature; name: string }[] = [
  { id: "photoshoots", name: "photoshoots" }, { id: "uploads", name: "uploads" }, { id: "downloads", name: "downloads" },
  { id: "tools", name: "editing tools" }, { id: "models", name: "AI models" }, { id: "styles", name: "styles" },
];
