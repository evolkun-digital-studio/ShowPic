// Typed client for the FastAPI back end. Mirrors the OpenAPI schema at /openapi.json
// (regenerate with `npx openapi-typescript http://localhost:8000/openapi.json -o src/lib/schema.d.ts`).

// Relative by default: the Next.js server proxies /api/* to the API container (see next.config.mjs), so the
// browser only ever talks to the origin it loaded the page from. Set NEXT_PUBLIC_API_URL only to bypass the proxy.
import type { Feedback, FeedbackSignal, FixAnswer } from "@/lib/feedback";
import { authFetch as sendWithSession, createRefresh, freshToken } from "./http";
import type { LockedShootBody, ReferenceCompatibility } from "./locked-shoot";
import type { ModelCollection, ModelIdentity, ModelReference, ModelShootBody } from "./model-shoot";
import { session, loginOf } from "./session";
import type { Device, PopupAnswer, PopupEvent } from "./subscription-popup";
import type { GarmentAnalysis, ScanState } from "./garment-scan";

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "/api";

export type ApiErrorBody = { error: { code: string; message: string; details?: Record<string, unknown> } };

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: Record<string, unknown>) {
    super(message);
  }
}

export type Me = {
  user_id: string;
  email: string;
  name: string | null;
  workspace_id: string;
  workspace_name: string;
  role: string;
  member_count: number;
  plan: string;
};

export type Colour = { hex: string; share: number; lab: number[] };

export type Apparel = {
  id: string;
  name: string;
  category: string;
  status: ScanState | "uploaded" | "analysing" | "ready" | "rejected";
  confirmed: boolean;
  Apparel_json: {
    analysis?: GarmentAnalysis;
    category?: string;
    colours?: Colour[];
    confirmed?: { colour_names?: string[]; material?: string; pattern?: string; must_keep?: string[]; notes?: string };
  };
  input_quality: {
    ok?: boolean;
    issues?: string[];
    warnings?: string[];
    width?: number;
    height?: number;
    sharpness?: number;
  };
  image_url: string | null;
  clean_url: string | null;
  created_at: string;
};

export type Preset = {
  id: string;
  slug: string;
  name: string;
  kind: string;
  credits_per_image: number;
  params: { description?: string; aspect?: string };
};

export type BrandModel = {
  id: string;
  name: string;
  attributes: Record<string, string>;
  reference_urls: string[];
  version: number;
  created_at: string;
};

export type Output = {
  id: string;
  position: number;
  status: "pending" | "generating" | "ready" | "needs_review" | "failed";
  /** Unkept: a small watermarked preview. Kept: a clean display copy. Full resolution only via download_url. */
  image_url: string | null;
  /** image_url is the watermarked preview (unkept): shown with screenshot deterrents. */
  preview: boolean;
  qa_score: number | null;
  qa_details: {
    quality_report?: unknown;
    delta_e?: number;
    attempts?: number;
    error?: string;
    output_colours?: string[];
    low_confidence?: boolean;
    mask_source?: "cloth_seg" | "fallback";
    mask_coverage?: number;
  };
  model: string | null;
  kept: boolean;
  redo_count: number;
  redos_left: number;
  recommended: boolean;
  /** Shared QA gate: false = a mandatory check is FAIL or UNKNOWN, so keep and download are refused. */
  accepted?: boolean;
  qa_override?: boolean;
  blocked_reason?: string | null;
  clean_status: CleanStatus;
  download_url: string | null;
};

export type CleanStatus = "none" | "cleaning" | "clean" | "failed";

export type Shoot = {
  id: string;
  status: "queued" | "processing" | "done" | "failed";
  Apparel_id: string | null;
  source_url: string | null;
  tool: string;
  params: Record<string, unknown>;
  warnings: string[];
  preset_id: string;
  preset_name: string | null;
  brand_model_id: string | null;
  num_images: number;
  /** "reference" only on shoots made before the style library replaced customer reference photos. */
  prompt_mode: PromptMode | "reference";
  custom_prompt: string | null;
  look: Partial<Look>;
  /** Read-only: photos of old reference-mode shoots. New shoots are styled from the ShowPic library. */
  references: ReferenceOut[];
  model_ref_mode: ModelRefMode;
  credits_held: number;
  error: string | null;
  finalized: boolean;
  created_at: string;
  outputs: Output[];
};

export type Credits = {
  balance: number;
  entries: { id: string; amount: number; type: string; note: string | null; created_at: string }[];
};

/** realistic = our prompt + look options; custom = your own scene text. Both are styled from the ShowPic library. */
export type PromptMode = "realistic" | "custom";

/** Outfit styling + model appearance. Values come from GET /v1/look-options; "any"/"auto" = not chosen. */
export type Look = {
  style: string;
  region: string;
  skin_tone: string;
  gender: string;
  age: string;
  body_type: string;
  hair: string;
  extras: string[];
  vary_model: boolean;
};

export type LookOption = { value: string; label: string; swatch?: string | null };

export type LookOptions = {
  style: LookOption[];
  region: LookOption[];
  skin_tone: LookOption[];
  gender: LookOption[];
  age: LookOption[];
  body_type: LookOption[];
  hair: LookOption[];
  extras: LookOption[];
  max_extras: number;
};

/** Reference photos stored on old shoots (read-only; new shoots cannot add them). */
export type ReferenceRole = "model" | "outfit" | "pose";
export type ReferenceOut = { key: string; role: ReferenceRole; url: string | null };
/** inspiration = similar look, new face; same_person = this exact person (needs their written consent). */
export type ModelRefMode = "inspiration" | "same_person";

export type RedoReason = "colour" | "logo" | "print" | "fit" | "face" | "pose" | "background" | "other";

const refresh = createRefresh(session, `${API_URL}/v1/auth/refresh`, (url, init) => fetch(url, init), (work) =>
  typeof navigator !== "undefined" && navigator.locks ? navigator.locks.request("drapecam-refresh", work) as ReturnType<typeof work> : work());
const authFetch = (store: typeof session, url: string, init?: RequestInit) => sendWithSession(store, url, init, undefined, refresh);

/** Compatibility view of the session store. Use `session` (and useSession) for state; never clear the token here on
 * your own: a 401 expires the session inside authFetch, sign-out goes through session.signOut(). */
export const tokenStore = {
  get: () => session.getToken(),
  set: (t: string) => session.signIn(t),
  clear: () => session.signOut(),
};

async function request<T>(path: string, init: RequestInit & { idempotencyKey?: string } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  if (init.idempotencyKey) headers.set("Idempotency-Key", init.idempotencyKey);
  const res = await authFetch(session, `${API_URL}${path}`, { ...init, headers });
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = (body as ApiErrorBody | null)?.error;
    throw new ApiError(res.status, err?.code ?? "unknown", err?.message ?? `Request failed (${res.status})`, err?.details);
  }
  return body as T;
}

const post = <T>(path: string, data?: unknown, opts: { idempotencyKey?: string } = {}) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data), ...opts });

/** Authenticated SSE: bearer token stays in the header, never in a URL. */
export async function streamApparel(id: string, signal: AbortSignal, receive: (g: Apparel) => void): Promise<void> {
  const response = await authFetch(session, `${API_URL}/v1/Apparels/${id}/events`, { signal });
  if (!response.ok || !response.body || !response.headers.get("content-type")?.includes("text/event-stream"))
    throw new Error("Scan stream unavailable");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true }).replaceAll("\r\n", "\n");
      let end: number;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        const data = frame.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("\n");
        if (data) receive(JSON.parse(data) as Apparel);
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

/** The separate agreement for uploaded garment photos and written feedback. Ends with the general one. */
export type TrainingConsent = { training_consent: boolean; granted_at: string | null; requires_ml_consent: boolean };
export type StylePreferences = { available: boolean; enabled?: boolean; revision?: number;
  explicit?: { colors?: string[] }; learned_colors?: { color: string; positive: number; negative: number }[];
  evidence_count?: number; status?: string };

export type MlConsent = {
  ml_consent: boolean;
  ml_consent_at: string | null;
  consent_policy_version: string | null;
  current_policy_version: string;
};

export type ToolSpec = {
  name: string; label: string; credits_per_image: number; max_images: number;
  needs_garment: boolean; needs_source_photo: boolean; accepts_garment: boolean;
  params: { properties: Record<string, {enum?: string[]; anyOf?: {enum?:string[]}[]}> };
};
export type Job = {
  garment_id?: string; source_output_id?: string; source_keys?: string[];
  num_images: number; params: Record<string, unknown>;
};

/** What a signed-in customer may see of a style-library photograph. The preview is served by the API behind the
 *  session, never from /public: the full-resolution reference stays admin-only. */
export type StyleLibraryEntry = { id: string; name: string; subject_gender: string; preview_url: string };

async function fetchStylePreview(previewUrl: string): Promise<Blob> {
  const res = await authFetch(session, `${API_URL}${previewUrl}`);
  if (!res.ok) throw new ApiError(res.status, "preview_failed", `Could not load the reference preview (${res.status})`);
  return res.blob();
}

type PreviewRequest = {
  entry: StyleLibraryEntry;
  token: ReturnType<typeof loginOf>;
  resolve: (image: Blob | Promise<Blob>) => void;
  reject: (error: unknown) => void;
};

const queuedPreviews: PreviewRequest[] = [];

async function loadPreviewBatch(batch: PreviewRequest[]) {
  try {
    if (batch.length === 1) {
      batch[0].resolve(fetchStylePreview(batch[0].entry.preview_url));
      return;
    }
    const params = new URLSearchParams(batch.map(({ entry }) => ["ids", entry.id]));
    const images = await request<Record<string, string>>(`/v1/style-library/previews?${params}`);
    for (const { entry, resolve, token, reject } of batch) {
      if (loginOf(session.getToken()) !== token) {
        reject(new DOMException("Session changed", "AbortError"));
        continue;
      }
      const encoded = images[entry.id];
      if (typeof encoded === "string") {
        const bytes = Uint8Array.from(atob(encoded), (character) => character.charCodeAt(0));
        resolve(new Blob([bytes], { type: "image/webp" }));
      } else {
        resolve(fetchStylePreview(entry.preview_url));
      }
    }
  } catch (error) {
    for (const item of batch) item.reject(error);
  }
}

function queueStylePreview(entry: StyleLibraryEntry): Promise<Blob> {
  return new Promise((resolve, reject) => {
    if (!queuedPreviews.length) {
      setTimeout(() => {
        const token = loginOf(session.getToken());
        const current = queuedPreviews.splice(0).filter((item) => {
          if (item.token === token) return true;
          item.reject(new DOMException("Session changed", "AbortError"));
          return false;
        });
        for (let index = 0; index < current.length; index += 8) {
          void loadPreviewBatch(current.slice(index, index + 8));
        }
      }, 24);
    }
    queuedPreviews.push({ entry, token: loginOf(session.getToken()), resolve, reject });
  });
}

/** access_token when the login is complete, otherwise what has to happen first. */
export type LoginResult = { access_token?: string; two_factor?: "verify" | "enroll"; challenge?: string; recovery_codes?: string[] };
export type TwoFactorSetup = { secret: string; qr_svg: string };
export type TwoFactorStatus = { available: boolean; enabled: boolean; enabled_at: string | null; recovery_codes_left: number; required: boolean };
export type Proof = { password?: string; code?: string };
export type AccountSession = {
  id: string; kind: "user" | "admin"; auth_method: string; created_at: string; last_seen_at: string; expires_at: string;
  two_factor: boolean; user_agent: string | null; ip: string | null; current: boolean;
};

export const api = {
  styleLibrary: () => request<StyleLibraryEntry[]>("/v1/style-library"),
  /** Fetch the authorized preview bytes. Rendering components own their object URLs. */
  styleReferencePreview: fetchStylePreview,
  galleryReferencePreview: queueStylePreview,
  modelIdentities: (collection: ModelCollection) =>
    request<ModelIdentity[]>(`/v1/model-identities?collection=${collection}`),
  modelReferences: (modelId: string, apparelId: string) =>
    request<ModelReference[]>(`/v1/model-identities/${modelId}/references?apparel_id=${encodeURIComponent(apparelId)}`),
  tools: () => request<ToolSpec[]>("/v1/tools"),
  toolHistory: (name:string,cursor?:string) => request<{items:Shoot[];next_cursor:string|null}>(
    "/v1/tools/"+name+"/jobs"+(cursor?"?cursor="+cursor:"")),
  runTool: (name:string, body:Job, idempotencyKey:string) =>
    post<Shoot>("/v1/tools/"+name+"/jobs",body,{idempotencyKey}),
  signup: (d: { email: string; password: string; name?: string; brand_name: string }) =>
    post<LoginResult>("/v1/auth/signup", d),
  login: (d: { email: string; password: string }) => post<LoginResult>("/v1/auth/login", d),
  /** The second login step: a code, or setting two-factor authentication up where it is required. */
  verifyLogin: (challenge: string, code: string) => post<LoginResult>("/v1/auth/2fa/verify", { challenge, code }),
  enrollLogin: (challenge: string) => post<TwoFactorSetup>("/v1/auth/2fa/enroll", { challenge }),
  confirmEnrolledLogin: (challenge: string, code: string) => post<LoginResult>("/v1/auth/2fa/enroll/confirm", { challenge, code }),
  /** Ends the session on the server too. */
  logout: () => post<void>("/v1/auth/logout"),
  mySessions: () => request<AccountSession[]>("/v1/account/sessions"),
  endSession: (id: string) => request<void>(`/v1/account/sessions/${id}`, { method: "DELETE" }),
  endOtherSessions: () => post<{ ended: number }>("/v1/account/sessions/revoke-others"),
  authPage: () => request<{ google: boolean }>("/v1/auth/page"),
  /** Answers with Google's address; the browser goes there and comes back to the settings. */
  linkGoogle: (proof: Proof) => post<{ url: string }>("/v1/auth/google/link", proof),
  twoFactor: () => request<TwoFactorStatus>("/v1/account/2fa"),
  enrollTwoFactor: (proof: Proof) => post<TwoFactorSetup>("/v1/account/2fa/enroll", proof),
  confirmTwoFactor: (code: string) => post<{ recovery_codes: string[] }>("/v1/account/2fa/confirm", { code }),
  newRecoveryCodes: (proof: Proof) => post<{ recovery_codes: string[] }>("/v1/account/2fa/recovery-codes", proof),
  disableTwoFactor: (proof: Proof) => post<{ ok: boolean }>("/v1/account/2fa/disable", proof),
  /** Collects the token after the Google callback (an HttpOnly cookie identifies it). */
  googleSession: () => post<LoginResult>("/v1/auth/google/session"),
  forgotPassword: (email: string) => post<{ ok: boolean }>("/v1/auth/password/forgot", { email }),
  resetPassword: (d: { token: string; password: string }) => post<{ ok: boolean }>("/v1/auth/password/reset", d),
  me: () => request<Me>("/v1/auth/me"),
  mlConsent: () => request<MlConsent>("/v1/workspace/ml-consent"),
  setMlConsent: (ml_consent: boolean) =>
    request<MlConsent>("/v1/workspace/ml-consent", { method: "PATCH", body: JSON.stringify({ ml_consent }) }),
  trainingConsent: () => request<TrainingConsent>("/v1/workspace/training-consent"),
  stylePreferences: () => request<StylePreferences>("/v1/workspace/style-preferences"),
  setStylePreferences: (enabled: boolean, expected_revision: number, colors: string[]) =>
    request<StylePreferences>("/v1/workspace/style-preferences", { method: "PATCH", body: JSON.stringify({ enabled, expected_revision, colors }) }),
  deleteStylePreferences: () => request<{ deleted: boolean }>("/v1/workspace/style-preferences", { method: "DELETE" }),
  setTrainingConsent: (training_consent: boolean) =>
    request<TrainingConsent>("/v1/workspace/training-consent", { method: "PATCH", body: JSON.stringify({ training_consent }) }),

  credits: () => request<Credits>("/v1/credits"),
  /** With `shoot`: the credits left now that its images are ready. */
  popup: (shoot?: string) => request<PopupAnswer>("/v1/subscription/popup" + (shoot ? `?shoot=${shoot}` : "")),
  popupEvent: (kind: PopupEvent, device: Device, shoot?: string) =>
    request<{ recorded: boolean }>("/v1/subscription/popup/events", { method: "POST", body: JSON.stringify({ kind, device, shoot }), keepalive: true }),
  devGrant: (amount: number) => post<Credits>("/v1/credits/dev-grant", { amount }),

  presets: () => request<Preset[]>("/v1/presets"),
  brandModels: () => request<BrandModel[]>("/v1/brand-models"),
  createBrandModel: (d: {
    name: string;
    reference_keys: string[];
    attributes: Record<string, string>;
    real_person: boolean;
    consent_confirmed: boolean;
  }) => post<BrandModel>("/v1/brand-models", d),

  Apparels: () => request<Apparel[]>("/v1/Apparels"),
  Apparel: (id: string, signal?: AbortSignal) => request<Apparel>(`/v1/Apparels/${id}`, { signal }),
  createApparel: (d: { name: string; category: string; source_keys: string[] }) => post<Apparel>("/v1/Apparels", d),
  confirmApparel: (
    id: string,
    d: { colour_names: string[]; material?: string; pattern?: string; must_keep: string[]; notes?: string },
  ) => post<Apparel>(`/v1/Apparels/${id}/confirm`, d),
  reanalyse: (id: string) => post<Apparel>(`/v1/Apparels/${id}/reanalyse`),

  lookOptions: () => request<LookOptions>("/v1/look-options"),
  shoots: () => request<Shoot[]>("/v1/shoots"),
  shoot: (id: string) => request<Shoot>(`/v1/shoots/${id}`),
  cancelShoot: (id: string) => post<Shoot>(`/v1/shoots/${id}/cancel`),
  /** Reference-locked shoots only (lib/locked-shoot.ts builds the body): no look, camera or light fields. */
  createShoot: (d: LockedShootBody | ModelShootBody, idempotencyKey: string) => post<Shoot>("/v1/shoots", d, { idempotencyKey }),
  referenceCompatibility: (apparelId: string) =>
    request<ReferenceCompatibility[]>(`/v1/reference-compatibility?apparel_id=${encodeURIComponent(apparelId)}`),
  keep: (shootId: string, outputId: string) => post<Output>(`/v1/shoots/${shootId}/outputs/${outputId}/keep`),
  redo: (shootId: string, outputId: string, reason: RedoReason) =>
    post<Output>(`/v1/shoots/${shootId}/outputs/${outputId}/redo`, { reason }),
  feedback: (shootId: string, outputId: string) =>
    request<Feedback>(`/v1/shoots/${shootId}/outputs/${outputId}/feedback`),
  rateFeedback: (shootId: string, outputId: string, expectedRedoCount: number, rating: { stars?: number | null; preferred?: boolean }) =>
    post<Feedback>(`/v1/shoots/${shootId}/outputs/${outputId}/feedback/rating`, { ...rating, expected_redo_count: expectedRedoCount }),
  /** comment left out = the saved comment stays as it is; "" removes it. */
  setFeedback: (shootId: string, outputId: string, signals: FeedbackSignal[], expectedRedoCount: number, comment?: string) =>
    request<Feedback>(`/v1/shoots/${shootId}/outputs/${outputId}/feedback`,
      { method: "PUT", body: JSON.stringify({ signals, comment, expected_redo_count: expectedRedoCount }) }),
  deleteFeedback: (shootId: string, outputId: string) =>
    request<Feedback>(`/v1/shoots/${shootId}/outputs/${outputId}/feedback`, { method: "DELETE" }),
  restoreFeedback: (shootId: string, outputId: string) =>
    post<Feedback>(`/v1/shoots/${shootId}/outputs/${outputId}/feedback/restore`),
  answerFix: (shootId: string, outputId: string, answer: FixAnswer, expectedRedoCount: number) =>
    request<Feedback>(`/v1/shoots/${shootId}/outputs/${outputId}/feedback/outcome`,
      { method: "PUT", body: JSON.stringify({ answer, expected_redo_count: expectedRedoCount }) }),
  finalize: (shootId: string) => post<Shoot>(`/v1/shoots/${shootId}/finalize`),
  /** Saves the metadata-free copy of one kept image (the server cleans it first if needed). png: the lossless
   *  full-size master. jpeg: one high-quality (q95, 4:4:4) encode of it at the same size - a smaller file. */
  downloadOutput: (o: Pick<Output, "download_url" | "position">, format: "png" | "jpeg" = "png") => {
    if (!o.download_url) throw new ApiError(403, "not_kept", "Keep this image to download it");
    const url = format === "jpeg" ? `${o.download_url}${o.download_url.includes("?") ? "&" : "?"}format=jpeg` : o.download_url;
    return downloadFile(url, "GET", `image_${o.position + 1}.${format === "jpeg" ? "jpg" : "png"}`);
  },
  /** Saves a zip of the metadata-free copies of every kept image in the shoot. */
  downloadKeptZip: (shootId: string) => downloadFile(`${API_URL}/v1/shoots/${shootId}/download-zip`, "POST", "shoot.zip"),
  eventsUrl: async (shootId: string) =>
    `${API_URL}/v1/shoots/${shootId}/events?token=${encodeURIComponent((await freshToken(session, refresh)) ?? "")}`,
};

/** Authenticated download: fetches with the bearer token, then saves under the server's attachment filename. */
async function downloadFile(url: string, method: "GET" | "POST", fallbackName: string): Promise<void> {
  const res = await authFetch(session, url, { method });
  if (!res.ok) {
    const err = ((await res.json().catch(() => null)) as ApiErrorBody | null)?.error;
    throw new ApiError(res.status, err?.code ?? "unknown", err?.message ?? `Download failed (${res.status})`, err?.details);
  }
  const name = /filename="?([^";]+)"?/i.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const href = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 10_000);
}

/** Pre-signed direct-to-storage upload. Returns the storage keys to register with the API. */
export async function uploadFiles(files: File[], onProgress?: (done: number) => void): Promise<string[]> {
  const signed = await post<{ key: string; url: string; content_type: string }[]>("/v1/uploads/sign", {
    files: files.map((f) => ({ content_type: f.type, size: f.size })),
  });
  let done = 0;
  await Promise.all(
    signed.map(async (s, i) => {
      for (let attempt = 0; attempt < 3; attempt++) {
        const res = await fetch(s.url, { method: "PUT", body: files[i], headers: { "Content-Type": s.content_type } });
        if (res.ok) break;
        if (attempt === 2) throw new ApiError(res.status, "upload_failed", `Upload of ${files[i].name} failed`);
        await new Promise((r) => setTimeout(r, 500 * 2 ** attempt));
      }
      onProgress?.(++done);
    }),
  );
  return signed.map((s) => s.key);
}

export const newIdempotencyKey = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
