/** What a customer can say about a finished image. Sent only when the server says feedback is open for them. */
export type FeedbackSignal =
  | "like" | "dislike" | "incorrect_garment" | "wrong_colour" | "incorrect_logo" | "wrong_sleeves" | "incorrect_fit"
  | "poor_outfit" | "unnatural_body" | "unrealistic_fabric" | "poor_lighting" | "blurry";

export type FixAnswer = "yes" | "partially" | "no";

/** One correction, worded by the server from a fixed list. The customer's own text never goes to the image model. */
export type Correction = { category: string; problem: string; location: string | null; correction: string; label: string };

export type Feedback = {
  rating_available?: boolean;
  stars?: number | null;
  preferred?: boolean;
  available: boolean;
  /** Feedback is open, and only the workspace owner's agreement is missing. */
  needs_consent?: boolean;
  signals: FeedbackSignal[];
  /** Written feedback on this version. undefined = this server does not take written feedback. */
  comment?: string | null;
  /** False for tools whose regeneration does not use feedback. */
  corrects?: boolean;
  /** pending = the comment is still being read. */
  status?: "none" | "pending" | "ready";
  /** What the next version will be told to correct. */
  corrections?: { issues: Correction[]; not_applied: string[] } | null;
  has_feedback?: boolean;
  /** Deleted feedback that can still be brought back. */
  restorable?: boolean;
  /** Set when the version shown was made from feedback. */
  outcome?: { issues: string[]; checks: Record<string, string>; answer: FixAnswer | null } | null;
};

export const COMMENT_MAX = 1000;

export const PROBLEMS: { id: FeedbackSignal; label: string }[] = [
  { id: "incorrect_garment", label: "Garment changed" },
  { id: "wrong_colour", label: "Colour" },
  { id: "incorrect_logo", label: "Logo or text" },
  { id: "wrong_sleeves", label: "Sleeves" },
  { id: "incorrect_fit", label: "Fit" },
  { id: "poor_outfit", label: "Outfit match" },
  { id: "unnatural_body", label: "Body or hands" },
  { id: "unrealistic_fabric", label: "Fabric" },
  { id: "poor_lighting", label: "Lighting" },
  { id: "blurry", label: "Blurry" },
];

export const FIX_ANSWERS: { id: FixAnswer; label: string }[] = [
  { id: "yes", label: "Yes" },
  { id: "partially", label: "Partially" },
  { id: "no", label: "No" },
];

/** The new selection after a click. Like and dislike replace each other, problems belong to "dislike", and clicking
 *  a chosen answer again takes it back. */
export function toggleSignal(current: FeedbackSignal[], clicked: FeedbackSignal): FeedbackSignal[] {
  if (clicked === "like" || clicked === "dislike") return current.includes(clicked) ? [] : [clicked];
  const rest = current.filter((s) => s !== "like" && s !== clicked);
  const next = current.includes(clicked) ? rest : [...rest, clicked];
  return next.includes("dislike") ? next : ["dislike", ...next];
}

/** Whether the text box holds something the server does not have yet (it trims what it stores). */
export const isUnsaved = (draft: string | null, saved: string | null | undefined): boolean =>
  draft !== null && draft.trim() !== (saved ?? "");

/** "Colour, Sleeves": what the next version corrects, each kind once. */
export const correctionNames = (f: Feedback): string =>
  [...new Set((f.corrections?.issues ?? []).map((i) => i.label))].join(", ");
