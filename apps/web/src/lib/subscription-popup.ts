// The free trial popup: its data, and how an administrator's text becomes what one viewer reads.
// Type-only imports on purpose: tests/subscription-popup.test.ts runs this file directly with node --test.
import type { Picture } from "./auth-page";

export type Device = "desktop" | "tablet" | "mobile";
export type PopupState = "new" | "trial" | "exhausted" | "expired" | "reminder";
export type Group = Exclude<PopupState, "reminder"> | "existing";
export type Feature = "photoshoots" | "uploads" | "downloads" | "tools" | "models" | "styles" | "gallery";
export type FeatureLine = { text: string; feature: Feature | null };
export type ButtonText = { label: string; href: string };
export type Sections = Record<"label" | "credits" | "days" | "progress" | "features" | "plan" | "secondary" | "compare" | "footnote", boolean>;
export type Content = {
  label: string; heading: string; description: string;
  credits_title: string; credits_text: string; days_title: string; days_text: string;
  features_title: string; features: FeatureLine[];
  primary: ButtonText; secondary: ButtonText; compare: ButtonText; footnote: string; sections: Sections;
};
export type Images = { desktop: Picture; tablet: Picture | null; mobile: Picture | null };
export type Plan = { name: string; price: string; billing_cycle: string; features: string[] };
export type Look = { dismissible: boolean; overlay: number; blur: boolean; animation: "rise" | "fade" | "none" };
/** null = this account has no trial, so there is nothing true to say */
export type Numbers = { credits: number; credits_total: number; trial_credits: number | null; trial_days: number | null; days_left: number | null };
export type Included = Record<Feature, boolean>;
export type PopupData = { state: PopupState; content: Content; images: Images; plan: Plan; display: Look; numbers: Numbers; included: Included };
export type PopupAnswer = { show: false } | ({ show: true } & PopupData);
export type PopupEvent = "impression" | "pro" | "trial" | "dismiss";

export const POPUP_IMAGES = "/api/v1/subscription/popup/image";

/** Put the viewer's numbers into a text. null when it needs a number or plan name that does not exist. */
export function fill(text: string, numbers: Numbers, plan: Plan): string | null {
  const values: Record<string, string | number | null> = { ...numbers, plan: plan.name || null };
  let missing = false;
  const filled = text.replace(/\{(\w+)\}/g, (whole, name: string) => {
    if (!(name in values)) return whole;
    if (values[name] === null) missing = true;
    return String(values[name]);
  });
  return missing ? null : filled.replace(/(^|[^\d.,])1 (Free )?(Credit|Day)s\b/gi, "$11 $2$3").trim() || null;
}

/** What the card shows, after the switches, the missing facts and the trial's own limits are applied. */
export function present({ content, numbers, plan, included }: Pick<PopupData, "content" | "numbers" | "plan" | "included">) {
  const on = content.sections;
  const say = (text: string, shown = true) => (shown ? fill(text, numbers, plan) : null);
  const features = on.features
    ? content.features.filter((f) => !f.feature || included[f.feature]).map((f) => say(f.text)).filter((t) => t !== null) : [];
  const button = (b: ButtonText, shown: boolean) => (shown && b.label.trim() ? b : null);
  return {
    label: say(content.label, on.label),
    heading: say(content.heading) ?? "",
    description: say(content.description),
    credits: on.credits ? { title: say(content.credits_title), text: say(content.credits_text) } : null,
    days: on.days && numbers.days_left !== null ? { title: say(content.days_title), text: say(content.days_text) } : null,
    progress: on.progress && numbers.credits_total > 0
      ? { used: Math.max(0, numbers.credits_total - numbers.credits), total: numbers.credits_total } : null,
    featuresTitle: features.length ? say(content.features_title) : null,
    features,
    plan: on.plan && plan.name ? plan : null,
    primary: button(content.primary, !!content.primary.href),
    secondary: button(content.secondary, on.secondary),
    compare: button(content.compare, on.compare && !!content.compare.href),
    footnote: say(content.footnote, on.footnote),
  };
}

export const deviceFor = (width: number): Device => (width >= 1024 ? "desktop" : width >= 768 ? "tablet" : "mobile");
export const pictureFor = (images: Images, device: Device): Picture => (device === "desktop" ? null : images[device]) ?? images.desktop;
/** A popup nobody can leave is never shown: without a second button the close icon stays. */
export const canClose = (look: Look, hasSecondary: boolean) => look.dismissible || !hasSecondary;

const RUNNING = ["queued", "processing"];
/** Notices generations that finish while the site is open. Feed it every shoot the pages load; it answers with the ids
 * that were running before and are done now, each once. Failed ones are left out: nothing was made. */
export function finishWatcher() {
  const running = new Set<string>();
  return (data: unknown): string[] => (Array.isArray(data) ? data : [data]).flatMap((shoot) => {
    const { id, status } = (shoot ?? {}) as { id?: unknown; status?: unknown };
    if (typeof id !== "string" || typeof status !== "string") return [];
    if (RUNNING.includes(status)) running.add(id);
    else if (running.delete(id) && status === "done") return [id];
    return [];
  });
}
