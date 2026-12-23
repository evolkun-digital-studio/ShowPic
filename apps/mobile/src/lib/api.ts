// Typed client for the FastAPI back end. Ported from apps/web/src/lib/api.ts: same types, same endpoints,
// same error shape. Differences: the token lives in the device keychain, file URLs are made absolute,
// and uploads read local photo URIs instead of browser File objects.
import { Platform } from "react-native";
import * as SecureStore from "expo-secure-store";
import { API_URL, resolveUrl } from "./config";

const TOKEN_KEY = "studio_token";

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
  plan: string;
};

export type Colour = { hex: string; share: number; lab: number[] };

export type Garment = {
  id: string;
  name: string;
  category: string;
  status: "uploaded" | "analysing" | "ready" | "rejected";
  confirmed: boolean;
  garment_json: {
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
  image_url: string | null;
  qa_score: number | null;
  qa_details: {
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
};

export type Shoot = {
  id: string;
  status: "queued" | "processing" | "done" | "failed";
  garment_id: string;
  preset_id: string;
  preset_name: string | null;
  brand_model_id: string | null;
  num_images: number;
  prompt_mode: PromptMode;
  custom_prompt: string | null;
  look: Partial<Look>;
  references: ReferenceOut[];
  model_ref_mode: ModelRefMode;
  credits_held: number;
  error: string | null;
  finalized: boolean;
  created_at: string;
  outputs: Output[];
};

export type LedgerEntry = { id: string; amount: number; type: string; note: string | null; created_at: string };
export type Credits = { balance: number; entries: LedgerEntry[] };

/** realistic = our prompt + look options; custom = your own scene text; reference = from reference images. */
export type PromptMode = "realistic" | "custom" | "reference";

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

/** Reference-mode photos. Keys come from uploadFiles(); at most 3 per role and 6 in total. */
export type ReferenceRole = "model" | "outfit" | "pose";
export type ReferenceIn = { key: string; role: ReferenceRole };
export type ReferenceOut = ReferenceIn & { url: string | null };
/** inspiration = similar look, new face; same_person = this exact person (needs their written consent). */
export type ModelRefMode = "inspiration" | "same_person";

export type RedoReason = "colour" | "logo" | "print" | "fit" | "face" | "pose" | "background" | "other";

/** A photo picked from the library or camera. */
export type PickedImage = { uri: string; mimeType?: string | null; fileSize?: number | null; fileName?: string | null };

// ------------------------------------------------------------------------------------------- token store
type Listener = (token: string | null) => void;
const listeners = new Set<Listener>();
let current: string | null = null;
let loaded = false;

const secure = {
  get: async () => (Platform.OS === "web" ? globalThis.localStorage?.getItem(TOKEN_KEY) ?? null : SecureStore.getItemAsync(TOKEN_KEY)),
  set: async (t: string) =>
    Platform.OS === "web" ? globalThis.localStorage?.setItem(TOKEN_KEY, t) : SecureStore.setItemAsync(TOKEN_KEY, t),
  clear: async () =>
    Platform.OS === "web" ? globalThis.localStorage?.removeItem(TOKEN_KEY) : SecureStore.deleteItemAsync(TOKEN_KEY),
};

export const tokenStore = {
  get: () => current,
  isLoaded: () => loaded,
  load: async () => {
    if (loaded) return current;
    try {
      current = (await secure.get()) ?? null;
    } catch {
      current = null;
    }
    loaded = true;
    listeners.forEach((l) => l(current));
    return current;
  },
  set: async (t: string) => {
    current = t;
    loaded = true;
    listeners.forEach((l) => l(current));
    await secure.set(t).catch(() => undefined);
  },
  clear: async () => {
    current = null;
    listeners.forEach((l) => l(current));
    await secure.clear().catch(() => undefined);
  },
  subscribe: (l: Listener) => {
    listeners.add(l);
    return () => void listeners.delete(l);
  },
};

// ------------------------------------------------------------------------------------------- requests
/** Rewrites every file URL in a response so <Image> can load it from a phone. */
function absolutise<T>(value: T): T {
  if (Array.isArray(value)) return value.map(absolutise) as T;
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) {
      if (typeof v === "string" && (k === "url" || k.endsWith("_url"))) out[k] = resolveUrl(v);
      else if (k === "reference_urls" && Array.isArray(v)) out[k] = v.map((u) => resolveUrl(u as string));
      else out[k] = absolutise(v);
    }
    return out as T;
  }
  return value;
}

async function request<T>(path: string, init: RequestInit & { idempotencyKey?: string } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  headers.set("Accept", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.idempotencyKey) headers.set("Idempotency-Key", init.idempotencyKey);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "network", `Can't reach the studio at ${API_URL}. Is the server running?`);
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = (body as ApiErrorBody | null)?.error;
    if (res.status === 401) void tokenStore.clear();
    throw new ApiError(res.status, err?.code ?? "unknown", err?.message ?? `Request failed (${res.status})`, err?.details);
  }
  return absolutise(body as T);
}

const post = <T>(path: string, data?: unknown, opts: { idempotencyKey?: string } = {}) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data), ...opts });

export const api = {
  signup: (d: { email: string; password: string; name?: string; brand_name: string }) =>
    post<{ access_token: string }>("/v1/auth/signup", d),
  login: (d: { email: string; password: string }) => post<{ access_token: string }>("/v1/auth/login", d),
  me: () => request<Me>("/v1/auth/me"),

  credits: () => request<Credits>("/v1/credits"),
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

  garments: () => request<Garment[]>("/v1/garments"),
  garment: (id: string) => request<Garment>(`/v1/garments/${id}`),
  createGarment: (d: { name: string; category: string; source_keys: string[] }) => post<Garment>("/v1/garments", d),
  confirmGarment: (
    id: string,
    d: { colour_names: string[]; material?: string; pattern?: string; must_keep: string[]; notes?: string },
  ) => post<Garment>(`/v1/garments/${id}/confirm`, d),
  reanalyse: (id: string) => post<Garment>(`/v1/garments/${id}/reanalyse`),

  lookOptions: () => request<LookOptions>("/v1/look-options"),
  shoots: () => request<Shoot[]>("/v1/shoots"),
  shoot: (id: string) => request<Shoot>(`/v1/shoots/${id}`),
  createShoot: (
    d: {
      garment_id: string;
      preset_id: string;
      brand_model_id?: string | null;
      num_images: number;
      prompt_mode: PromptMode;
      custom_prompt?: string | null;
      look?: Look;
      references?: ReferenceIn[];
      reference_note?: string | null;
      model_ref_mode?: ModelRefMode;
      consent_confirmed?: boolean;
    },
    idempotencyKey: string,
  ) => post<Shoot>("/v1/shoots", d, { idempotencyKey }),
  keep: (shootId: string, outputId: string) => post<Output>(`/v1/shoots/${shootId}/outputs/${outputId}/keep`),
  redo: (shootId: string, outputId: string, reason: RedoReason) =>
    post<Output>(`/v1/shoots/${shootId}/outputs/${outputId}/redo`, { reason }),
  finalize: (shootId: string) => post<Shoot>(`/v1/shoots/${shootId}/finalize`),
  eventsUrl: (shootId: string) =>
    `${API_URL}/v1/shoots/${shootId}/events?token=${encodeURIComponent(tokenStore.get() ?? "")}`,
};

const MIME_BY_EXT: Record<string, string> = { jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp" };
export const ACCEPTED_MIMES = ["image/jpeg", "image/png", "image/webp"];

function mimeOf(img: PickedImage, blob: Blob): string {
  if (img.mimeType && ACCEPTED_MIMES.includes(img.mimeType)) return img.mimeType;
  if (blob.type && ACCEPTED_MIMES.includes(blob.type)) return blob.type;
  const ext = (img.fileName ?? img.uri).split("?")[0].split(".").pop()?.toLowerCase() ?? "";
  return MIME_BY_EXT[ext] ?? "image/jpeg";
}

/** Pre-signed direct-to-storage upload. Returns the storage keys to register with the API. */
export async function uploadFiles(images: PickedImage[], onProgress?: (done: number) => void): Promise<string[]> {
  const blobs = await Promise.all(images.map((img) => fetch(img.uri).then((r) => r.blob())));
  const types = images.map((img, i) => mimeOf(img, blobs[i]));
  const signed = await post<{ key: string; url: string; content_type: string }[]>("/v1/uploads/sign", {
    files: blobs.map((b, i) => ({ content_type: types[i], size: b.size })),
  });
  let done = 0;
  await Promise.all(
    signed.map(async (s, i) => {
      const url = resolveUrl(s.url) ?? s.url;
      for (let attempt = 0; attempt < 3; attempt++) {
        let ok = false;
        let status = 0;
        try {
          const res = await fetch(url, { method: "PUT", body: blobs[i], headers: { "Content-Type": s.content_type } });
          ok = res.ok;
          status = res.status;
        } catch {
          ok = false;
        }
        if (ok) break;
        if (attempt === 2) throw new ApiError(status, "upload_failed", `Upload of photo ${i + 1} failed`);
        await new Promise((r) => setTimeout(r, 500 * 2 ** attempt));
      }
      onProgress?.(++done);
    }),
  );
  return signed.map((s) => s.key);
}

export const newIdempotencyKey = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;

export const errorMessage = (e: unknown) => (e instanceof Error ? e.message : e ? String(e) : "");
