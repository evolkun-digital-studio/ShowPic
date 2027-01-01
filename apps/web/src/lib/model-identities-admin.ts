import { ApiError } from "./api";
import { adminFetch } from "./admin-client";
import type { Box } from "./crop-editor";

export type ModelState = "processing" | "ready" | "needs_review" | "failed" | "inactive" | "archived";
export type AdminModel = {
  id: string; name: string; collection: "female" | "male"; state: ModelState; is_active: boolean;
  shown_to_customers: boolean; authorization_status: "pending" | "authorized" | "revoked"; authorization_note: string | null;
  asset_version: number; draft_version: number | null; draft_status: string | null; draft_error: string | null;
  sort_order: number; archived: boolean; thumbnail_url: string | null;
};
export type ModelAsset = {
  id: string; asset_type: "original" | "crop"; role: string; source_asset_id: string | null;
  box: (Box & { rotation: 0 | 90 | 180 | 270 }) | null; confidence: number | null; flags: string[];
  portrait_problems: string[] | null; is_primary: boolean; is_thumbnail: boolean; review_decision: string;
  width: number; height: number; image_url: string;
};
export type AdminModelDetail = AdminModel & {
  assets: ModelAsset[]; problems: string[]; comparison_available: boolean; roles: string[];
};

export async function modelRequest<T>(path = "", init?: RequestInit): Promise<T> {
  const response = await adminFetch(`/model-identities${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, body.error?.code, body.error?.message ?? "Request failed", body.error?.details);
  }
  return response.json();
}
export const sendJson = <T>(method: string, path: string, body: unknown) =>
  modelRequest<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** Private photos have no public address: fetched with the admin session, shown from an object URL. */
export async function modelPhoto(path: string): Promise<string> {
  if (!path.startsWith("/v1/admin/model-identities/")) throw new Error("Invalid photo path");
  const response = await adminFetch(path.slice("/v1/admin".length));
  if (!response.ok) throw new Error("Could not load the photo");
  return URL.createObjectURL(await response.blob());
}

const ROLE_TEXT: Record<string, string> = {
  front: "Front", three_quarter: "Three-quarter", left_profile: "Left profile", back: "Back", right_profile: "Right profile",
  face_closeup: "Face close-up", high_angle: "High angle",
};
export const roleText = (role: string) =>
  ROLE_TEXT[role] ?? role.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

export const PROBLEM_TEXT: Record<string, string> = {
  no_draft: "Start editing to change the photos.",
  not_processed: "The photos are still being processed.",
  no_portrait: "Choose the main portrait: a sharp, front-facing photo of the face.",
  portrait_wrong_view: "The main portrait must be a view of the face, not a detail or the back.",
  portrait_no_face: "No face was found in the main portrait.",
  portrait_several_faces: "The main portrait shows more than one face.",
  portrait_face_too_small: "The face in the main portrait is too small. Use a close-up.",
  portrait_blurred: "The main portrait is not sharp enough.",
  portrait_bad_exposure: "The main portrait is too dark or too bright.",
  portrait_partly_covered: "Part of the face is covered in the main portrait.",
  portrait_not_frontal: "The main portrait should face the camera.",
  no_thumbnail: "Choose the photo customers see.",
  thumbnail_needs_one_face: "The customer photo must show exactly one face.",
  possible_other_person: "One view may show somebody else. Remove it, or confirm it.",
  not_authorized: "Record that this person agreed to be used.",
};
export const FLAG_TEXT: Record<string, string> = {
  no_face: "No face found", several_faces: "More than one face", face_too_small: "Small face",
  face_in_back_view: "A face is visible", different_person: "May be another person",
  trimmed_overlap: "Trimmed: the next view overlaps", unknown_view: "Say what this shows", neighbour_visible: "The next view is visible",
  angle_unexpected: "Check the angle", position_unexpected: "Check this view",
};
